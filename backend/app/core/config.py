import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    service_name: str = "DecisionMind AI API"
    app_version: str = "0.1.0"
    app_description: str = "Evidence-grounded decision intelligence API foundation"
    api_prefix: str = "/api/v1"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    cors_allow_credentials: bool = True
    jwt_secret: SecretStr | None = None
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "decisionmind-ai"
    jwt_audience: str = "decisionmind-ai-api"
    access_token_expiry_minutes: Annotated[int, Field(gt=0, le=1440)] = 15
    refresh_token_expiry_days: Annotated[int, Field(gt=0, le=90)] = 30
    refresh_cookie_name: str = "dm_refresh"
    csrf_cookie_name: str = "dm_csrf"
    demo_login_enabled: bool = False
    demo_account_email: str | None = None
    demo_account_password: SecretStr | None = None
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    postgres_database: Annotated[str, Field(min_length=1)] = "decisionmind"
    postgres_username: Annotated[str, Field(min_length=1)] = "decisionmind"
    postgres_password: SecretStr | None = None
    postgres_host: Annotated[str, Field(min_length=1)] = "127.0.0.1"
    postgres_port: Annotated[int, Field(ge=1, le=65535)] = 5433
    postgres_url: SecretStr | None = None
    qdrant_host: Annotated[str, Field(min_length=1)] = "127.0.0.1"
    qdrant_port: Annotated[int, Field(ge=1, le=65535)] = 6333
    qdrant_url: AnyHttpUrl | None = None
    qdrant_timeout_seconds: Annotated[float, Field(gt=0)] = 3.0
    file_storage_root: Path = Path("data")
    max_upload_file_size_bytes: Annotated[int, Field(gt=0)] = 52_428_800
    ollama_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    ollama_model: str = "qwen3:4b"
    ollama_embedding_model: str = "bge-m3"
    ollama_temperature: Annotated[float, Field(ge=0, le=2)] = 0.2
    ollama_timeout_seconds: Annotated[float, Field(gt=0, le=900)] = 120
    ollama_max_tokens: Annotated[int, Field(gt=0, le=32768)] = 2048
    ollama_max_concurrency: Annotated[int, Field(ge=1, le=4)] = 1
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_enabled: bool = True
    reranker_top_k: Annotated[int, Field(ge=1, le=50)] = 20
    reranker_final_limit: Annotated[int, Field(ge=1, le=50)] = 8
    research_enabled: bool = True
    research_provider_url: AnyHttpUrl | None = None
    tavily_api_key: SecretStr | None = None
    tavily_monthly_credit_limit: Annotated[int, Field(ge=1, le=1000)] = 1000

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    @field_validator("demo_account_email")
    @classmethod
    def normalize_demo_account_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
            raise ValueError("DEMO_ACCOUNT_EMAIL must be a valid email address")
        return cleaned

    @field_validator("postgres_url")
    @classmethod
    def validate_postgres_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError, TypeError) as exc:
            raise ValueError(
                "POSTGRES_URL must be a valid PostgreSQL connection URL"
            ) from exc
        if url.drivername not in {"postgresql", "postgresql+psycopg"}:
            raise ValueError("POSTGRES_URL must use PostgreSQL with the psycopg driver")
        if not url.host or not url.database:
            raise ValueError("POSTGRES_URL must include a host and database")
        return value

    @model_validator(mode="after")
    def validate_environment_and_cors(self) -> "Settings":
        if "*" in self.cors_origins and self.cors_allow_credentials:
            raise ValueError("Wildcard CORS origins cannot be used with credentials")
        if self.demo_login_enabled:
            if self.environment == "production":
                raise ValueError("Demo login cannot be enabled in production")
            if self.demo_account_email is None or self.demo_account_password is None:
                raise ValueError(
                    "Set DEMO_ACCOUNT_EMAIL and DEMO_ACCOUNT_PASSWORD when enabling demo login"
                )
            if len(self.demo_account_password.get_secret_value()) < 16:
                raise ValueError("DEMO_ACCOUNT_PASSWORD must be at least 16 characters")
        if (
            self.environment == "production"
            and self.postgres_url is None
            and (
                self.postgres_password is None
                or not self.postgres_password.get_secret_value()
            )
        ):
            raise ValueError("Set POSTGRES_PASSWORD or POSTGRES_URL in production")
        if self.environment == "production" and (
            self.jwt_secret is None or len(self.jwt_secret.get_secret_value()) < 32
        ):
            raise ValueError("Set JWT_SECRET to at least 32 characters in production")
        return self

    @property
    def demo_login_available(self) -> bool:
        return (
            self.environment in {"development", "test"}
            and self.demo_login_enabled
            and self.demo_account_email is not None
            and self.demo_account_password is not None
        )

    @property
    def sqlalchemy_database_url(self) -> URL:
        if self.postgres_url is not None:
            return make_url(self.postgres_url.get_secret_value())
        if (
            self.postgres_password is None
            or not self.postgres_password.get_secret_value()
        ):
            raise ValueError("POSTGRES_PASSWORD is required to connect to PostgreSQL")
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_username,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_database,
        )

    @property
    def qdrant_connection_url(self) -> str:
        if self.qdrant_url is not None:
            return str(self.qdrant_url)
        return f"http://{self.qdrant_host}:{self.qdrant_port}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
