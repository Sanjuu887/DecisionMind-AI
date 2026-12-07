from fastapi.testclient import TestClient

from app.api.v1.routes import health
from app.db.session import DatabaseUnavailableError
from app.main import app
from app.services.qdrant import QdrantUnavailableError


def test_infrastructure_health_reports_each_service(monkeypatch) -> None:
    monkeypatch.setattr(health, "check_database_connection", lambda: None)
    monkeypatch.setattr(health, "check_qdrant_connection", lambda: None)

    with TestClient(app) as client:
        response = client.get("/api/v1/health/infrastructure")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "services": {"backend": "healthy", "postgres": "healthy", "qdrant": "healthy"},
    }


def test_infrastructure_health_is_unhealthy_when_dependencies_fail(monkeypatch) -> None:
    def unavailable() -> None:
        raise DatabaseUnavailableError("PostgreSQL is unavailable")

    def qdrant_unavailable() -> None:
        raise QdrantUnavailableError("Qdrant is unavailable")

    monkeypatch.setattr(health, "check_database_connection", unavailable)
    monkeypatch.setattr(health, "check_qdrant_connection", qdrant_unavailable)

    with TestClient(app) as client:
        response = client.get("/api/v1/health/infrastructure")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unhealthy",
        "services": {"backend": "healthy", "postgres": "unavailable", "qdrant": "unavailable"},
    }
