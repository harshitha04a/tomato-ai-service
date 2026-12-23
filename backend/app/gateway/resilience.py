import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.core.config import settings
from app.providers.base import ProviderError


def setting_value(*names, default):
    """Read the first available setting without assuming its name."""
    for name in names:
        value = getattr(settings, name, None)
        if value is not None:
            return value
    return default


@dataclass
class CircuitState:
    failures: int = 0
    opened_at: float | None = None
    half_open_in_progress: bool = False


class CircuitBreaker:
    """Provider-level circuit breaker."""

    def __init__(
        self,
        failure_threshold: int | None = None,
        reset_seconds: int | None = None,
    ):
        self.failure_threshold = (
            failure_threshold
            or setting_value(
                "provider_failure_threshold",
                "circuit_failure_threshold",
                default=5,
            )
        )

        self.reset_seconds = (
            reset_seconds
            or setting_value(
                "provider_circuit_reset_seconds",
                "circuit_reset_seconds",
                "circuit_reset_timeout_seconds",
                default=30,
            )
        )

        self._states: dict[str, CircuitState] = {}

    def _get_state(self, provider: str) -> CircuitState:
        if provider not in self._states:
            self._states[provider] = CircuitState()

        return self._states[provider]

    def allow_request(self, provider: str) -> bool:
        state = self._get_state(provider)

        if state.opened_at is None:
            return True

        elapsed = time.monotonic() - state.opened_at

        if elapsed < self.reset_seconds:
            return False

        # Permit only one half-open probe.
        if state.half_open_in_progress:
            return False

        state.half_open_in_progress = True
        return True

    def record_success(self, provider: str) -> None:
        state = self._get_state(provider)

        state.failures = 0
        state.opened_at = None
        state.half_open_in_progress = False

    def record_failure(self, provider: str) -> None:
        state = self._get_state(provider)

        state.failures += 1
        state.half_open_in_progress = False

        if state.failures >= self.failure_threshold:
            state.opened_at = time.monotonic()

    def get_status(self) -> dict[str, dict[str, Any]]:
        result = {}

        for provider, state in self._states.items():
            is_open = (
                state.opened_at is not None
                and time.monotonic() - state.opened_at
                < self.reset_seconds
            )

            result[provider] = {
                "failures": state.failures,
                "open": is_open,
                "opened_at": state.opened_at,
            }

        return result


class ResilienceManager:
    """Retries provider calls and manages circuit-breaker state."""

    def __init__(self):
        self.circuit_breaker = CircuitBreaker()

        self.max_retries = setting_value(
            "provider_max_retries",
            "max_retries",
            "retry_count",
            default=2,
        )

        self.base_delay = setting_value(
            "retry_base_delay_seconds",
            "provider_retry_base_delay",
            "retry_base_delay",
            default=0.5,
        )

    async def execute(
        self,
        provider_name: str,
        operation: Callable[[], Awaitable[Any]],
    ) -> Any:

        if not self.circuit_breaker.allow_request(provider_name):
            raise ProviderError(
                message="Provider circuit is open",
                provider=provider_name,
                retryable=True,
            )

        last_error = None

        for attempt in range(self.max_retries + 1):
            try:
                result = await operation()

                self.circuit_breaker.record_success(provider_name)

                return result

            except ProviderError as exc:
                last_error = exc

                if not exc.retryable:
                    self.circuit_breaker.record_failure(
                        provider_name
                    )
                    raise

                self.circuit_breaker.record_failure(
                    provider_name
                )

                if attempt >= self.max_retries:
                    break

            except Exception as exc:
                last_error = ProviderError(
                    message=str(exc),
                    provider=provider_name,
                    retryable=True,
                )

                self.circuit_breaker.record_failure(
                    provider_name
                )

                if attempt >= self.max_retries:
                    break

            delay = min(
                self.base_delay * (2 ** attempt),
                10,
            )

            await asyncio.sleep(delay)

        if last_error:
            raise last_error

        raise ProviderError(
            message="Provider request failed",
            provider=provider_name,
        )


resilience_manager = ResilienceManager()