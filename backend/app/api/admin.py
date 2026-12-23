"""Admin-secret protected cross-team control-plane operations."""
from __future__ import annotations

import hmac
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import generate_api_key, hash_api_key
from app.models.entities import APIKey, Team, UsageRecord
from app.providers.registry import provider_registry

router = APIRouter(prefix="/api/admin", tags=["Platform Administration"])


async def require_admin_key(
    admin_key: str | None = Header(default=None, alias="X-Tomato-Admin-Key"),
) -> None:
    configured = settings.admin_api_key
    if not configured:
        raise HTTPException(status_code=404, detail="Admin API is not enabled")
    if not admin_key or not hmac.compare_digest(admin_key, configured):
        raise HTTPException(status_code=401, detail="Invalid admin credential")


class TeamPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    rpm_limit: int = Field(default=60, ge=1, le=600)
    budget_inr: Decimal = Field(default=Decimal("1000"), gt=0)
    token_budget: int = Field(default=1_000_000, ge=100, le=100_000_000)
    routing_strategy: str = "best-quality"
    blocked_topics: list[str] = Field(default_factory=list)
    ab_test_enabled: bool = False
    ab_candidate_provider: str | None = None
    ab_traffic_percent: int = Field(default=10, ge=1, le=50)


class TeamUpdate(BaseModel):
    rpm_limit: int = Field(ge=1, le=600)
    budget_inr: Decimal = Field(gt=0, le=Decimal("100000"))
    token_budget: int = Field(ge=100, le=100_000_000)
    routing_strategy: str
    blocked_topics: list[str] = Field(default_factory=list)
    ab_test_enabled: bool = False
    ab_candidate_provider: str | None = None
    ab_traffic_percent: int = Field(default=10, ge=1, le=50)


class KeyPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    rpm_limit: int = Field(default=60, ge=1, le=600)
    expires_in_days: int | None = Field(default=30, ge=1, le=365)


def _validate_strategy(strategy: str) -> None:
    if strategy not in {"auto", "cheapest", "fastest", "best-quality"}:
        raise HTTPException(status_code=422, detail="Unsupported routing strategy")


def _validate_ab_provider(enabled: bool, provider_name: str | None) -> None:
    if enabled and provider_name not in {
        provider.name for provider in provider_registry.all()
    }:
        raise HTTPException(status_code=422, detail="A/B candidate provider is not configured")


async def _team_or_404(db: AsyncSession, team_id: uuid.UUID) -> Team:
    team = await db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    return team


async def _team_usage(db: AsyncSession, team_id: uuid.UUID) -> dict:
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    result = await db.execute(
        select(
            func.count(UsageRecord.id),
            func.coalesce(func.sum(UsageRecord.total_tokens), 0),
            func.coalesce(func.sum(UsageRecord.cost_inr), 0),
        ).where(
            UsageRecord.team_id == team_id,
            UsageRecord.created_at >= month_start,
        )
    )
    requests, tokens, spend = result.one()
    return {
        "requests": int(requests or 0),
        "tokens": int(tokens or 0),
        "spend_inr": float(spend or 0),
    }


@router.get("/providers", dependencies=[Depends(require_admin_key)])
async def list_provider_health():
    providers = provider_registry.all()

    async def probe(provider):
        started = datetime.now(timezone.utc)
        healthy = await provider.health_check()
        elapsed = (datetime.now(timezone.utc) - started).total_seconds() * 1000
        return {
            "name": provider.name,
            "configured_model": provider.default_model,
            "healthy": healthy,
            "probe_latency_ms": round(elapsed, 2),
        }

    import asyncio

    return {"providers": await asyncio.gather(*(probe(item) for item in providers))}


@router.get("/teams", dependencies=[Depends(require_admin_key)])
async def list_teams(db: AsyncSession = Depends(get_db)):
    teams = (await db.execute(select(Team).order_by(Team.created_at.desc()))).scalars().all()
    results = []
    for team in teams:
        usage = await _team_usage(db, team.id)
        results.append({
            "id": str(team.id),
            "name": team.name,
            "is_active": team.is_active,
            "rpm_limit": team.rpm_limit,
            "budget_inr": float(team.budget_inr),
            "token_budget": team.token_budget,
            "routing_strategy": team.routing_strategy,
            "ab_test_enabled": team.ab_test_enabled,
            "ab_candidate_provider": team.ab_candidate_provider,
            "ab_traffic_percent": team.ab_traffic_percent,
            "usage": usage,
        })
    return {"teams": results, "count": len(results)}


@router.post("/teams", dependencies=[Depends(require_admin_key)])
async def create_team(payload: TeamPayload, db: AsyncSession = Depends(get_db)):
    _validate_strategy(payload.routing_strategy)
    _validate_ab_provider(payload.ab_test_enabled, payload.ab_candidate_provider)
    exists = await db.execute(select(Team.id).where(Team.name == payload.name))
    if exists.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Team name already exists")

    raw_key = generate_api_key()
    team = Team(
        name=payload.name,
        rpm_limit=payload.rpm_limit,
        budget_inr=payload.budget_inr,
        token_budget=payload.token_budget,
        routing_strategy=payload.routing_strategy,
        blocked_topics=[topic.strip()[:100] for topic in payload.blocked_topics if topic.strip()][:50],
        ab_test_enabled=payload.ab_test_enabled,
        ab_candidate_provider=payload.ab_candidate_provider,
        ab_traffic_percent=payload.ab_traffic_percent,
    )
    db.add(team)
    await db.flush()
    db.add(APIKey(
        team_id=team.id,
        name="initial-admin-key",
        key_prefix=raw_key[:16],
        key_hash=hash_api_key(raw_key),
        rpm_limit=payload.rpm_limit,
    ))
    await db.commit()
    return {"team_id": str(team.id), "name": team.name, "api_key": raw_key}


@router.get("/teams/{team_id}", dependencies=[Depends(require_admin_key)])
async def get_team(team_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    team = await _team_or_404(db, team_id)
    keys = (await db.execute(
        select(APIKey).where(APIKey.team_id == team.id).order_by(APIKey.created_at.desc())
    )).scalars().all()
    return {
        "team": {
            "id": str(team.id),
            "name": team.name,
            "is_active": team.is_active,
            "rpm_limit": team.rpm_limit,
            "budget_inr": float(team.budget_inr),
            "token_budget": team.token_budget,
            "routing_strategy": team.routing_strategy,
            "ab_test_enabled": team.ab_test_enabled,
            "ab_candidate_provider": team.ab_candidate_provider,
            "ab_traffic_percent": team.ab_traffic_percent,
            "blocked_topics": team.blocked_topics or [],
            "usage": await _team_usage(db, team.id),
            "keys": [{
                "id": str(key.id),
                "name": key.name,
                "prefix": key.key_prefix,
                "rpm_limit": key.rpm_limit,
                "is_active": key.is_active,
                "expires_at": key.expires_at.isoformat() if key.expires_at else None,
            } for key in keys],
        }
    }


@router.patch("/teams/{team_id}", dependencies=[Depends(require_admin_key)])
async def update_team(
    team_id: uuid.UUID,
    payload: TeamUpdate,
    db: AsyncSession = Depends(get_db),
):
    _validate_strategy(payload.routing_strategy)
    _validate_ab_provider(payload.ab_test_enabled, payload.ab_candidate_provider)
    team = await _team_or_404(db, team_id)
    team.rpm_limit = payload.rpm_limit
    team.budget_inr = payload.budget_inr
    team.token_budget = payload.token_budget
    team.routing_strategy = payload.routing_strategy
    team.blocked_topics = [topic.strip()[:100] for topic in payload.blocked_topics if topic.strip()][:50]
    team.ab_test_enabled = payload.ab_test_enabled
    team.ab_candidate_provider = payload.ab_candidate_provider
    team.ab_traffic_percent = payload.ab_traffic_percent
    await db.commit()
    return {"status": "updated", "team_id": str(team.id)}


@router.post("/teams/{team_id}/keys", dependencies=[Depends(require_admin_key)])
async def create_team_key(
    team_id: uuid.UUID,
    payload: KeyPayload,
    db: AsyncSession = Depends(get_db),
):
    team = await _team_or_404(db, team_id)
    raw_key = generate_api_key()
    expires = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    key = APIKey(
        team_id=team.id,
        name=payload.name,
        key_prefix=raw_key[:16],
        key_hash=hash_api_key(raw_key),
        rpm_limit=payload.rpm_limit,
        expires_at=expires,
    )
    db.add(key)
    await db.commit()
    return {"id": str(key.id), "name": key.name, "api_key": raw_key}


@router.post(
    "/teams/{team_id}/keys/{key_id}/revoke",
    dependencies=[Depends(require_admin_key)],
)
async def revoke_team_key(
    team_id: uuid.UUID,
    key_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    key = (await db.execute(
        select(APIKey).where(
            APIKey.id == key_id,
            APIKey.team_id == team_id,
        )
    )).scalar_one_or_none()
    if key is None:
        raise HTTPException(status_code=404, detail="API key not found")
    key.is_active = False
    await db.commit()
    return {"status": "revoked", "id": str(key.id)}
