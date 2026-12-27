import asyncio
import os
import time
from typing import Protocol
from uuid import uuid4

import httpx

from app.models import ChatCompletionRequest


class Provider(Protocol):
    name: str

    async def complete(self, request: ChatCompletionRequest) -> dict:
        ...


class MockProvider:
    name = "mock"

    async def complete(self, request: ChatCompletionRequest) -> dict:
        user_text = next(
            (message.content for message in reversed(request.messages) if message.role == "user"),
            "",
        )
        return {
            "id": f"chatcmpl-{uuid4().hex}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": request.model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": f"Gateway mock response: {user_text}"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }


class HTTPProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 30.0,
    ):
        self.name = name
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout

    async def complete(self, request: ChatCompletionRequest) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                self.base_url,
                headers=headers,
                json=request.model_dump(exclude={"stream"}),
            )
            response.raise_for_status()
            return response.json()


class CircuitBreaker:
    def __init__(self, failures_before_open: int = 3, reset_seconds: float = 30):
        self.failures_before_open = failures_before_open
        self.reset_seconds = reset_seconds
        self.failures = 0
        self.opened_at: float | None = None

    def is_open(self) -> bool:
        if self.opened_at is None:
            return False
        if time.monotonic() - self.opened_at >= self.reset_seconds:
            self.opened_at = None
            self.failures = 0
            return False
        return True

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failures_before_open:
            self.opened_at = time.monotonic()


class ProviderRouter:
    def __init__(
        self,
        names: tuple[str, ...],
        timeout: float,
        retries: int,
        language_routes: dict[str, tuple[str, ...]] | None = None,
    ):
        self.retries = retries
        names = tuple(name.strip().lower() for name in names)
        self.providers: list[Provider] = []
        self.breakers: dict[str, CircuitBreaker] = {}
        self.prices: dict[str, tuple[float | None, float | None]] = {}
        self.language_routes = {
            language.lower(): tuple(provider.lower() for provider in providers)
            for language, providers in (language_routes or {}).items()
        }
        unknown_providers = {
            provider
            for route in self.language_routes.values()
            for provider in route
            if provider not in names
        }
        if unknown_providers:
            raise ValueError(
                "Language routes reference providers not in GATEWAY_PROVIDERS: "
                + ", ".join(sorted(unknown_providers))
            )
        for name in names:
            provider = self._build_provider(name, timeout)
            self.providers.append(provider)
            self.breakers[name] = CircuitBreaker()
            input_price = self._provider_env(name, "INPUT_COST_PER_1M")
            output_price = self._provider_env(name, "OUTPUT_COST_PER_1M")
            self.prices[name] = (
                float(input_price) if input_price is not None else None,
                float(output_price) if output_price is not None else None,
            )

    def _build_provider(self, name: str, timeout: float) -> Provider:
        if name == "mock":
            return MockProvider()
        url = self._provider_env(name, "URL")
        if not url:
            raise RuntimeError(
                f"Provider '{name}' requires GATEWAY_PROVIDER_{name.upper()}_URL"
            )
        api_key = self._provider_env(name, "API_KEY")
        return HTTPProvider(name, url, api_key, timeout)

    @staticmethod
    def _provider_env(name: str, suffix: str) -> str | None:
        return os.getenv(f"GATEWAY_PROVIDER_{name.upper()}_{suffix}") or os.getenv(
            f"GATEWAY_PROVIDER_{name}_{suffix}"
        )

    async def complete(
        self,
        request: ChatCompletionRequest,
        language: str = "und",
    ) -> tuple[dict, str]:
        attempted: list[str] = []
        for provider in self._ordered_providers(request, language):
            breaker = self.breakers[provider.name]
            if breaker.is_open():
                attempted.append(f"{provider.name}:circuit_open")
                continue
            for attempt in range(self.retries + 1):
                try:
                    response = await provider.complete(request)
                    breaker.record_success()
                    return response, provider.name
                except (httpx.HTTPError, asyncio.TimeoutError) as exc:
                    breaker.record_failure()
                    attempted.append(f"{provider.name}:attempt_{attempt + 1}")
                    if attempt < self.retries:
                        await asyncio.sleep(min(0.1 * (2 ** attempt), 1.0))
        raise RuntimeError(f"All model providers failed ({', '.join(attempted)})")

    def _ordered_providers(
        self,
        request: ChatCompletionRequest,
        language: str = "und",
    ) -> list[Provider]:
        prompt_chars = sum(len(message.content) for message in request.messages)
        estimated_input_tokens = max(1, prompt_chars // 4)
        estimated_output_tokens = request.max_tokens or 512
        configured_order = {provider.name: index for index, provider in enumerate(self.providers)}

        def estimated_cost(provider: Provider) -> float | None:
            input_price, output_price = self.prices[provider.name]
            if input_price is None or output_price is None:
                return None
            return (
                estimated_input_tokens * input_price
                + estimated_output_tokens * output_price
            ) / 1_000_000

        language_priority = self.language_routes.get(language, ())
        by_name = {provider.name: provider for provider in self.providers}
        prioritized = [by_name[name] for name in language_priority]
        remainder = [provider for provider in self.providers if provider.name not in language_priority]
        return prioritized + sorted(
            remainder,
            key=lambda provider: (
                estimated_cost(provider) is None,
                estimated_cost(provider) if estimated_cost(provider) is not None else 0,
                configured_order[provider.name],
            ),
        )
