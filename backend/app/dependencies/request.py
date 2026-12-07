from fastapi import Request

from app.core.config import Settings, get_settings
from app.core.auth_exceptions import AuthenticationError, InactiveUserError
from app.core.request_context import get_request_id
from app.db.session import get_db_session
from app.models.auth import User
from app.services.tokens import InvalidAccessTokenError, decode_access_token
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session


def get_request_context(request: Request) -> dict[str, str | None]:
    return {
        "request_id": get_request_id() or request.headers.get("X-Request-ID"),
        "method": request.method,
        "path": request.url.path,
    }


def get_app_settings() -> Settings:
    return get_settings()


bearer_auth = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_auth),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Authentication is required")
    try:
        user_id = decode_access_token(credentials.credentials, settings)
    except InvalidAccessTokenError as exc:
        raise AuthenticationError("Invalid or expired access token") from exc
    user = session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise AuthenticationError("Authentication is required")
    if not user.is_active:
        raise InactiveUserError("This account is inactive")
    return user
