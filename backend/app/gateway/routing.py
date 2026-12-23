from dataclasses import dataclass

from app.core.config import settings
from app.providers.base import BaseLLMProvider
from app.providers.registry import provider_registry


@dataclass
class RoutingDecision:
    provider: BaseLLMProvider
    requested_model: str
    selected_model: str
    strategy: str


class RoutingEngine:
    """Select providers according to routing strategy."""

    VALID_STRATEGIES = {
        "auto",
        "cheapest",
        "fastest",
        "best-quality",
    }

    def __init__(self):
        self.registry = provider_registry

    @staticmethod
    def _estimated_cost_per_1k(provider: BaseLLMProvider) -> float:
        """Estimate blended cost using a 50/50 input/output token mix."""
        input_rate = provider.input_cost_per_1k_tokens_inr
        output_rate = provider.output_cost_per_1k_tokens_inr
        if input_rate is not None and output_rate is not None:
            return (float(input_rate) + float(output_rate)) / 2
        return float(provider.cost_per_1k_tokens or 0)

    def _sort_candidates(
        self,
        providers: list[BaseLLMProvider],
        strategy: str,
    ) -> list[BaseLLMProvider]:

        if strategy == "cheapest":
            return sorted(
                providers,
                key=lambda p: (
                    self._estimated_cost_per_1k(p),
                    p.priority,
                ),
            )

        if strategy == "fastest":
            return sorted(
                providers,
                key=lambda p: (
                    p.estimated_latency_ms,
                    p.priority,
                ),
            )

        if strategy == "best-quality":
            return sorted(
                providers,
                key=lambda p: (
                    -p.quality_score,
                    p.priority,
                ),
            )

        # Auto uses quality, latency and cost as a combined score.
        # These weights are initial defaults and can later be
        # made configurable per team.
        if strategy == "auto":

            def score(provider: BaseLLMProvider):
                latency_score = 1 / max(
                    provider.estimated_latency_ms,
                    1,
                )

                return (
                    provider.quality_score * 0.50
                    + latency_score * 1000 * 0.25
                    - self._estimated_cost_per_1k(provider) * 0.25
                )

            return sorted(
                providers,
                key=score,
                reverse=True,
            )

        return sorted(
            providers,
            key=lambda p: p.priority,
        )

    def select_candidates(
        self,
        requested_model: str,
        strategy: str | None = None,
    ) -> list[RoutingDecision]:

        selected_strategy = (
            strategy
            or (
                "auto"
                if requested_model == "auto"
                else requested_model
                if requested_model in self.VALID_STRATEGIES
                else "auto"
            )
        )

        if selected_strategy not in self.VALID_STRATEGIES:
            selected_strategy = "auto"

        providers = self.registry.get_candidates(
            requested_model
        )

        # If an explicit model was supplied, use its provider.
        if (
            requested_model not in self.VALID_STRATEGIES
            and "/" in requested_model
        ):
            provider_name, model_name = requested_model.split(
                "/",
                1,
            )

            provider = self.registry.get(provider_name)

            if not provider:
                return []

            return [
                RoutingDecision(
                    provider=provider,
                    requested_model=requested_model,
                    selected_model=model_name,
                    strategy="explicit",
                )
            ]

        # For a plain model name, use the matching provider only.
        if (
            requested_model not in self.VALID_STRATEGIES
            and requested_model != "auto"
        ):
            return [
                RoutingDecision(
                    provider=provider,
                    requested_model=requested_model,
                    selected_model=requested_model,
                    strategy="explicit",
                )
                for provider in providers
            ]

        providers = self._sort_candidates(
            providers,
            selected_strategy,
        )

        decisions = []

        for provider in providers:

            model = provider.default_model

            if not model:
                continue

            decisions.append(
                RoutingDecision(
                    provider=provider,
                    requested_model=requested_model,
                    selected_model=model,
                    strategy=selected_strategy,
                )
            )

        return decisions


routing_engine = RoutingEngine()