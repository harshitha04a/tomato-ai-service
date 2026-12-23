import json
from typing import Any, AsyncIterator

import httpx

from app.providers.base import BaseLLMProvider, ProviderError


def _is_retryable_provider_failure(status_code: int, message: str) -> bool:
    if status_code == 429 or status_code >= 500:
        return True

    error_text = message.lower()
    quota_error = any(
        marker in error_text
        for marker in (
            "resource_exhausted",
            "quota",
            "rate limit",
            "too many requests",
        )
    )
    return status_code in {400, 403} and quota_error


class OpenAICompatibleProvider(BaseLLMProvider):
    """Adapter for providers implementing OpenAI chat completions."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.endpoint = f"{self.base_url}/chat/completions"

        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        if self.api_key:
            self.headers["Authorization"] = f"Bearer {self.api_key}"

    def _normalize_payload(
        self,
        payload: dict[str, Any],
        streaming: bool = False,
    ) -> dict[str, Any]:
        data = dict(payload)

        requested_model = data.get("model")
        data["model"] = self.resolve_model(requested_model)
        data["stream"] = streaming

        # Preserve tools, tool_choice, response_format and other
        # OpenAI-compatible fields supplied by the gateway.
        return data

    async def chat_completion(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:

        data = self._normalize_payload(payload)

        timeout = httpx.Timeout(self.timeout_seconds)

        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                headers=self.headers,
            ) as client:

                response = await client.post(
                    self.endpoint,
                    json=data,
                )

                if response.status_code >= 400:
                    message = response.text[:2000]

                    raise ProviderError(
                        message=message,
                        provider=self.name,
                        status_code=response.status_code,
                        retryable=_is_retryable_provider_failure(
                            response.status_code,
                            message,
                        ),
                    )

                result = response.json()

                if not isinstance(result, dict):
                    raise ProviderError(
                        "Invalid provider response",
                        provider=self.name,
                        retryable=False,
                    )

                return result

        except ProviderError:
            raise

        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Provider timeout: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

        except httpx.RequestError as exc:
            raise ProviderError(
                f"Provider connection error: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

        except (ValueError, json.JSONDecodeError) as exc:
            raise ProviderError(
                f"Invalid JSON response: {exc}",
                provider=self.name,
                retryable=False,
            ) from exc

    async def _stream_request(
        self,
        payload: dict[str, Any],
    ) -> AsyncIterator[str]:

        data = self._normalize_payload(
            payload,
            streaming=True,
        )

        timeout = httpx.Timeout(
            connect=15,
            read=self.timeout_seconds,
            write=30,
            pool=15,
        )

        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                headers=self.headers,
            ) as client:

                async with client.stream(
                    "POST",
                    self.endpoint,
                    json=data,
                ) as response:

                    if response.status_code >= 400:
                        body = await response.aread()

                        raise ProviderError(
                            message=body.decode(
                                "utf-8",
                                errors="replace",
                            )[:2000],
                            provider=self.name,
                            status_code=response.status_code,
                            retryable=_is_retryable_provider_failure(
                                response.status_code,
                                body.decode(
                                    "utf-8",
                                    errors="replace",
                                ),
                            ),
                        )

                    async for line in response.aiter_lines():

                        if not line:
                            continue

                        if line.startswith("data:"):
                            yield line

                        elif line.startswith(":"):
                            continue

        except ProviderError:
            raise

        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Streaming timeout: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

        except httpx.RequestError as exc:
            raise ProviderError(
                f"Streaming connection error: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

    def stream_chat_completion(
        self,
        payload: dict[str, Any],
    ) -> AsyncIterator[str]:

        return self._stream_request(payload)

    async def health_check(self) -> bool:

        try:
            async with httpx.AsyncClient(
                timeout=10,
                headers=self.headers,
            ) as client:

                response = await client.get(
                    f"{self.base_url}/models"
                )

                return response.status_code < 500

        except Exception:
            return False


class OllamaProvider(OpenAICompatibleProvider):
    """Ollama using its OpenAI-compatible API."""

    pass