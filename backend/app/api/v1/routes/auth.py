from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_exceptions import DuplicateEmailError, InvalidCsrfTokenError
from app.core.config import Settings
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings, get_current_user
from app.models.auth import User
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    MessageResponse,
    RefreshResponse,
    RegisterRequest,
    ResetPasswordRequest,
    UpdateProfileRequest,
    UserResponse,
)
from app.services.auth import (
    authenticate_user,
    create_password_reset,
    create_refresh_session,
    register_user,
    reset_password,
    revoke_all_user_sessions,
    revoke_refresh_session,
    rotate_refresh_session,
)
from app.services.tokens import create_access_token

router = APIRouter(prefix="/auth", tags=["authentication"])


def to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


def set_auth_cookies(
    response: Response,
    refresh_token: str,
    csrf_token: str,
    settings: Settings,
) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expiry_days * 24 * 60 * 60,
        path="/api/v1/auth",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expiry_days * 24 * 60 * 60,
        path="/",
    )


def clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/api/v1/auth",
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


@router.post(
    "/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED
)
def register(
    request: RegisterRequest,
    response: Response,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    user = register_user(session, request.full_name, request.email, request.password)
    refresh_token, csrf_token = create_refresh_session(session, user, settings)
    access_token, expires_in = create_access_token(user.id, settings)
    set_auth_cookies(response, refresh_token, csrf_token, settings)
    return AuthResponse(
        access_token=access_token, expires_in=expires_in, user=to_user_response(user)
    )


@router.post("/login", response_model=AuthResponse)
def login(
    request: LoginRequest,
    response: Response,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    user = authenticate_user(session, request.email, request.password)
    refresh_token, csrf_token = create_refresh_session(session, user, settings)
    access_token, expires_in = create_access_token(user.id, settings)
    set_auth_cookies(response, refresh_token, csrf_token, settings)
    return AuthResponse(
        access_token=access_token, expires_in=expires_in, user=to_user_response(user)
    )


@router.get("/demo/status")
def demo_login_status(
    settings: Settings = Depends(get_app_settings),
) -> dict[str, object]:
    return {
        "enabled": settings.demo_login_available,
        "environment": settings.environment,
    }


@router.post("/demo", response_model=AuthResponse)
def demo_login(
    response: Response,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    if not settings.demo_login_available:
        raise HTTPException(status_code=404, detail="Demo login is unavailable.")

    demo_email = settings.demo_account_email
    demo_password = settings.demo_account_password
    if demo_email is None or demo_password is None:
        raise HTTPException(status_code=404, detail="Demo login is unavailable.")
    email = demo_email.strip().lower()
    password = demo_password.get_secret_value()
    user = session.scalar(select(User).where(User.normalized_email == email))
    if user is None:
        try:
            register_user(session, "DecisionMind Demo", email, password)
        except DuplicateEmailError:
            user = session.scalar(select(User).where(User.normalized_email == email))
            if user is None:
                raise

    user = authenticate_user(session, email, password)
    refresh_token, csrf_token = create_refresh_session(session, user, settings)
    access_token, expires_in = create_access_token(user.id, settings)
    set_auth_cookies(response, refresh_token, csrf_token, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=to_user_response(user),
    )


@router.get("/me", response_model=UserResponse)
def current_user(user: User = Depends(get_current_user)) -> UserResponse:
    return to_user_response(user)


@router.patch("/me", response_model=UserResponse)
def update_profile(
    request: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> UserResponse:
    user.full_name = request.full_name
    session.commit()
    session.refresh(user)
    return to_user_response(user)


@router.post("/refresh", response_model=RefreshResponse)
def refresh(
    request: Request,
    response: Response,
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> RefreshResponse:
    refresh_token = request.cookies.get(settings.refresh_cookie_name)
    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    if not refresh_token:
        raise InvalidCsrfTokenError("Authentication refresh session is missing")
    user, new_refresh, new_csrf, _ = rotate_refresh_session(
        session,
        refresh_token,
        x_csrf_token or "",
        csrf_cookie,
        settings,
    )
    access_token, expires_in = create_access_token(user.id, settings)
    set_auth_cookies(response, new_refresh, new_csrf, settings)
    return RefreshResponse(access_token=access_token, expires_in=expires_in)


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> MessageResponse:
    refresh_token = request.cookies.get(settings.refresh_cookie_name)
    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    if refresh_token:
        if not x_csrf_token or not csrf_cookie or x_csrf_token != csrf_cookie:
            raise InvalidCsrfTokenError("Invalid CSRF token")
        revoke_refresh_session(session, refresh_token)
    clear_auth_cookies(response, settings)
    return MessageResponse(message="Logged out")


@router.post("/logout-all", response_model=MessageResponse)
def logout_all(
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> MessageResponse:
    revoke_all_user_sessions(session, user.id)
    clear_auth_cookies(response, settings)
    return MessageResponse(message="All sessions logged out")


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(
    request: ForgotPasswordRequest,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> ForgotPasswordResponse:
    reset_token = create_password_reset(session, request.email, settings)
    return ForgotPasswordResponse(
        message="If the account exists, password reset instructions are available",
        reset_token=reset_token,
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password_endpoint(
    request: ResetPasswordRequest,
    session: Session = Depends(get_db_session),
) -> MessageResponse:
    reset_password(session, request.token, request.password)
    return MessageResponse(message="Password has been reset")
