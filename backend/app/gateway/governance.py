
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import get_redis
from app.models.entities import APIKey, Team, UsageRecord

logger = logging.getLogger(__name__)


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if hasattr(obj, name):
            value = getattr(obj, name)
            if value is not None:
                return value
    return default


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or 0))
    except Exception:
        return Decimal("0")


def _month_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class GatewayGovernance:
    """Enforces RPM and team budgets and persists provider usage."""

    async def _increment_window(
        self,
        key: str,
        window_seconds: int | None = None,
    ) -> int:
        """Atomically increment a fixed-window counter without extending its TTL."""
        redis = await get_redis()
        ttl = int(window_seconds or settings.rate_limit_window_seconds)
        script = """
        local current = redis.call('INCR', KEYS[1])
        if current == 1 then
            redis.call('EXPIRE', KEYS[1], ARGV[1])
        end
        return current
        """
        return int(await redis.eval(script, 1, key, ttl))

    async def _retry_after(self, key: str) -> int:
        try:
            redis = await get_redis()
            ttl = int(await redis.ttl(key))
            return max(1, ttl) if ttl > 0 else 1
        except Exception:
            return int(settings.rate_limit_window_seconds)

    async def enforce_rate_limits(
        self,
        team: Team,
        api_key: APIKey,
    ) -> None:
        team_limit = int(
            _value(team, "rpm_limit", default=settings.default_rpm_limit)
        )
        key_limit = int(
            _value(api_key, "rpm_limit", default=team_limit)
        )

        team_count = await self._increment_window(
            f"tomato:rpm:team:{team.id}"
        )
        key_count = await self._increment_window(
            f"tomato:rpm:key:{api_key.id}"
        )

        if team_count > team_limit:
            retry_after = await self._retry_after(
                f"tomato:rpm:team:{team.id}"
            )
            raise HTTPException(
                status_code=429,
                detail={
                    "error": "team_rate_limit_exceeded",
                    "message": "The team's requests-per-minute limit has been exceeded.",
                    "limit": team_limit,
                    "window_seconds": settings.rate_limit_window_seconds,
                },
                headers={"Retry-After": str(retry_after)},
            )

        if key_count > key_limit:
            retry_after = await self._retry_after(
                f"tomato:rpm:key:{api_key.id}"
            )
            raise HTTPException(
                status_code=429,
                detail={
                    "error": "api_key_rate_limit_exceeded",
                    "message": "This API key's requests-per-minute limit has been exceeded.",
                    "limit": key_limit,
                    "window_seconds": settings.rate_limit_window_seconds,
                },
                headers={"Retry-After": str(retry_after)},
            )

    async def get_monthly_usage(
        self,
        db: AsyncSession,
        team_id: UUID,
    ) -> tuple[int, Decimal]:
        result = await db.execute(
            select(
                func.coalesce(func.sum(UsageRecord.total_tokens), 0),
                func.coalesce(func.sum(UsageRecord.cost_inr), 0),
            ).where(
                UsageRecord.team_id == team_id,
                UsageRecord.created_at >= _month_start(),
            )
        )

        tokens, spend = result.one()
        return int(tokens or 0), _decimal(spend)

    async def enforce_budgets(
        self,
        db: AsyncSession,
        team: Team,
        *,
        estimated_tokens: int = 0,
        estimated_cost_inr: Decimal | float = Decimal("0"),
        reservation_id: str,
    ) -> None:
        """Atomically reserve estimated budget in Redis for this in-flight call.

        Reservations expire automatically if a worker/process dies. Actual
        usage is committed to PostgreSQL first, then the matching reservation
        is released. This avoids holding a database lock across slow inference
        and allows concurrent requests from the same team.
        """
        used_tokens, used_inr = await self.get_monthly_usage(db, team.id)

        token_budget = _value(
            team,
            "token_budget",
            "budget_tokens",
            "monthly_token_budget",
            default=None,
        )
        inr_budget = _value(
            team,
            "budget_inr",
            "monthly_budget_inr",
            default=None,
        )

        request_tokens = max(0, int(estimated_tokens))
        request_cost = max(Decimal("0"), _decimal(estimated_cost_inr))
        token_limit = int(token_budget) if token_budget is not None else -1
        spend_limit = (
            _decimal(inr_budget)
            if inr_budget is not None
            else Decimal("-1")
        )

        month = _month_start().strftime("%Y%m")
        reservations_key = f"tomato:budget:reservations:{team.id}:{month}"
        expiry_key = f"tomato:budget:reservation_expiry:{team.id}:{month}"
        ttl = max(60, int(settings.budget_reservation_ttl_seconds))
        now_epoch = int(datetime.now(timezone.utc).timestamp())

        script = """
        local expired = redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', ARGV[1])
        for _, reservation_id in ipairs(expired) do
            redis.call('HDEL', KEYS[1], reservation_id)
            redis.call('ZREM', KEYS[2], reservation_id)
        end

        local reserved_tokens = 0
        local reserved_cost = 0
        local reservations = redis.call('HVALS', KEYS[1])
        for _, value in ipairs(reservations) do
            local separator = string.find(value, '|')
            if separator then
                reserved_tokens = reserved_tokens + tonumber(string.sub(value, 1, separator - 1))
                reserved_cost = reserved_cost + tonumber(string.sub(value, separator + 1))
            end
        end

        local projected_tokens = tonumber(ARGV[2]) + reserved_tokens + tonumber(ARGV[4])
        local projected_cost = tonumber(ARGV[3]) + reserved_cost + tonumber(ARGV[5])
        local token_limit = tonumber(ARGV[6])
        local spend_limit = tonumber(ARGV[7])

        if token_limit >= 0 and projected_tokens > token_limit then
            return {0, 'token', projected_tokens, projected_cost}
        end
        if spend_limit >= 0 and projected_cost > spend_limit then
            return {0, 'spend', projected_tokens, projected_cost}
        end

        redis.call('HSET', KEYS[1], ARGV[8], tostring(ARGV[4]) .. '|' .. tostring(ARGV[5]))
        redis.call('ZADD', KEYS[2], tonumber(ARGV[1]) + tonumber(ARGV[9]), ARGV[8])
        redis.call('EXPIRE', KEYS[1], tonumber(ARGV[10]))
        redis.call('EXPIRE', KEYS[2], tonumber(ARGV[10]))
        return {1, 'reserved', projected_tokens, projected_cost}
        """

        try:
            redis = await get_redis()
            result = await redis.eval(
                script,
                2,
                reservations_key,
                expiry_key,
                now_epoch,
                used_tokens,
                str(used_inr),
                request_tokens,
                str(request_cost),
                token_limit,
                str(spend_limit),
                reservation_id,
                ttl,
                35 * 24 * 60 * 60,
            )
        except Exception as exc:
            logger.exception("Could not reserve team budget")
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "budget_reservation_unavailable",
                    "message": "Budget enforcement is temporarily unavailable.",
                },
            ) from exc

        allowed = int(result[0]) == 1
        if allowed:
            return

        reason = result[1].decode() if isinstance(result[1], bytes) else str(result[1])
        projected_tokens = int(float(result[2]))
        projected_spend = Decimal(str(result[3]))

        if reason == "token":
            raise HTTPException(
                status_code=429,
                detail={
                    "error": "token_budget_exceeded",
                    "message": "The team's monthly token budget has been exhausted.",
                    "used_tokens": used_tokens,
                    "estimated_request_tokens": request_tokens,
                    "projected_tokens_including_reservations": projected_tokens,
                    "token_budget": token_limit,
                },
            )

        raise HTTPException(
            status_code=429,
            detail={
                "error": "spend_budget_exceeded",
                "message": "The team's monthly INR budget has been exhausted.",
                "used_inr": float(used_inr),
                "estimated_request_cost_inr": float(request_cost),
                "projected_spend_inr_including_reservations": float(projected_spend),
                "budget_inr": float(spend_limit),
            },
        )

    async def release_budget_reservation(
        self,
        team_id: UUID,
        reservation_id: str,
    ) -> None:
        """Release a reservation after actual usage is committed or call ends."""
        month = _month_start().strftime("%Y%m")
        reservations_key = f"tomato:budget:reservations:{team_id}:{month}"
        expiry_key = f"tomato:budget:reservation_expiry:{team_id}:{month}"
        script = """
        redis.call('HDEL', KEYS[1], ARGV[1])
        redis.call('ZREM', KEYS[2], ARGV[1])
        return 1
        """
        try:
            redis = await get_redis()
            await redis.eval(
                script,
                2,
                reservations_key,
                expiry_key,
                reservation_id,
            )
        except Exception:
            # Reservation has a bounded TTL and expires automatically.
            logger.warning(
                "Could not release budget reservation %s",
                reservation_id,
                exc_info=True,
            )

    @staticmethod
    def calculate_cost_inr(
        provider: Any,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> Decimal:
        input_rate = getattr(provider, "input_cost_per_1k_tokens_inr", None)
        output_rate = getattr(provider, "output_cost_per_1k_tokens_inr", None)

        # Backward-compatible flat pricing for older provider adapters.
        if input_rate is None or output_rate is None:
            flat_rate = _decimal(getattr(provider, "cost_per_1k_tokens", 0))
            amount = Decimal(prompt_tokens + completion_tokens) * flat_rate / Decimal(1000)
        else:
            amount = (
                Decimal(prompt_tokens) * _decimal(input_rate)
                + Decimal(completion_tokens) * _decimal(output_rate)
            ) / Decimal(1000)

        if prompt_tokens + completion_tokens <= 0:
            return Decimal("0")
        return amount.quantize(Decimal("0.000001"))

    async def record_usage(
        self,
        db: AsyncSession,
        *,
        team: Team,
        api_key: APIKey,
        provider: Any,
        model: str,
        usage: dict[str, Any],
        latency_ms: int,
        request_id: str | None = None,
    ) -> UsageRecord:
        """Persist provider usage, including the gateway request ID."""

        prompt_tokens = max(0, int(
            usage.get("prompt_tokens")
            or usage.get("input_tokens")
            or 0
        ))

        completion_tokens = max(0, int(
            usage.get("completion_tokens")
            or usage.get("output_tokens")
            or 0
        ))

        total_tokens = max(
            prompt_tokens + completion_tokens,
            int(usage.get("total_tokens") or 0),
        )

        cost_inr = self.calculate_cost_inr(
            provider,
            prompt_tokens,
            completion_tokens,
        )

        record = UsageRecord(
            team_id=team.id,
            api_key_id=api_key.id,
            request_id=request_id,
            provider=provider.name,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_inr=cost_inr,
            latency_ms=latency_ms,
        )

        db.add(record)

        try:
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("Failed to persist provider usage")
            raise

        return record


gateway_governance = GatewayGovernance()
