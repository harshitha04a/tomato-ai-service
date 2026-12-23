import asyncio

import pytest

from app.core.config import settings
from app.gateway.semantic_cache import SemanticCacheService
from app.providers.openai_compatible import _is_retryable_provider_failure
from app.providers.registry import ProviderRegistry
from app.workers import eval_worker


def test_hosted_registry_orders_groq_before_gemini(monkeypatch):
    monkeypatch.setattr(settings, "ollama_enabled", False)
    monkeypatch.setattr(settings, "external_provider_enabled", True)
    monkeypatch.setattr(settings, "external_provider_name", "groq")
    monkeypatch.setattr(settings, "external_provider_base_url", "https://groq.test/v1")
    monkeypatch.setattr(settings, "external_provider_api_key", "test-groq-key")
    monkeypatch.setattr(settings, "external_provider_default_model", "openai/gpt-oss-20b")
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini-key")
    registry = ProviderRegistry()

    assert registry.list_providers() == ["groq", "gemini"]
    assert [provider.name for provider in registry.get_candidates("auto")] == [
        "groq",
        "gemini",
    ]


@pytest.mark.parametrize(
    ("status_code", "message", "retryable"),
    [
        (429, "quota exceeded", True),
        (403, "RESOURCE_EXHAUSTED: quota reached", True),
        (400, "Invalid request", False),
        (503, "upstream unavailable", True),
    ],
)
def test_provider_quota_and_server_failures_are_retryable(
    status_code,
    message,
    retryable,
):
    assert _is_retryable_provider_failure(status_code, message) is retryable


@pytest.mark.asyncio
async def test_semantic_cache_model_failure_falls_through_to_miss(monkeypatch):
    cache = SemanticCacheService()
    rollback_calls = []

    async def fail_model():
        raise ImportError("model dependency is unavailable")

    class FakeSession:
        async def rollback(self):
            rollback_calls.append(True)

    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    monkeypatch.setattr(cache, "_embed", fail_model)

    assert await cache.get(
        FakeSession(),
        team_id="team-id",
        model_name="model",
        query_text="synthetic test",
    ) is None
    assert rollback_calls == [True]


@pytest.mark.asyncio
async def test_in_process_evaluation_worker_stops_cleanly(monkeypatch):
    started = asyncio.Event()
    never_finishes = asyncio.Event()

    async def worker():
        started.set()
        await never_finishes.wait()

    monkeypatch.setattr(settings, "evaluation_worker_enabled", True)
    monkeypatch.setattr(eval_worker, "evaluation_worker", worker)

    eval_worker.start_evaluation_worker()
    await started.wait()
    await eval_worker.stop_evaluation_worker()

    assert eval_worker._worker_task is None
