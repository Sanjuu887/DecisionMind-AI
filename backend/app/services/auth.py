from datetime import timedelta
from secrets import token_urlsafe

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth_exceptions import (
    DuplicateEmailError,
    InactiveUserError,
    InvalidCredentialsError,
    InvalidCsrfTokenError,
    InvalidRefreshTokenError,
    InvalidResetTokenError,
)
from app.core.config import Settings
from app.models.auth import PasswordResetToken, RefreshSession, User
from app.services.passwords import hash_password, verify_password
from app.services.tokens import create_refresh_token, hash_opaque_token, utc_now


def register_user(session: Session, full_name: str, email: str, password: str) -> User:
    normalized_email = email.strip().lower()
    user = User(
        full_name=full_name,
        email=normalized_email,
        normalized_email=normalized_email,
        hashed_password=hash_password(password),
        is_active=True,
        is_verified=False,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateEmailError("An account with this email already exists") from exc
    session.refresh(user)
    return user


def authenticate_user(session: Session, email: str, password: str) -> User:
    normalized_email = email.strip().lower()
    user = session.scalar(select(User).where(User.normalized_email == normalized_email))
    if user is None or not verify_password(user.hashed_password, password):
        raise InvalidCredentialsError("Email or password is invalid")
    if not user.is_active:
        raise InactiveUserError("This account is inactive")
    user.last_login_at = utc_now()
    session.commit()
    session.refresh(user)
    return user


def create_refresh_session(session: Session, user: User, settings: Settings) -> tuple[str, str]:
    refresh_token = create_refresh_token()
    csrf_token = token_urlsafe(32)
    refresh_hash = hash_opaque_token(refresh_token)
    refresh_session = RefreshSession(
        user_id=user.id,
        token_hash=refresh_hash,
        expires_at=utc_now() + timedelta(days=settings.refresh_token_expiry_days),
    )
    session.add(refresh_session)
    session.commit()
    return refresh_token, csrf_token


def rotate_refresh_session(
    session: Session,
    refresh_token: str,
    csrf_token: str,
    csrf_cookie: str | None,
    settings: Settings,
) -> tuple[User, str, str, str]:
    if not csrf_cookie or csrf_token != csrf_cookie:
        raise InvalidCsrfTokenError("Invalid CSRF token")
    refresh_hash = hash_opaque_token(refresh_token)
    refresh_session = session.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == refresh_hash)
    )
    now = utc_now()
    if (
        refresh_session is None
        or refresh_session.revoked_at is not None
        or refresh_session.expires_at <= now
    ):
        raise InvalidRefreshTokenError("Invalid or expired refresh token")
    user = session.scalar(select(User).where(User.id == refresh_session.user_id))
    if user is None or not user.is_active:
        raise InvalidRefreshTokenError("Refresh session is not valid")

    refresh_session.revoked_at = now
    new_refresh_token = create_refresh_token()
    new_csrf_token = token_urlsafe(32)
    new_hash = hash_opaque_token(new_refresh_token)
    refresh_session.replaced_by_hash = new_hash
    new_session = RefreshSession(
        user_id=user.id,
        token_hash=new_hash,
        expires_at=now + timedelta(days=settings.refresh_token_expiry_days),
    )
    session.add(new_session)
    session.commit()
    return user, new_refresh_token, new_csrf_token, refresh_hash


def revoke_refresh_session(session: Session, refresh_token: str) -> None:
    refresh_hash = hash_opaque_token(refresh_token)
    refresh_session = session.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == refresh_hash)
    )
    if refresh_session is not None and refresh_session.revoked_at is None:
        refresh_session.revoked_at = utc_now()
        session.commit()


def revoke_all_user_sessions(session: Session, user_id) -> None:
    now = utc_now()
    session.execute(
        update(RefreshSession)
        .where(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.commit()


def create_password_reset(session: Session, email: str, settings: Settings) -> str | None:
    normalized_email = email.strip().lower()
    user = session.scalar(select(User).where(User.normalized_email == normalized_email))
    if user is None:
        return None
    reset_token = token_urlsafe(48)
    reset = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_opaque_token(reset_token),
        expires_at=utc_now() + timedelta(minutes=30),
    )
    session.add(reset)
    session.commit()
    return reset_token if settings.environment != "production" else None


def reset_password(session: Session, token: str, password: str) -> None:
    token_hash = hash_opaque_token(token)
    reset = session.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    )
    now = utc_now()
    if reset is None or reset.used_at is not None or reset.expires_at <= now:
        raise InvalidResetTokenError("Reset token is invalid or expired")
    user = session.scalar(select(User).where(User.id == reset.user_id))
    if user is None:
        raise InvalidResetTokenError("Reset token is invalid or expired")
    reset.used_at = now
    user.hashed_password = hash_password(password)
    session.execute(
        update(RefreshSession)
        .where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.commit()
