import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings


def test_settings_build_postgres_url_without_exposing_password() -> None:
    settings = Settings(
        _env_file=None,
        postgres_url=None,
        postgres_host="localhost",
        postgres_password=SecretStr("local-test-password"),
    )

    url = settings.sqlalchemy_database_url

    assert url.drivername == "postgresql+psycopg"
    assert url.host == "localhost"
    assert url.password == "local-test-password"
    assert "local-test-password" not in repr(url)


def test_settings_reject_invalid_ports_and_postgres_url() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_port=70000)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_url=SecretStr("mysql://localhost/app"))


def test_production_requires_postgres_password_or_url() -> None:
    with pytest.raises(
        ValidationError,
        match="POSTGRES_PASSWORD or POSTGRES_URL in production",
    ):
        Settings(
            _env_file=None,
            environment="production",
            postgres_url=None,
            postgres_password=None,
        )


def test_wildcard_cors_is_rejected_with_credentials() -> None:
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            _env_file=None,
            cors_origins=["*"],
            cors_allow_credentials=True,
        )


def test_public_research_is_enabled_by_default() -> None:
    assert Settings(_env_file=None).research_enabled is True


def test_demo_login_cannot_be_enabled_in_production() -> None:
    with pytest.raises(ValidationError, match="Demo login cannot be enabled"):
        Settings(
            _env_file=None,
            environment="production",
            postgres_url="postgresql+psycopg://test:test@localhost/test",
            jwt_secret=SecretStr("test-secret-at-least-32-characters"),
            demo_login_enabled=True,
            demo_account_email="demo@example.test",
            demo_account_password=SecretStr("dedicated-demo-password-123"),
        )
