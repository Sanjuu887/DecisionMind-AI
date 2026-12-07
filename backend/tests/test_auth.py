from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.models.auth import PasswordResetToken, RefreshSession, User
from app.services.passwords import verify_password
from app.services.tokens import decode_access_token, utc_now


@pytest.fixture
def auth_client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, factory, settings
    app.dependency_overrides.clear()
    engine.dispose()


def test_register_login_me_password_hash_and_duplicate(auth_client) -> None:
    client, factory, settings = auth_client

    register = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "  Test@Example.com ",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert register.status_code == 201
    assert register.json()["user"]["email"] == "test@example.com"
    assert "hashed_password" not in register.text
    assert register.cookies.get("dm_refresh")
    assert register.cookies.get("dm_csrf")

    with factory() as session:
        user = session.query(User).one()
        assert user.normalized_email == "test@example.com"
        assert verify_password(user.hashed_password, "StrongPassword123!")

    access = register.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["full_name"] == "Test User"

    duplicate = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Other Name",
            "email": "test@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert duplicate.status_code == 409


def test_login_invalid_and_refresh_rotation_logout(auth_client) -> None:
    client, factory, settings = auth_client
    register = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Rotation User",
            "email": "rotate@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert register.status_code == 201

    invalid = client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@example.com", "password": "WrongPassword123!"},
    )
    assert invalid.status_code == 401

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200

    refresh_cookie = login.cookies.get("dm_refresh")
    csrf_cookie = login.cookies.get("dm_csrf")
    assert refresh_cookie
    assert csrf_cookie

    first_refresh = client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf_cookie},
    )
    assert first_refresh.status_code == 200
    decode_access_token(first_refresh.json()["access_token"], settings)

    rotated_cookie = first_refresh.cookies.get("dm_refresh")
    rotated_csrf = first_refresh.cookies.get("dm_csrf")
    assert rotated_cookie
    assert rotated_cookie != refresh_cookie
    assert rotated_csrf

    client.cookies.set("dm_refresh", refresh_cookie)
    client.cookies.set("dm_csrf", csrf_cookie)
    reuse = client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf_cookie},
    )
    assert reuse.status_code == 401

    client.cookies.set("dm_refresh", rotated_cookie)
    client.cookies.set("dm_csrf", rotated_csrf)
    logout = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": rotated_csrf},
    )
    assert logout.status_code == 200
    assert logout.json()["message"] == "Logged out"


def test_inactive_and_expired_access_rejected(auth_client) -> None:
    client, factory, settings = auth_client
    register = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Inactive User",
            "email": "inactive@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    access = register.json()["access_token"]

    with factory() as session:
        user = (
            session.query(User).filter_by(normalized_email="inactive@example.com").one()
        )
        user.is_active = False
        session.commit()

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 403

    protected = client.get("/api/v1/auth/me")
    assert protected.status_code == 401


def test_password_reset_token_is_single_use(auth_client) -> None:
    client, factory, settings = auth_client
    register = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Reset User",
            "email": "reset@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert register.status_code == 201

    forgot = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "reset@example.com"},
    )
    assert forgot.status_code == 200
    reset_token = forgot.json()["reset_token"]
    assert reset_token

    reset = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "password": "NewStrongPassword123!",
            "confirm_password": "NewStrongPassword123!",
        },
    )
    assert reset.status_code == 200

    reuse = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "password": "AnotherStrongPassword123!",
            "confirm_password": "AnotherStrongPassword123!",
        },
    )
    assert reuse.status_code == 400

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "reset@example.com", "password": "NewStrongPassword123!"},
    )
    assert login.status_code == 200


def test_demo_login_provisions_a_separate_development_account(auth_client) -> None:
    client, factory, _ = auth_client
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
        demo_login_enabled=True,
        demo_account_email="decisionmind-demo@example.test",
        demo_account_password="dedicated-demo-password-123",
    )
    app.dependency_overrides[get_app_settings] = lambda: settings

    status_response = client.get("/api/v1/auth/demo/status")
    assert status_response.status_code == 200
    assert status_response.json() == {"enabled": True, "environment": "test"}

    first_login = client.post("/api/v1/auth/demo")
    second_login = client.post("/api/v1/auth/demo")

    assert first_login.status_code == 200, first_login.text
    assert second_login.status_code == 200, second_login.text
    assert first_login.json()["user"]["email"] == "decisionmind-demo@example.test"
    assert first_login.json()["user"]["id"] == second_login.json()["user"]["id"]
    assert first_login.cookies.get("dm_refresh")
    assert first_login.cookies.get("dm_csrf")
    assert "dedicated-demo-password" not in first_login.text

    with factory() as session:
        demo_users = (
            session.query(User)
            .filter_by(normalized_email="decisionmind-demo@example.test")
            .all()
        )
        assert len(demo_users) == 1
        assert demo_users[0].full_name == "DecisionMind Demo"


def test_demo_login_is_unavailable_in_production(auth_client) -> None:
    client, factory, _ = auth_client
    settings = Settings(
        _env_file=None,
        environment="production",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
        demo_account_email="decisionmind-demo@example.test",
        demo_account_password="dedicated-demo-password-123",
    )
    app.dependency_overrides[get_app_settings] = lambda: settings

    assert client.get("/api/v1/auth/demo/status").json()["enabled"] is False
    response = client.post("/api/v1/auth/demo")

    assert response.status_code == 404
    with factory() as session:
        assert (
            session.query(User)
            .filter_by(normalized_email="decisionmind-demo@example.test")
            .count()
            == 0
        )


def test_demo_login_cannot_take_over_an_existing_account(auth_client) -> None:
    client, factory, _ = auth_client
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Regular User",
            "email": "decisionmind-demo@example.test",
            "password": "regular-user-password-123",
            "confirm_password": "regular-user-password-123",
        },
    )
    assert registered.status_code == 201

    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
        demo_login_enabled=True,
        demo_account_email="decisionmind-demo@example.test",
        demo_account_password="dedicated-demo-password-123",
    )
    app.dependency_overrides[get_app_settings] = lambda: settings
    response = client.post("/api/v1/auth/demo")

    assert response.status_code == 401
    with factory() as session:
        user = (
            session.query(User)
            .filter_by(normalized_email="decisionmind-demo@example.test")
            .one()
        )
        assert user.full_name == "Regular User"
