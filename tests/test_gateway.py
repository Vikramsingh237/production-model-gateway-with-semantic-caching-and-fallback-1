import pytest
from fastapi.testclient import TestClient

from app.main import app, cache


@pytest.fixture(autouse=True)
def clear_cache():
    cache._entries.clear()


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_mock_completion_and_semantic_cache():
    with TestClient(app) as client:
        first = client.post("/v1/chat/completions", json={
            "model": "test-model",
            "messages": [{"role": "user", "content": "Explain photosynthesis"}],
        })
        second = client.post("/v1/chat/completions", json={
            "model": "test-model",
            "messages": [{"role": "user", "content": "Explain photosynthesis please"}],
        })

    assert first.status_code == 200
    assert first.json()["gateway"]["cache"] == "miss"
    assert first.json()["gateway"]["provider"] == "mock"
    assert first.json()["gateway"]["language"] == "und"
    assert second.status_code == 200
    assert second.json()["gateway"]["cache"] == "hit"


def test_cache_does_not_cross_model_or_generation_settings():
    with TestClient(app) as client:
        request = {
            "model": "model-a",
            "temperature": 0.2,
            "messages": [{"role": "user", "content": "Explain photosynthesis"}],
        }
        client.post("/v1/chat/completions", json=request)

        other_model = {**request, "model": "model-b"}
        other_temperature = {**request, "temperature": 1.2}
        model_response = client.post("/v1/chat/completions", json=other_model)
        temperature_response = client.post("/v1/chat/completions", json=other_temperature)

    assert model_response.json()["gateway"]["cache"] == "miss"
    assert temperature_response.json()["gateway"]["cache"] == "miss"


def test_completion_reports_detected_language():
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "messages": [{"role": "user", "content": "Hola, ¿cómo estás?"}],
        })

    assert response.status_code == 200
    assert response.json()["gateway"]["language"] == "es"


def test_api_key_protects_gateway_endpoints(monkeypatch):
    monkeypatch.setenv("GATEWAY_REQUIRE_API_KEY", "true")
    monkeypatch.setenv("GATEWAY_API_KEY", "test-token")

    with TestClient(app) as client:
        missing_key = client.get("/metrics")
        wrong_key = client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer wrong"},
            json={"messages": [{"role": "user", "content": "hello"}]},
        )
        valid_key = client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer test-token"},
            json={"messages": [{"role": "user", "content": "hello"}]},
        )

    assert missing_key.status_code == 401
    assert wrong_key.status_code == 401
    assert valid_key.status_code == 200


def test_api_key_requirement_fails_closed_when_secret_missing(monkeypatch):
    monkeypatch.setenv("GATEWAY_REQUIRE_API_KEY", "true")
    monkeypatch.delenv("GATEWAY_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/metrics")

    assert response.status_code == 503
