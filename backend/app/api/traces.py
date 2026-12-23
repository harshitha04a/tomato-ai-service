from datetime import datetime, timedelta, timezone
from statistics import quantiles
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedPrincipal,
    get_current_principal,
)
from app.core.database import get_db
from app.models.entities import Trace

router = APIRouter(prefix="/api/traces", tags=["Tracing"])


def _trace_to_dict(trace: Trace) -> dict[str, Any]:
    return {
        "id": str(trace.id),
        "trace_id": trace.trace_id,
        "request_id": trace.request_id,
        "parent_span_id": trace.parent_span_id,
        "operation": trace.operation,
        "route": trace.route,
        "provider": trace.provider,
        "model_name": trace.model_name,
        "status": trace.status,
        "error_type": trace.error_type,
        "prompt_tokens": trace.prompt_tokens,
        "completion_tokens": trace.completion_tokens,
        "cost_inr": float(trace.cost_inr or 0),
        "latency_ms": trace.latency_ms,
        "gateway_overhead_ms": trace.gateway_overhead_ms,
        "cache_hit": trace.cache_hit,
        "fallback_used": trace.fallback_used,
        "metadata": trace.trace_metadata,
        "created_at": trace.created_at.isoformat()
        if trace.created_at else None,
    }


def _percentile(values: list[int], percentile: float) -> float:
    if not values:
        return 0.0

    ordered = sorted(values)

    if len(ordered) == 1:
        return float(ordered[0])

    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower

    return (
        ordered[lower] * (1 - fraction)
        + ordered[upper] * fraction
    )


@router.get("")
async def list_traces(
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = None,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):
    """List recent traces for the authenticated team."""

    statement = (
        select(Trace)
        .where(
            Trace.team_id == principal.team.id,
            Trace.operation == "gateway.request",
        )
        .order_by(Trace.created_at.desc())
        .limit(limit)
    )

    if status:
        statement = statement.where(Trace.status == status)

    result = await db.execute(statement)
    traces = result.scalars().all()

    return {
        "traces": [_trace_to_dict(trace) for trace in traces],
        "count": len(traces),
    }


@router.get("/dashboard")
async def trace_dashboard(
    hours: int = Query(default=24, ge=1, le=720),
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):
    """Return latency, reliability, cache, and spend metrics."""

    since = datetime.now(timezone.utc) - timedelta(hours=hours)

    statement = (
        select(Trace)
        .where(
            Trace.team_id == principal.team.id,
            Trace.operation == "gateway.request",
            Trace.created_at >= since,
        )
        .order_by(Trace.created_at.desc())
    )

    result = await db.execute(statement)
    traces = list(result.scalars().all())

    total = len(traces)
    errors = sum(trace.status != "success" for trace in traces)
    latencies = [trace.latency_ms for trace in traces]
    gateway_overheads = [trace.gateway_overhead_ms for trace in traces]
    total_cost = sum(float(trace.cost_inr or 0) for trace in traces)

    cache_hits = sum(trace.cache_hit for trace in traces)
    fallback_count = sum(trace.fallback_used for trace in traces)

    return {
        "team_id": str(principal.team.id),
        "period_hours": hours,
        "requests": total,
        "errors": errors,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "latency_ms": {
            "p50": round(_percentile(latencies, 0.50), 2),
            "p95": round(_percentile(latencies, 0.95), 2),
            "average": round(
                sum(latencies) / total, 2
            ) if total else 0.0,
        },
        "gateway_overhead_ms": {
            "p50": round(_percentile(gateway_overheads, 0.50), 2),
            "p95": round(_percentile(gateway_overheads, 0.95), 2),
            "average": round(
                sum(gateway_overheads) / total, 2
            ) if total else 0.0,
        },
        "spend_inr": round(total_cost, 6),
        "cache_hits": cache_hits,
        "cache_hit_rate": round(
            cache_hits / total, 4
        ) if total else 0.0,
        "fallback_count": fallback_count,
    }


@router.get("/{trace_id}")
async def get_trace(
    trace_id: str,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):
    """Return all spans belonging to one team-owned trace."""

    statement = (
        select(Trace)
        .where(
            Trace.team_id == principal.team.id,
            Trace.trace_id == trace_id,
        )
        .order_by(Trace.created_at.asc())
    )

    result = await db.execute(statement)
    spans = result.scalars().all()

    return {
        "trace_id": trace_id,
        "spans": [_trace_to_dict(span) for span in spans],
        "count": len(spans),
    }