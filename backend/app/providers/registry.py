
from typing import Optional

from app.core.config import settings
from app.providers.base import BaseLLMProvider
from app.providers.openai_compatible import (
    OllamaProvider,
    OpenAICompatibleProvider,
)


class ProviderRegistry:
    """Central registry for all configured LLM providers."""

    def __init__(self):
        self._providers: dict[str, BaseLLMProvider] = {}
        self._register_configured_providers()

    def register(self, provider: BaseLLMProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: str) -> Optional[BaseLLMProvider]:
        return self._providers.get(name)

    def list_providers(self) -> list[str]:
        return list(self._providers.keys())

    def all(self) -> list[BaseLLMProvider]:
        return list(self._providers.values())

    def _register_configured_providers(self) -> None:
        if settings.ollama_enabled:
            ollama = OllamaProvider(
                name="ollama",
                base_url=settings.ollama_base_url,
                api_key=settings.ollama_api_key,
                timeout_seconds=settings.ollama_timeout_seconds,
                default_model=settings.ollama_default_model,
                cost_per_1k_tokens=0.0,
                input_cost_per_1k_tokens_inr=settings.ollama_input_cost_per_1k_tokens_inr,
                output_cost_per_1k_tokens_inr=settings.ollama_output_cost_per_1k_tokens_inr,
                quality_score=0.70,
                priority=10,
                estimated_latency_ms=6000,
            )
            self.register(ollama)

        if settings.external_provider_enabled:
            external = OpenAICompatibleProvider(
                name=settings.external_provider_name,
                base_url=settings.external_provider_base_url,
                api_key=settings.external_provider_api_key,
                timeout_seconds=60,
                default_model=settings.external_provider_default_model,
                cost_per_1k_tokens=0.0,
                input_cost_per_1k_tokens_inr=settings.external_provider_input_cost_per_1k_tokens_inr,
                output_cost_per_1k_tokens_inr=settings.external_provider_output_cost_per_1k_tokens_inr,
                quality_score=0.85,
                priority=20,
                estimated_latency_ms=2500,
            )
            self.register(external)

        if settings.gemini_enabled:
            if not settings.gemini_api_key:
                raise ValueError(
                    "GEMINI_API_KEY is required when GEMINI_ENABLED is true."
                )

            gemini = OpenAICompatibleProvider(
                name="gemini",
                base_url=settings.gemini_base_url,
                api_key=settings.gemini_api_key,
                timeout_seconds=60,
                default_model=settings.gemini_default_model,
                cost_per_1k_tokens=0.0,
                input_cost_per_1k_tokens_inr=settings.gemini_input_cost_per_1k_tokens_inr,
                output_cost_per_1k_tokens_inr=settings.gemini_output_cost_per_1k_tokens_inr,
                quality_score=0.82,
                priority=30,
                estimated_latency_ms=3500,
            )
            self.register(gemini)

    def get_candidates(
        self,
        requested_model: str,
    ) -> list[BaseLLMProvider]:
        requested_model = requested_model.strip()

        if requested_model in {
            "auto",
            "cheapest",
            "fastest",
            "best-quality",
        }:
            return self.all()

        # Explicit provider/model syntax:
        # ollama/llama3.2:3b
        # groq/llama-3.3-70b-versatile
        if "/" in requested_model:
            provider_name, _ = requested_model.split("/", 1)
            provider = self.get(provider_name)

            return [provider] if provider else []

        # First, match configured default models.
        for provider in self.all():
            if provider.default_model == requested_model:
                return [provider]

        # Ollama can serve multiple locally installed models.
        # A model does not need to be the configured default.
        ollama = self.get("ollama")
        if ollama is not None:
            return [ollama]

        return []


provider_registry = ProviderRegistry()


def list_providers() -> list[str]:
    return provider_registry.list_providers()


def get_provider(name: str) -> Optional[BaseLLMProvider]:
    return provider_registry.get(name)
