from blackcoat.config import Settings, get_settings
from blackcoat.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_health_does_not_expose_secrets() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, environment="test")
    try:
        response = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "BlackCoat V2",
        "ai_enabled": False,
    }


def test_research_requires_development_access() -> None:
    response = client.post(
        "/api/v1/research",
        json={"query": "Explain the notice"},
    )
    assert response.status_code == 401


def test_research_rejects_invalid_query() -> None:
    response = client.post(
        "/api/v1/research",
        headers={"X-BlackCoat-Dev-Access": "synthetic-research-only"},
        json={"query": "short"},
    )
    assert response.status_code == 422


def test_research_returns_labelled_synthetic_source() -> None:
    response = client.post(
        "/api/v1/research",
        headers={"X-BlackCoat-Dev-Access": "synthetic-research-only"},
        json={"query": "Identify missing evidence in this GST notice"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "Identify missing evidence in this GST notice"
    assert body["sources"][0]["verified"] is False
    assert body["guard"]["allowed"] is True
    assert "not verified legal research" in body["answer"]


def test_research_is_disabled_in_production() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="production", malware_scan_backend="clamav"
    )
    try:
        response = client.post(
            "/api/v1/research",
            headers={"X-BlackCoat-Dev-Access": "synthetic-research-only"},
            json={"query": "Identify missing evidence"},
        )
    finally:
        # Remove only the override this test installed. Other test modules
        # install their own overrides (for example get_db) at import time and
        # must not be wiped out by this cleanup.
        app.dependency_overrides.pop(get_settings, None)
    assert response.status_code == 503
