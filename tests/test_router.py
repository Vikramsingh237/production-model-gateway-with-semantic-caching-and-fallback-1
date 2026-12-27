import pytest

from app.models import ChatCompletionRequest
from app.providers import ProviderRouter


@pytest.mark.asyncio
async def test_fallback_to_available_provider(monkeypatch):
    monkeypatch.setenv("GATEWAY_PROVIDER_MISSING_URL", "http://127.0.0.1:1")
    router = ProviderRouter(("missing", "mock"), timeout=1, retries=0)

    response, provider = await router.complete(ChatCompletionRequest(
        messages=[{"role": "user", "content": "hello"}],
    ))

    assert provider == "mock"
    assert response["choices"][0]["message"]["role"] == "assistant"


@pytest.mark.asyncio
async def test_cost_routing_selects_cheapest_configured_provider(monkeypatch):
    monkeypatch.setenv("GATEWAY_PROVIDER_EXPENSIVE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("GATEWAY_PROVIDER_EXPENSIVE_INPUT_COST_PER_1M", "10")
    monkeypatch.setenv("GATEWAY_PROVIDER_EXPENSIVE_OUTPUT_COST_PER_1M", "10")
    monkeypatch.setenv("GATEWAY_PROVIDER_CHEAP_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("GATEWAY_PROVIDER_CHEAP_INPUT_COST_PER_1M", "1")
    monkeypatch.setenv("GATEWAY_PROVIDER_CHEAP_OUTPUT_COST_PER_1M", "1")
    router = ProviderRouter(("expensive", "cheap"), timeout=1, retries=0)

    assert [provider.name for provider in router._ordered_providers(
        ChatCompletionRequest(messages=[{"role": "user", "content": "hello"}])
    )] == ["cheap", "expensive"]


def test_language_route_overrides_cost_priority(monkeypatch):
    monkeypatch.setenv("GATEWAY_PROVIDER_BACKUP_URL", "http://127.0.0.1:1")
    router = ProviderRouter(
        ("mock", "backup"),
        timeout=1,
        retries=0,
        language_routes={"es": ("backup",)},
    )
    request = ChatCompletionRequest(messages=[{"role": "user", "content": "Hola"}])

    assert [provider.name for provider in router._ordered_providers(request, "es")] == [
        "backup",
        "mock",
    ]
