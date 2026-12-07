from app.core.exceptions import DecisionMindError


class AuthenticationError(DecisionMindError):
    code = "authentication_error"
    status_code = 401


class InvalidCredentialsError(AuthenticationError):
    code = "invalid_credentials"


class DuplicateEmailError(DecisionMindError):
    code = "email_already_registered"
    status_code = 409


class InactiveUserError(AuthenticationError):
    code = "inactive_user"
    status_code = 403


class InvalidRefreshTokenError(AuthenticationError):
    code = "invalid_refresh_token"


class InvalidResetTokenError(DecisionMindError):
    code = "invalid_or_expired_reset_token"
    status_code = 400


class InvalidCsrfTokenError(AuthenticationError):
    code = "invalid_csrf_token"
