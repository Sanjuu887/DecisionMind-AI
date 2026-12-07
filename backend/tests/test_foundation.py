from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.core.exceptions import DecisionMindError
from app.main import app


def _remove_temporary_route(path: str) -> None:
    app.router.routes[:] = [
        route for route in app.router.routes if getattr(route, "path", None) != path
    ]


def test_application_starts_and_openapi_metadata_is_available() -> None:
    with TestClient(app) as client:
        openapi = client.get("/openapi.json")

    assert openapi.status_code == 200
    assert openapi.json()["info"]["title"] == "DecisionMind AI API"
    assert openapi.json()["info"]["version"] == "0.1.0"


def test_request_id_is_generated_when_missing() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    request_id = response.headers["X-Request-ID"]
    assert len(request_id) > 0
    assert request_id.replace("-", "").isalnum()


def test_valid_request_id_is_preserved() -> None:
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/health",
            headers={"X-Request-ID": "request_2026.12"},
        )

    assert response.headers["X-Request-ID"] == "request_2026.12"


def test_invalid_request_ids_are_replaced() -> None:
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/health",
            headers={"X-Request-ID": "invalid request id"},
        )

    request_id = response.headers["X-Request-ID"]
    assert request_id != "invalid request id"
    assert len(request_id) <= 128
    assert all(character.isalnum() or character in "-_" for character in request_id)


def test_http_and_validation_errors_use_documented_structure() -> None:
    path = "/_test-foundation-validation"

    test_router = APIRouter()

    @test_router.get(path)
    def validation_route(count: int) -> dict[str, int]:
        return {"count": count}

    app.include_router(test_router)
    try:
        with TestClient(app) as client:
            validation = client.get(path, params={"count": "not-an-int"})
            not_found = client.get("/definitely-not-a-route")
    finally:
        _remove_temporary_route(path)

    assert validation.status_code == 422
    assert validation.headers["X-Request-ID"]
    validation_body = validation.json()["error"]
    assert validation_body["code"] == "validation_error"
    assert validation_body["details"]["errors"]
    assert "not-an-int" not in validation.text

    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "not_found"
    assert not_found.headers["X-Request-ID"]


def test_application_and_unexpected_errors_have_safe_structures() -> None:
    application_path = "/_test-foundation-application-error"
    unexpected_path = "/_test-foundation-unexpected-error"

    class TestApplicationError(DecisionMindError):
        code = "test_application_error"
        status_code = 409

    test_router = APIRouter()

    @test_router.get(application_path)
    def application_error_route() -> None:
        raise TestApplicationError("A safe application message")

    @test_router.get(unexpected_path)
    def unexpected_error_route() -> None:
        raise RuntimeError("secret stack detail")

    app.include_router(test_router)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            application_error = client.get(application_path)
            unexpected_error = client.get(unexpected_path)
    finally:
        _remove_temporary_route(application_path)
        _remove_temporary_route(unexpected_path)

    assert application_error.status_code == 409
    assert application_error.json()["error"] == {
        "code": "test_application_error",
        "message": "A safe application message",
        "details": None,
        "request_id": application_error.headers["X-Request-ID"],
    }

    assert unexpected_error.status_code == 500
    unexpected_body = unexpected_error.json()["error"]
    assert unexpected_body["code"] == "internal_error"
    assert unexpected_body["message"] == "An unexpected internal error occurred"
    assert "secret stack detail" not in unexpected_error.text
    assert unexpected_error.headers["X-Request-ID"]


def test_cors_uses_configured_origins() -> None:
    with TestClient(app) as client:
        allowed = client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        for origin in (
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ):
            for endpoint in ("register", "login"):
                preflight = client.options(
                    f"/api/v1/auth/{endpoint}",
                    headers={
                        "Origin": origin,
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )
                assert preflight.status_code == 200
                assert preflight.headers["Access-Control-Allow-Origin"] == origin
                assert preflight.headers["Access-Control-Allow-Credentials"] == "true"
        disallowed = client.options(
            "/api/v1/health",
            headers={
                "Origin": "https://not-local.example",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert allowed.status_code == 200
    assert allowed.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert "Access-Control-Allow-Origin" not in disallowed.headers
