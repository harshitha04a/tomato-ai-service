"""Non-blocking shadow traffic sent by the gateway to a second provider."""
from __future__ import annotations

import asyncio
import copy
import logging
import re
import time
import uuid
from collections import Counter
from decimal import Decimal
from typing import Any

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis import get_redis
from app.core.tracing import enqueue_trace
from app.gateway.governance import gateway_governance
from app.gateway.guardrails import redact_text
from app.models.entities import ShadowComparison
from app.providers.registry import provider_registry

logger = logging.getLogger(__name__)
_tasks: set[asyncio.Task] = set()


def schedule_shadow_request(
    *,
    payload: dict[str, Any],
    principal: Any,
    request_id: str,
    primary_provider: str,
    primary_model: str,
    primary_response: dict[str, Any],
    primary_latency_ms: int,
    primary_cost_inr: Decimal,
    routing_variant: str | None,
) -> None:
    if not settings.shadow_traffic_enabled or not settings.shadow_provider_name:
        return
    task = asyncio.create_task(
        _run_shadow(
            payload=copy.deepcopy(payload),
            team_id=principal.team.id,
            api_key_id=principal.api_key.id,
            request_id=request_id,
            primary_provider=primary_provider,
            primary_model=primary_model,
            primary_response=copy.deepcopy(primary_response),
            primary_latency_ms=primary_latency_ms,
            primary_cost_inr=primary_cost_inr,
            routing_variant=routing_variant,
        )
    )
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _run_shadow(
    *,
    payload: dict[str, Any],
    team_id: uuid.UUID,
    api_key_id: uuid.UUID,
    request_id: str,
    primary_provider: str,
    primary_model: str,
    primary_response: dict[str, Any],
    primary_latency_ms: int,
    primary_cost_inr: Decimal,
    routing_variant: str | None,
) -> None:
    provider_name = settings.shadow_provider_name
    provider = provider_registry.get(provider_name or "")
    shadow_trace_id = f"{request_id}:shadow"
    started = time.perf_counter()
    status = "error"
    error_type = None
    model = settings.shadow_model or (provider.default_model if provider else None)
    usage = None
    cost = 0
    result = None
    candidate_call_started = None
    candidate_latency_ms = 0
    try:
        if provider is None or not model:
            raise RuntimeError("Configured shadow provider/model is unavailable")
        shadow_payload = dict(payload)
        shadow_payload["model"] = model
        shadow_payload["stream"] = False

        # Shadow traffic is billable too: enforce the same team budgets and
        # persist usage under the same team/API-key accounting dimensions.
        from app.models.entities import Team, APIKey
        async with AsyncSessionLocal() as db:
            team = await db.get(Team, team_id)
            api_key = await db.get(APIKey, api_key_id)
            if team is None or api_key is None:
                raise RuntimeError("Shadow request owner no longer exists")

            prompt_estimate = max(
                1,
                (len(str(shadow_payload.get("messages", []))) + 3) // 4,
            )
            completion_estimate = 512
            await gateway_governance.enforce_budgets(
                db,
                team,
                estimated_tokens=prompt_estimate + completion_estimate,
                estimated_cost_inr=gateway_governance.calculate_cost_inr(
                    provider,
                    prompt_estimate,
                    completion_estimate,
                ),
                reservation_id=shadow_trace_id,
            )

            candidate_call_started = time.perf_counter()
            result = await provider.chat_completion(shadow_payload)
            candidate_latency_ms = int(
                (time.perf_counter() - candidate_call_started) * 1000
            )
            usage = result.get("usage") if isinstance(result, dict) else None
            status = "success"
            if isinstance(usage, dict):
                record = await gateway_governance.record_usage(
                    db,
                    team=team,
                    api_key=api_key,
                    provider=provider,
                    model=model,
                    usage=usage,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    request_id=shadow_trace_id,
                )
                cost = record.cost_inr
                await gateway_governance.release_budget_reservation(
                    team_id,
                    shadow_trace_id,
                )
            else:
                await gateway_governance.release_budget_reservation(
                    team_id,
                    shadow_trace_id,
                )
                await db.rollback()
        redis = await get_redis()
        await redis.hincrby(f"tomato:shadow:{team_id}", "success", 1)
    except Exception as exc:
        error_type = type(exc).__name__
        if candidate_call_started is not None:
            candidate_latency_ms = int(
                (time.perf_counter() - candidate_call_started) * 1000
            )
        logger.warning(
            "Shadow request failed (provider=%s, error_type=%s)",
            provider_name,
            type(exc).__name__,
        )
        try:
            redis = await get_redis()
            await redis.hincrby(f"tomato:shadow:{team_id}", "failure", 1)
        except Exception:
            logger.exception("Could not update shadow failure metric")
    finally:
        try:
            similarity = _output_similarity(primary_response, result)
            async with AsyncSessionLocal() as db:
                db.add(ShadowComparison(
                    team_id=team_id,
                    request_id=request_id,
                    primary_provider=primary_provider,
                    candidate_provider=provider_name or "unavailable",
                    primary_model=primary_model,
                    candidate_model=model or "unavailable",
                    primary_status="success",
                    candidate_status=status,
                    primary_latency_ms=max(0, primary_latency_ms),
                    candidate_latency_ms=max(0, candidate_latency_ms),
                    primary_cost_inr=primary_cost_inr,
                    candidate_cost_inr=Decimal(str(cost)),
                    output_similarity=similarity,
                    routing_variant=routing_variant,
                    error_type=error_type,
                ))
                await db.commit()
        except Exception:
            logger.exception("Could not persist shadow comparison")

        try:
            await enqueue_trace(
                trace_id=shadow_trace_id,
                team_id=str(team_id),
                api_key_id=str(api_key_id),
                route="/v1/chat/completions",
                status=status,
                latency_ms=int((time.perf_counter() - started) * 1000),
                provider=provider.name if provider else provider_name,
                model_name=model,
                prompt_tokens=int((usage or {}).get("prompt_tokens", 0)),
                completion_tokens=int((usage or {}).get("completion_tokens", 0)),
                cost_inr=cost,
                error_type=error_type,
                metadata={"source": "shadow", "primary_request_id": request_id},
            )
        except Exception:
            logger.exception("Could not enqueue shadow trace")


def _output_similarity(
    primary_response: dict[str, Any],
    candidate_response: dict[str, Any] | None,
) -> float | None:
    if not isinstance(candidate_response, dict):
        return None
    try:
        primary = primary_response["choices"][0]["message"]["content"]
        candidate = candidate_response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(primary, str) or not isinstance(candidate, str):
        return None
    primary_tokens = re.findall(r"[a-z0-9]+", redact_text(primary).casefold())
    candidate_tokens = re.findall(r"[a-z0-9]+", redact_text(candidate).casefold())
    if not primary_tokens and not candidate_tokens:
        return 1.0
    if not primary_tokens or not candidate_tokens:
        return 0.0
    overlap = sum((Counter(primary_tokens) & Counter(candidate_tokens)).values())
    precision = overlap / len(candidate_tokens)
    recall = overlap / len(primary_tokens)
    return (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )


async def get_shadow_stats(team_id: uuid.UUID) -> dict[str, Any]:
    redis = await get_redis()
    values = await redis.hgetall(f"tomato:shadow:{team_id}")
    return {
        "team_id": str(team_id),
        "enabled": bool(settings.shadow_traffic_enabled),
        "provider": settings.shadow_provider_name,
        "success": int(values.get(b"success", values.get("success", 0))),
        "failure": int(values.get(b"failure", values.get("failure", 0))),
    }
