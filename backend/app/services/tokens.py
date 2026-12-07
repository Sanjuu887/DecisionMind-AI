import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from jwt import InvalidTokenError

from app.core.config import Settings


class InvalidAccessTokenError(ValueError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(user_id: UUID, settings: Settings) -> tuple[str, int]:
    expires_seconds = settings.access_token_expiry_minutes * 60
    now = utc_now()
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "exp": now + timedelta(seconds=expires_seconds),
    }
    secret = settings.jwt_secret.get_secret_value() if settings.jwt_secret else "development-only-secret-change-me"
    token = jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)
    return token, expires_seconds


def decode_access_token(token: str, settings: Settings) -> UUID:
    secret = settings.jwt_secret.get_secret_value() if settings.jwt_secret else "development-only-secret-change-me"
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
        )
        if payload.get("type") != "access":
            raise InvalidAccessTokenError("Invalid token type")
        return UUID(str(payload["sub"]))
    except (InvalidTokenError, KeyError, TypeError, ValueError) as exc:
        raise InvalidAccessTokenError("Invalid or expired access token") from exc


def create_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_opaque_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_csrf_token() -> str:
    return secrets.token_urlsafe(32)
