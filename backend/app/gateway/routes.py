
import copy
import hashlib
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedPrincipal,
    get_current_principal,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.tracing import enqueue_trace
from app.core.shadow import schedule_shadow_request, get_shadow_stats
from app.gateway.governance import gateway_governance
from app.gateway.guardrails import (
    ValidationError,
    get_json_schema,
    prepare_messages,
    redact_text,
    validate_json_response,
)
from app.gateway.resilience import resilience_manager
from app.gateway.routing import routing_engine
from app.gateway.schemas import ChatCompletionRequest
from app.gateway.semantic_cache import semantic_cache
from app.models.entities import ShadowComparison
from app.providers.base import ProviderError


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Chat Completions"])
settings = get_settings()


def _openai_error(
    message: str,
    error_type: str = "server_error",
    status_code: int = 500,
):
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": message,
                "type": error_type,
                "param": None,
                "code": status_code,
            }
        },
    )


def _provider_payload(
    request: ChatCompletionRequest,
    selected_model: str,
    messages: list[dict[str, Any]],
) -> dict[str, Any]:

    payload = request.model_dump(exclude_none=True)
    payload["model"] = selected_model
    payload["stream"] = request.stream
    payload["messages"] = messages
    if request.stream:
        stream_options = dict(payload.get("stream_options") or {})
        stream_options["include_usage"] = True
        payload["stream_options"] = stream_options

    if "max_completion_tokens" in payload:
        payload.setdefault(
            "max_tokens",
            payload["max_completion_tokens"],
        )
        payload.pop("max_completion_tokens", None)

    return payload


def _chaos_provider(chaos_header: str | None) -> str | None:
    if not chaos_header:
        return None

    prefix = "fail-provider="

    if chaos_header.startswith(prefix):
        return chaos_header[len(prefix):].strip()

    return None


def _apply_ab_routing(request_id: str, team: Any, decisions: list):
    if not team.ab_test_enabled or not team.ab_candidate_provider:
        return decisions, None
    candidate = next(
        (
            decision for decision in decisions
            if decision.provider.name == team.ab_candidate_provider
        ),
        None,
    )
    controls = [
        decision for decision in decisions
        if decision.provider.name != team.ab_candidate_provider
    ]
    if candidate is None or not controls:
        return decisions, None

    bucket = hashlib.sha256(request_id.encode("ascii")).digest()[0] % 100
    if bucket < team.ab_traffic_percent:
        return (
            [candidate] + [
                decision for decision in decisions if decision is not candidate
            ],
            "candidate",
        )
    return controls + [candidate], "control"


def _provider_failure(
    provider_name: str,
    chaos_provider: str | None,
) -> None:

    if (
        chaos_provider
        and chaos_provider.lower() == provider_name.lower()
    ):
        raise ProviderError(
            message="Simulated provider failure triggered by chaos header",
            provider=provider_name,
            status_code=503,
            retryable=True,
        )


def _request_id() -> str:
    return f"req_{uuid.uuid4().hex}"


def _extract_stream_usage(chunk: str) -> dict[str, Any] | None:
    for line in chunk.splitlines():
        line = line.strip()

        if not line.startswith("data:"):
            continue

        data = line[len("data:"):].strip()

        if not data or data == "[DONE]":
            continue

        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            continue

        usage = parsed.get("usage")

        if isinstance(usage, dict):
            return usage

    return None


def _merge_usage(
    first: dict[str, Any] | None,
    second: dict[str, Any] | None,
) -> dict[str, Any] | None:

    if not isinstance(first, dict):
        return second

    if not isinstance(second, dict):
        return first

    merged = dict(first)

    for key in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
    ):
        merged[key] = int(first.get(key, 0)) + int(
            second.get(key, 0)
        )

    return merged


async def _record_if_usage_available(
    *,
    db: AsyncSession,
    principal: AuthenticatedPrincipal,
    provider: Any,
    model: str,
    usage: dict[str, Any] | None,
    started_at: float,
    request_id: str,
    reservation_id: str | None = None,
) -> None:

    if not isinstance(usage, dict):
        logger.warning(
            "Provider %s did not return token usage for request %s; "
            "skipping inaccurate usage record.",
            provider.name,
            request_id,
        )
        if reservation_id:
            await gateway_governance.release_budget_reservation(
                principal.team.id,
                reservation_id,
            )
        return

    await gateway_governance.record_usage(
        db,
        team=principal.team,
        api_key=principal.api_key,
        provider=provider,
        model=model,
        usage=usage,
        latency_ms=int(
            (time.perf_counter() - started_at) * 1000
        ),
        request_id=request_id,
    )

    if reservation_id:
        await gateway_governance.release_budget_reservation(
            principal.team.id,
            reservation_id,
        )


async def _trace_request(
    *,
    request_id: str,
    principal: AuthenticatedPrincipal,
    started_at: float,
    status: str,
    provider: Any = None,
    model: str | None = None,
    usage: dict[str, Any] | None = None,
    cache_hit: bool = False,
    fallback_used: bool = False,
    error_type: str | None = None,
    source: str = "provider",
    ab_variant: str | None = None,
    provider_time_ms: int = 0,
) -> None:
    """Publish a team-scoped trace without storing prompts or responses."""

    prompt_tokens = int((usage or {}).get("prompt_tokens", 0))
    completion_tokens = int(
        (usage or {}).get("completion_tokens", 0)
    )

    cost_inr = 0

    if provider is not None and isinstance(usage, dict):
        cost_inr = gateway_governance.calculate_cost_inr(
            provider,
            prompt_tokens,
            completion_tokens,
        )

    total_latency_ms = int(
        (time.perf_counter() - started_at) * 1000
    )
    gateway_overhead_ms = max(
        0,
        total_latency_ms - max(0, int(provider_time_ms)),
    )

    await enqueue_trace(
        trace_id=request_id,
        team_id=str(principal.team.id),
        api_key_id=str(principal.api_key.id),
        route="/v1/chat/completions",
        status=status,
        latency_ms=total_latency_ms,
        gateway_overhead_ms=gateway_overhead_ms,
        provider=provider.name if provider is not None else None,
        model_name=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_inr=cost_inr,
        cache_hit=cache_hit,
        fallback_used=fallback_used,
        error_type=error_type,
        metadata={
            "source": source,
            **({"ab_variant": ab_variant} if ab_variant else {}),
        },
    )


def _cache_query_text(
    messages: list[dict[str, Any]],
    payload: dict[str, Any],
) -> str:
    """Build a deterministic cache query from sanitized request data."""

    cache_data = {
        "messages": messages,
        **{
            key: value
            for key, value in payload.items()
            if key not in {"messages", "model", "stream"}
        },
    }

    return json.dumps(
        cache_data,
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )


async def _validate_and_repair(
    *,
    provider,
    provider_name: str,
    payload: dict[str, Any],
    result: dict[str, Any],
    schema: dict[str, Any] | None,
    measured_call: Callable[[dict[str, Any]], Awaitable[Any]] | None = None,
) -> dict[str, Any]:

    if schema is None:
        return result

    try:
        content = result["choices"][0]["message"]["content"]
        validate_json_response(content, schema)
        return result

    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        ValidationError,
    ) as exc:
        validation_error = str(exc)

    # Exactly one repair attempt.
    repair_payload = copy.deepcopy(payload)

    repair_payload["messages"].append({
        "role": "user",
        "content": (
            "Your previous response did not satisfy the required JSON Schema. "
            "Return corrected JSON only. Do not add Markdown fences or "
            "explanatory text.\n\n"
            f"Required JSON Schema:\n{json.dumps(schema)}\n\n"
            f"Validation error:\n{validation_error}"
        ),
    })

    async def repair_call():
        if measured_call is not None:
            return await measured_call(repair_payload)
        return await provider.chat_completion(repair_payload)

    repaired = await resilience_manager.execute(
        provider_name=provider_name,
        operation=repair_call,
    )

    if not isinstance(repaired, dict):
        raise ValueError(
            "The JSON repair attempt returned an invalid response."
        )

    repaired_content = (
        repaired.get("choices", [{}])[0]
        .get("message", {})
        .get("content")
    )

    validate_json_response(repaired_content, schema)

    # Preserve total token usage across the original and repair calls.
    repaired["usage"] = _merge_usage(
        result.get("usage"),
        repaired.get("usage"),
    )

    return repaired


@router.post("/v1/chat/completions")
async def create_chat_completion(
    request: ChatCompletionRequest,
    http_request: Request,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
    chaos_header: str | None = Header(
        default=None,
        alias="X-Tomato-Chaos",
    ),
):

    request_id = _request_id()
    request_started_at = getattr(
        http_request.state,
        "gateway_received_at",
        time.perf_counter(),
    )
    provider_elapsed_seconds = 0.0

    async def timed_chat(provider, payload):
        nonlocal provider_elapsed_seconds
        started = time.perf_counter()
        try:
            return await provider.chat_completion(payload)
        finally:
            provider_elapsed_seconds += time.perf_counter() - started

    # -----------------------------------------------
    # GUARDRAILS: before provider calls and cache
    # -----------------------------------------------

    try:
        messages = prepare_messages(
            messages=[
                message.model_dump(exclude_none=True)
                for message in request.messages
            ],
            blocked_topics=principal.team.blocked_topics,
            redact_pii=settings.pii_redaction_enabled,
        )

        json_schema = get_json_schema(request.response_format)

    except ValueError as exc:
        return _openai_error(
            message=str(exc),
            error_type="guardrail_violation",
            status_code=400,
        )

    if request.stream and json_schema is not None:
        return _openai_error(
            message=(
                "Streaming with response_format.type='json_schema' "
                "is not supported because the complete response must "
                "be validated before it is returned."
            ),
            error_type="unsupported_streaming_format",
            status_code=400,
        )

    # -----------------------------------------------
    # GOVERNANCE
    # -----------------------------------------------

    await gateway_governance.enforce_rate_limits(
        principal.team,
        principal.api_key,
    )

    decisions = routing_engine.select_candidates(
        requested_model=request.model,
        strategy=(
            principal.team.routing_strategy
            if request.model == "auto"
            else None
        ),
    )

    if not decisions:
        return _openai_error(
            message=(
                "No configured provider is available for "
                f"model '{request.model}'."
            ),
            error_type="provider_not_found",
            status_code=503,
        )

    simulated_failure_provider = _chaos_provider(chaos_header)
    if request.model == "auto":
        decisions, ab_variant = _apply_ab_routing(
            request_id,
            principal.team,
            decisions,
        )
    else:
        ab_variant = None

    # Resolve cache hits before provider-budget enforcement: a hit does not
    # consume provider tokens or incur provider spend. RPM still applies.
    cache_allowed = (
        not request.stream
        and settings.semantic_cache_enabled
        and not request.tools
        and not request.tool_choice
        and simulated_failure_provider is None
        and ab_variant is None
    )

    if cache_allowed:
        for decision in decisions:
            cache_payload = _provider_payload(
                request,
                decision.selected_model,
                messages,
            )
            cache_query = _cache_query_text(messages, cache_payload)
            cached = await semantic_cache.get(
                db,
                team_id=principal.team.id,
                model_name=decision.selected_model,
                query_text=cache_query,
            )

            if cached is not None:
                cached_response = copy.deepcopy(cached)
                cached_response["id"] = f"chatcmpl-{uuid.uuid4().hex}"
                cached_response["created"] = int(time.time())
                cached_response["model"] = decision.selected_model

                await _trace_request(
                    request_id=request_id,
                    principal=principal,
                    started_at=request_started_at,
                    status="success",
                    model=decision.selected_model,
                    cache_hit=True,
                    source="semantic_cache",
                )

                return JSONResponse(
                    content=cached_response,
                    headers={
                        "X-Request-ID": request_id,
                        "X-Tomato-Cache": "HIT",
                    },
                )

    # Conservative provider-budget preflight. The transaction-scoped
    # Atomic Redis reservations include other in-flight requests from this team
    # without serializing slow provider inference.
    prompt_text = json.dumps(messages, ensure_ascii=False, default=str)
    estimated_prompt_tokens = max(1, (len(prompt_text) + 3) // 4)
    requested_completion_tokens = (
        request.max_tokens
        or request.max_completion_tokens
        or settings.budget_default_completion_tokens
    )
    estimated_total_tokens = (
        estimated_prompt_tokens + requested_completion_tokens
    )
    estimated_costs = [
        gateway_governance.calculate_cost_inr(
            decision.provider,
            estimated_prompt_tokens,
            requested_completion_tokens,
        )
        for decision in decisions
    ]
    if not request.stream:
        await gateway_governance.enforce_budgets(
            db,
            principal.team,
            estimated_tokens=estimated_total_tokens,
            estimated_cost_inr=max(estimated_costs, default=0),
            reservation_id=request_id,
        )

    # -----------------------------------------------
    # NON-STREAMING COMPLETION
    # -----------------------------------------------

    if not request.stream:

        last_error = None
        last_provider = None
        selected_provider_latency_ms = 0

        for decision_index, decision in enumerate(decisions):

            provider = decision.provider
            last_provider = provider
            provider_elapsed_before = provider_elapsed_seconds
            started_at = time.perf_counter()

            payload = _provider_payload(
                request,
                decision.selected_model,
                messages,
            )

            # Avoid caching tool calls and requests with tools.
            cache_allowed = (
                settings.semantic_cache_enabled
                and not request.tools
                and not request.tool_choice
                and simulated_failure_provider is None
                and ab_variant is None
            )

            query_text = _cache_query_text(messages, payload)

            try:
                _provider_failure(
                    provider.name,
                    simulated_failure_provider,
                )

                result = await resilience_manager.execute(
                    provider_name=provider.name,
                    operation=lambda: timed_chat(provider, payload),
                )

                if not isinstance(result, dict):
                    raise ProviderError(
                        "Invalid provider response",
                        provider=provider.name,
                        retryable=False,
                    )

                result = await _validate_and_repair(
                    provider=provider,
                    provider_name=provider.name,
                    payload=payload,
                    result=result,
                    schema=json_schema,
                    measured_call=lambda repair_payload: timed_chat(
                        provider,
                        repair_payload,
                    ),
                )
                selected_provider_latency_ms = int(
                    (provider_elapsed_seconds - provider_elapsed_before) * 1000
                )

                result["model"] = decision.selected_model
                result.setdefault(
                    "id",
                    f"chatcmpl-{uuid.uuid4().hex}",
                )
                result.setdefault("object", "chat.completion")
                result.setdefault("created", int(time.time()))
                result.setdefault("choices", [])

                usage = result.get("usage")

                await _record_if_usage_available(
                    db=db,
                    principal=principal,
                    provider=provider,
                    model=decision.selected_model,
                    usage=usage if isinstance(usage, dict) else None,
                    started_at=started_at,
                    request_id=request_id,
                    reservation_id=request_id,
                )

                if not request.tools and not request.tool_choice:
                    schedule_shadow_request(
                        payload=payload,
                        principal=principal,
                        request_id=request_id,
                        primary_provider=provider.name,
                        primary_model=decision.selected_model,
                        primary_response=result,
                        primary_latency_ms=selected_provider_latency_ms,
                        primary_cost_inr=(
                            gateway_governance.calculate_cost_inr(
                                provider,
                                int((usage or {}).get("prompt_tokens", 0)),
                                int((usage or {}).get("completion_tokens", 0)),
                            )
                            if isinstance(usage, dict)
                            else 0
                        ),
                        routing_variant=ab_variant,
                    )

                if cache_allowed:
                    await semantic_cache.set(
                        db,
                        team_id=principal.team.id,
                        model_name=decision.selected_model,
                        query_text=query_text,
                        response=result,
                    )

                await _trace_request(
                    request_id=request_id,
                    principal=principal,
                    started_at=request_started_at,
                    status="success",
                    provider=provider,
                    model=decision.selected_model,
                    usage=usage if isinstance(usage, dict) else None,
                    fallback_used=decision_index > 0,
                    source="provider",
                    ab_variant=ab_variant,
                    provider_time_ms=int(provider_elapsed_seconds * 1000),
                )

                return JSONResponse(
                    content=result,
                    headers={
                        "X-Request-ID": request_id,
                        "X-Tomato-Cache": "MISS",
                        **({"X-Tomato-AB-Variant": ab_variant} if ab_variant else {}),
                    },
                )

            except HTTPException:
                raise

            except (ValidationError, ValueError) as exc:
                await gateway_governance.release_budget_reservation(
                    principal.team.id,
                    request_id,
                )
                logger.warning(
                    "Structured response validation failed for provider %s",
                    provider.name,
                )

                await _trace_request(
                    request_id=request_id,
                    principal=principal,
                    started_at=request_started_at,
                    status="error",
                    provider=provider,
                    model=decision.selected_model,
                    fallback_used=decision_index > 0,
                    error_type="structured_output_validation_error",
                    source="structured_output_validation",
                    ab_variant=ab_variant,
                    provider_time_ms=int(provider_elapsed_seconds * 1000),
                )

                return _openai_error(
                    message=(
                        "The provider response did not satisfy the "
                        f"required JSON Schema after one repair attempt: {exc}"
                    ),
                    error_type="structured_output_validation_error",
                    status_code=502,
                )

            except ProviderError as exc:
                last_error = exc
                logger.warning(
                    "Provider %s failed; trying fallback: %s",
                    provider.name,
                    redact_text(str(exc)),
                )
                continue

            except Exception as exc:
                last_error = exc
                logger.error(
                    "Unexpected provider error from %s (type=%s): %s",
                    provider.name,
                    type(exc).__name__,
                    redact_text(str(exc)),
                )
                continue

        message = (
            str(last_error)
            if last_error
            else "All configured providers failed."
        )

        await gateway_governance.release_budget_reservation(
            principal.team.id,
            request_id,
        )

        await _trace_request(
            request_id=request_id,
            principal=principal,
            started_at=request_started_at,
            status="error",
            provider=last_provider,
            error_type=(
                type(last_error).__name__
                if last_error else "ProviderError"
            ),
            fallback_used=len(decisions) > 1,
            source="provider_failure",
            ab_variant=ab_variant,
            provider_time_ms=int(provider_elapsed_seconds * 1000),
        )

        return _openai_error(
            message=message,
            error_type="provider_error",
            status_code=503,
        )

    # Streaming requests cannot use the semantic response cache. Reserve
    # budget before returning the SSE response; release after usage commit
    # or when the stream ends without provider usage.
    if request.stream:
        await gateway_governance.enforce_budgets(
            db,
            principal.team,
            estimated_tokens=estimated_total_tokens,
            estimated_cost_inr=max(estimated_costs, default=0),
            reservation_id=request_id,
        )

    # -----------------------------------------------
    # STREAMING COMPLETION
    # -----------------------------------------------

    async def generate_stream() -> AsyncIterator[str]:

        last_error = None
        selected_iterator = None
        selected_decision = None
        first_chunk = None

        for decision in decisions:

            provider = decision.provider

            try:
                _provider_failure(
                    provider.name,
                    simulated_failure_provider,
                )

                payload = _provider_payload(
                    request,
                    decision.selected_model,
                    messages,
                )

                async def open_stream():
                    iterator = provider.stream_chat_completion(
                        payload
                    ).__aiter__()
                    nonlocal provider_elapsed_seconds
                    started = time.perf_counter()
                    try:
                        first = await anext(iterator)
                    finally:
                        provider_elapsed_seconds += time.perf_counter() - started
                    return iterator, first

                selected_iterator, first_chunk = (
                    await resilience_manager.execute(
                        provider_name=provider.name,
                        operation=open_stream,
                    )
                )

                selected_decision = decision
                break

            except StopAsyncIteration:
                last_error = ProviderError(
                    "Provider returned an empty stream",
                    provider=provider.name,
                    retryable=True,
                )

            except ProviderError as exc:
                last_error = exc

            except Exception as exc:
                last_error = exc

        if selected_iterator is None:
            await gateway_governance.release_budget_reservation(
                principal.team.id,
                request_id,
            )
            message = (
                str(last_error)
                if last_error
                else "All providers failed."
            )

            await _trace_request(
                request_id=request_id,
                principal=principal,
                started_at=request_started_at,
                status="error",
                error_type=(
                    type(last_error).__name__
                    if last_error else "ProviderError"
                ),
                fallback_used=len(decisions) > 1,
                source="stream_provider_failure",
                ab_variant=ab_variant,
                provider_time_ms=int(provider_elapsed_seconds * 1000),
            )

            yield (
                "data: "
                + json.dumps({
                    "error": {
                        "message": message,
                        "type": "provider_error",
                    }
                })
                + "\n\n"
            )
            yield "data: [DONE]\n\n"
            return

        provider = selected_decision.provider
        stream_usage = None
        stream_error_type = None

        async def next_provider_chunk():
            nonlocal provider_elapsed_seconds
            started = time.perf_counter()
            try:
                return await anext(selected_iterator)
            finally:
                provider_elapsed_seconds += time.perf_counter() - started

        try:
            first_usage = _extract_stream_usage(first_chunk)

            if first_usage is not None:
                stream_usage = first_usage

            yield first_chunk + "\n\n"

            while True:
                try:
                    chunk = await next_provider_chunk()
                except StopAsyncIteration:
                    break
                chunk_usage = _extract_stream_usage(chunk)

                if chunk_usage is not None:
                    stream_usage = chunk_usage

                yield chunk + "\n\n"

        except Exception as exc:
            stream_error_type = type(exc).__name__

            logger.error(
                "Streaming failed for provider %s (type=%s): %s",
                provider.name,
                type(exc).__name__,
                redact_text(str(exc)),
            )

            yield (
                "data: "
                + json.dumps({
                    "error": {
                        "message": str(exc),
                        "type": "stream_error",
                    }
                })
                + "\n\n"
            )

        finally:
            try:
                await _record_if_usage_available(
                    db=db,
                    principal=principal,
                    provider=provider,
                    model=selected_decision.selected_model,
                    usage=stream_usage,
                    started_at=request_started_at,
                    request_id=request_id,
                    reservation_id=request_id,
                )
            except Exception:
                logger.exception(
                    "Failed to persist streaming usage for %s",
                    request_id,
                )

            await _trace_request(
                request_id=request_id,
                principal=principal,
                started_at=request_started_at,
                status="error" if stream_error_type else "success",
                provider=provider,
                model=selected_decision.selected_model,
                usage=stream_usage,
                fallback_used=(
                    decisions.index(selected_decision) > 0
                ),
                error_type=stream_error_type,
                source="stream",
                ab_variant=ab_variant,
                provider_time_ms=int(provider_elapsed_seconds * 1000),
            )

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Request-ID": request_id,
            **({"X-Tomato-AB-Variant": ab_variant} if ab_variant else {}),
        },
    )


@router.get("/api/eval/cache/stats")
async def get_semantic_cache_stats(
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
):
    """Return semantic-cache metrics scoped to the authenticated team."""

    return await semantic_cache.stats(principal.team.id)


@router.get("/api/eval/shadow/stats")
async def get_shadow_traffic_stats(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
):
    """Return shadow-provider success/failure counters for this team."""
    return await get_shadow_stats(principal.team.id)


@router.get("/api/eval/shadow/report")
async def get_shadow_comparison_report(
    hours: int = 24,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    since = datetime.now(timezone.utc) - timedelta(hours=max(1, min(hours, 720)))
    result = await db.execute(
        select(ShadowComparison)
        .where(
            ShadowComparison.team_id == principal.team.id,
            ShadowComparison.created_at >= since,
        )
        .order_by(ShadowComparison.created_at.desc())
        .limit(1000)
    )
    comparisons = result.scalars().all()
    grouped: dict[str, list[ShadowComparison]] = {}
    for comparison in comparisons:
        grouped.setdefault(comparison.candidate_provider, []).append(comparison)

    providers = {}
    for name, entries in grouped.items():
        candidate_successes = sum(
            entry.candidate_status == "success" for entry in entries
        )
        similarities = [
            entry.output_similarity
            for entry in entries
            if entry.output_similarity is not None
        ]
        providers[name] = {
            "requests": len(entries),
            "candidate_success_rate": candidate_successes / len(entries),
            "average_candidate_latency_ms": round(
                sum(entry.candidate_latency_ms for entry in entries) / len(entries),
                2,
            ),
            "average_primary_latency_ms": round(
                sum(entry.primary_latency_ms for entry in entries) / len(entries),
                2,
            ),
            "average_candidate_cost_inr": round(
                sum(float(entry.candidate_cost_inr) for entry in entries) / len(entries),
                6,
            ),
            "average_primary_cost_inr": round(
                sum(float(entry.primary_cost_inr) for entry in entries) / len(entries),
                6,
            ),
            "average_output_similarity_f1": (
                round(sum(similarities) / len(similarities), 4)
                if similarities else None
            ),
        }

    return {
        "team_id": str(principal.team.id),
        "period_hours": max(1, min(hours, 720)),
        "comparisons": providers,
        "recent": [
            {
                "request_id": entry.request_id,
                "primary_provider": entry.primary_provider,
                "candidate_provider": entry.candidate_provider,
                "primary_status": entry.primary_status,
                "candidate_status": entry.candidate_status,
                "primary_latency_ms": entry.primary_latency_ms,
                "candidate_latency_ms": entry.candidate_latency_ms,
                "primary_cost_inr": float(entry.primary_cost_inr),
                "candidate_cost_inr": float(entry.candidate_cost_inr),
                "output_similarity_f1": entry.output_similarity,
                "routing_variant": entry.routing_variant,
                "created_at": entry.created_at.isoformat(),
            }
            for entry in comparisons
        ],
    }
