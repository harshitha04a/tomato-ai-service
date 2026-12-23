"""Team-scoped workspace controls for budgets, routing and API keys."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.dependencies import AuthenticatedPrincipal, get_current_principal
from app.core.database import get_db
from app.core.security import generate_api_key, hash_api_key
from app.models.entities import APIKey, Team, Trace
from app.providers.registry import provider_registry

router = APIRouter(prefix="/api/workspace", tags=["Workspace Management"])

class TeamSettingsUpdate(BaseModel):
    rpm_limit: int = Field(ge=1, le=600)
    budget_inr: Decimal = Field(gt=0, le=Decimal("100000"))
    token_budget: int = Field(ge=100, le=100_000_000)
    routing_strategy: str
    blocked_topics: list[str] = Field(default_factory=list)
    ab_test_enabled: bool = False
    ab_candidate_provider: str | None = None
    ab_traffic_percent: int = Field(default=10, ge=1, le=50)

@router.get("/settings")
async def get_settings(principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    t = principal.team
    return {"team_id": str(t.id), "name": t.name, "rpm_limit": t.rpm_limit,
            "budget_inr": float(t.budget_inr), "token_budget": t.token_budget,
            "routing_strategy": t.routing_strategy, "blocked_topics": t.blocked_topics,
            "ab_test_enabled": t.ab_test_enabled,
            "ab_candidate_provider": t.ab_candidate_provider,
            "ab_traffic_percent": t.ab_traffic_percent}


@router.get("/ab-test/stats")
async def get_ab_test_stats(
    db: AsyncSession = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
):
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    result = await db.execute(
        select(Trace).where(
            Trace.team_id == principal.team.id,
            Trace.operation == "gateway.request",
            Trace.created_at >= since,
        )
    )
    grouped: dict[str, list[Trace]] = {"control": [], "candidate": []}
    for trace in result.scalars().all():
        variant = (trace.trace_metadata or {}).get("ab_variant")
        if variant in grouped:
            grouped[variant].append(trace)

    def percentile(values: list[int], fraction: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        return float(ordered[round((len(ordered) - 1) * fraction)])

    variants = {}
    for name, traces in grouped.items():
        latencies = [trace.latency_ms for trace in traces]
        errors = sum(trace.status != "success" for trace in traces)
        variants[name] = {
            "requests": len(traces),
            "errors": errors,
            "error_rate": errors / len(traces) if traces else 0.0,
            "p50_latency_ms": percentile(latencies, 0.50),
            "p95_latency_ms": percentile(latencies, 0.95),
            "spend_inr": sum(float(trace.cost_inr or 0) for trace in traces),
        }
    return {
        "enabled": principal.team.ab_test_enabled,
        "candidate_provider": principal.team.ab_candidate_provider,
        "traffic_percent": principal.team.ab_traffic_percent,
        "period_hours": 24,
        "variants": variants,
    }


@router.patch("/settings")
async def update_settings(payload: TeamSettingsUpdate, db: AsyncSession = Depends(get_db),
                          principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    if payload.routing_strategy not in {"auto", "cheapest", "fastest", "best-quality"}:
        raise HTTPException(422, "Unsupported routing strategy")
    if payload.ab_test_enabled and payload.ab_candidate_provider not in {
        provider.name for provider in provider_registry.all()
    }:
        raise HTTPException(422, "A/B candidate provider is not configured")
    t = principal.team
    t.rpm_limit = payload.rpm_limit
    t.budget_inr = payload.budget_inr
    t.token_budget = payload.token_budget
    t.routing_strategy = payload.routing_strategy
    t.blocked_topics = [x.strip()[:100] for x in payload.blocked_topics if x.strip()][:50]
    t.ab_test_enabled = payload.ab_test_enabled
    t.ab_candidate_provider = payload.ab_candidate_provider
    t.ab_traffic_percent = payload.ab_traffic_percent
    await db.commit()
    return await get_settings(principal)

@router.get("/keys")
async def list_keys(db: AsyncSession = Depends(get_db),
                    principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    rows = (await db.execute(select(APIKey).where(APIKey.team_id == principal.team.id).order_by(APIKey.created_at.desc()))).scalars().all()
    return {"keys": [{"id": str(k.id), "name": k.name, "prefix": k.key_prefix,
        "rpm_limit": k.rpm_limit, "is_active": k.is_active,
        "expires_at": k.expires_at.isoformat() if k.expires_at else None,
        "created_at": k.created_at.isoformat() if k.created_at else None} for k in rows]}

class KeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    rpm_limit: int = Field(default=60, ge=1, le=600)
    expires_in_days: int | None = Field(default=30, ge=1, le=365)

@router.post("/keys")
async def create_key(payload: KeyCreate, db: AsyncSession = Depends(get_db),
                     principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    raw = generate_api_key()
    expires = datetime.now(timezone.utc).replace(microsecond=0)
    from datetime import timedelta
    expires = expires + timedelta(days=payload.expires_in_days) if payload.expires_in_days else None
    key = APIKey(team_id=principal.team.id, name=payload.name, key_prefix=raw[:16],
                 key_hash=hash_api_key(raw), rpm_limit=payload.rpm_limit, expires_at=expires)
    db.add(key); await db.commit()
    return {"api_key": raw, "id": str(key.id), "name": key.name, "prefix": key.key_prefix,
            "expires_at": expires.isoformat() if expires else None}

@router.post("/keys/{key_id}/revoke")
async def revoke_key(key_id: str, db: AsyncSession = Depends(get_db),
                     principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    import uuid
    try: kid = uuid.UUID(key_id)
    except ValueError: raise HTTPException(404, "API key not found")
    key = (await db.execute(select(APIKey).where(APIKey.id == kid, APIKey.team_id == principal.team.id))).scalar_one_or_none()
    if key is None: raise HTTPException(404, "API key not found")
    if key.id == principal.api_key.id: raise HTTPException(400, "Cannot revoke the key currently used by this session")
    key.is_active = False
    await db.commit()
    return {"status": "revoked", "id": key_id}
