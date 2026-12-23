import asyncio
import json
import logging
import uuid
from decimal import Decimal


from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis import close_redis, get_redis
from app.models.entities import Trace

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task | None = None


async def _persist_event(event: dict) -> None:
    """Persist one queued request and provider span."""

    team_id = uuid.UUID(event["team_id"])
    api_key_id = uuid.UUID(event["api_key_id"])

    root = Trace(
        id=uuid.UUID(event["root_span_id"]),
        trace_id=event["trace_id"],
        request_id=event["trace_id"],
        parent_span_id=None,
        team_id=team_id,
        api_key_id=api_key_id,
        operation="gateway.request",
        route=event["route"],
        provider=event.get("provider"),
        model_name=event.get("model_name"),
        status=event["status"],
        error_type=event.get("error_type"),
        prompt_tokens=event["prompt_tokens"],
        completion_tokens=event["completion_tokens"],
        cost_inr=Decimal(event["cost_inr"]),
        latency_ms=event["latency_ms"],
        gateway_overhead_ms=event.get("gateway_overhead_ms", 0),
        cache_hit=event["cache_hit"],
        fallback_used=event["fallback_used"],
        trace_metadata=event.get("metadata", {}),
    )

    async with AsyncSessionLocal() as session:
        # Idempotency: a worker may crash after commit but before ACK.
        existing = await session.get(Trace, uuid.UUID(event["root_span_id"]))
        if existing is not None:
            return

        session.add(root)

        provider_span_id = event.get("provider_span_id")

        if provider_span_id:
            provider_span = Trace(
                id=uuid.UUID(provider_span_id),
                trace_id=event["trace_id"],
                request_id=event["trace_id"],
                parent_span_id=str(root.id),
                team_id=team_id,
                api_key_id=api_key_id,
                operation="provider.call",
                route=event["route"],
                provider=event.get("provider"),
                model_name=event.get("model_name"),
                status=event["status"],
                error_type=event.get("error_type"),
                prompt_tokens=0,
                completion_tokens=0,
                cost_inr=Decimal("0"),
                latency_ms=event["latency_ms"],
                gateway_overhead_ms=0,
                cache_hit=False,
                fallback_used=event["fallback_used"],
                trace_metadata={"parent_operation": "gateway.request"},
            )
            session.add(provider_span)

        await session.commit()


async def trace_worker() -> None:
    """Consume traces with a processing list, ACK, retry and dead-letter queue."""

    redis = await get_redis()
    queue_name = settings.trace_queue_name
    processing_name = f"{queue_name}:processing"
    dead_letter_name = f"{queue_name}:dead"
    logger.info("Trace worker started; queue=%s", queue_name)

    # Recover work left in the processing list by a previous worker process.
    try:
        abandoned = await redis.lrange(processing_name, 0, -1)
        if abandoned:
            await redis.rpush(queue_name, *abandoned)
            await redis.delete(processing_name)
            logger.warning("Recovered %s pending trace events", len(abandoned))
    except Exception:
        logger.exception("Could not recover pending trace events")

    while True:
        try:
            raw_event = await redis.brpoplpush(
                queue_name,
                processing_name,
                timeout=2,
            )
            if raw_event is None:
                continue

            if isinstance(raw_event, bytes):
                raw_event = raw_event.decode("utf-8")

            try:
                event = json.loads(raw_event)
                await _persist_event(event)
                await redis.lrem(processing_name, 1, raw_event)

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception("Could not persist queued trace event")
                try:
                    await redis.lrem(processing_name, 1, raw_event)
                    try:
                        event = json.loads(raw_event)
                        attempts = int(event.get("_attempts", 0)) + 1
                        event["_attempts"] = attempts
                        retry_payload = json.dumps(event, default=str)
                    except Exception:
                        attempts = 99
                        retry_payload = raw_event

                    if attempts >= 5:
                        await redis.rpush(dead_letter_name, retry_payload)
                        logger.error(
                            "Trace event moved to dead-letter queue after %s attempts",
                            attempts,
                        )
                    else:
                        await redis.rpush(queue_name, retry_payload)
                        await asyncio.sleep(min(attempts, 3))
                except Exception:
                    logger.exception("Could not requeue failed trace event")
                    await asyncio.sleep(1)

        except asyncio.CancelledError:
            raise

        except Exception:
            logger.exception("Trace worker encountered an error")
            await asyncio.sleep(1)


def start_trace_worker() -> None:
    global _worker_task

    if not settings.tracing_enabled:
        return

    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(trace_worker())


async def stop_trace_worker() -> None:
    global _worker_task

    if _worker_task is not None:
        _worker_task.cancel()

        try:
            await _worker_task
        except asyncio.CancelledError:
            pass

        _worker_task = None


async def main() -> None:
    try:
        await trace_worker()
    finally:
        await close_redis()


if __name__ == "__main__":
    asyncio.run(main())