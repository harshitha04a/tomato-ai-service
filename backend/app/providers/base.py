from abc import ABC, abstractmethod
from typing import Any, AsyncIterator


class ProviderError(Exception):
    """Normalized provider error."""

    def __init__(
        self,
        message: str,
        provider: str,
        status_code: int | None = None,
        retryable: bool = True,
    ):
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable


class BaseLLMProvider(ABC):
    """Common interface implemented by all LLM providers."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None = None,
        timeout_seconds: float = 120,
        default_model: str | None = None,
        cost_per_1k_tokens: float = 0.0,
        input_cost_per_1k_tokens_inr: float | None = None,
        output_cost_per_1k_tokens_inr: float | None = None,
        quality_score: float = 0.8,
        priority: int = 100,
        estimated_latency_ms: float = 5000,
    ):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.default_model = default_model
        self.cost_per_1k_tokens = cost_per_1k_tokens
        self.input_cost_per_1k_tokens_inr = input_cost_per_1k_tokens_inr
        self.output_cost_per_1k_tokens_inr = output_cost_per_1k_tokens_inr
        self.quality_score = quality_score
        self.priority = priority
        self.estimated_latency_ms = estimated_latency_ms

    @abstractmethod
    async def chat_completion(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a non-streaming chat completion."""
        raise NotImplementedError

    @abstractmethod
    def stream_chat_completion(
        self,
        payload: dict[str, Any],
    ) -> AsyncIterator[str]:
        """Stream OpenAI-compatible SSE lines."""
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> bool:
        """Check whether the provider is reachable."""
        raise NotImplementedError

    def resolve_model(self, requested_model: str | None) -> str:
        if requested_model and requested_model not in {
            "auto",
            "cheapest",
            "fastest",
            "best-quality",
        }:
            return requested_model

        if not self.default_model:
            raise ProviderError(
                "No default model configured",
                provider=self.name,
                retryable=False,
            )

        return self.default_model