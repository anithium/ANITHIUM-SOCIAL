from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint_returns_healthy() -> None:
    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_versioned_status_endpoint() -> None:
    client = TestClient(app)
    response = client.get("/api/v1/status")

    assert response.status_code == 200
    assert response.json()["service"] == "anithium-social-api"
