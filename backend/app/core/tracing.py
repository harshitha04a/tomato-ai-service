import json
import logging
import uuid
from decimal import Decimal
from typing import Any

from app.core.config import settings
from app.core.redis import get_redis

logger = logging.getLogger(__name__)


async def enqueue_trace(
    *,
    trace_id: str,
    team_id: str,
    api_key_id: str,
    route: str,
    status: str,
    latency_ms: int,
    gateway_overhead_ms: int = 0,
    provider: str | None = None,
    model_name: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost_inr: float | Decimal = 0,
    cache_hit: bool = False,
    fallback_used: bool = False,
    error_type: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Publish a request trace to Redis for asynchronous persistence."""

    if not settings.tracing_enabled:
        return False

    root_span_id = str(uuid.uuid4())
    provider_span_id = str(uuid.uuid4()) if provider else None

    event = {
        "trace_id": trace_id,
        "root_span_id": root_span_id,
        "provider_span_id": provider_span_id,
        "team_id": team_id,
        "api_key_id": api_key_id,
        "route": route,
        "status": status,
        "latency_ms": max(0, int(latency_ms)),
        "gateway_overhead_ms": max(0, int(gateway_overhead_ms)),
        "provider": provider,
        "model_name": model_name,
        "prompt_tokens": max(0, int(prompt_tokens)),
        "completion_tokens": max(0, int(completion_tokens)),
        "cost_inr": str(cost_inr),
        "cache_hit": cache_hit,
        "fallback_used": fallback_used,
        "error_type": error_type,
        "metadata": metadata or {},
    }

    try:
        redis = await get_redis()
        await redis.rpush(
            settings.trace_queue_name,
            json.dumps(event, default=str),
        )
        return True

    except Exception:
        # Tracing must not break a successful gateway response.
        logger.exception("Could not enqueue trace %s", trace_id)
        return False