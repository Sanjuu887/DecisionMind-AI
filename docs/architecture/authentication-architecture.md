# Authentication Architecture

## Session model

DecisionMind AI uses short-lived JWT access tokens plus server-side refresh sessions.

- Access tokens contain the user UUID, access-token type, issuer, audience, issued-at, and expiry.
- Access tokens are returned to the browser and held in memory only.
- Refresh tokens are opaque cryptographically random values stored in the database only as SHA-256 hashes.
- Refresh tokens are sent in the HttpOnly `dm_refresh` cookie.
- A readable `dm_csrf` cookie is matched with `X-CSRF-Token` on refresh and logout.
- Refresh rotation revokes the old session and creates a replacement session.

## Password security

Passwords use Argon2id through `argon2-cffi`, with configured memory/time/parallelism values. Plain-text passwords are never persisted or logged. Password length is restricted to 12–128 characters for registration/reset.

## Endpoints

- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `GET /api/v1/auth/me`
- `PATCH /api/v1/auth/me`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `POST /api/v1/auth/logout-all`
- `POST /api/v1/auth/forgot-password`
- `POST /api/v1/auth/reset-password`

Registration and login return safe user profiles and an access token. Refresh responses return a new access token. Password hashes and refresh/reset token hashes are not exposed.

## Refresh and logout

A refresh request requires a valid refresh cookie and matching CSRF header/cookie. A valid old refresh token is revoked and replaced atomically. Reuse of a revoked refresh token is rejected. Logout revokes the current refresh session and clears both cookies.

## Password reset

Reset tokens are cryptographically random, stored only as SHA-256 hashes, expire after 30 minutes, and become unusable after use. Forgot-password responses are intentionally indistinguishable between known and unknown emails. In development, `reset_token` may be returned only to support local testing. It must not be returned in production.

## Cookie settings

Development uses HTTP-compatible `Secure=false` and `SameSite=lax`. Production requires HTTPS, `COOKIE_SECURE=true`, and an appropriate `SameSite` setting. When cross-site cookies are required, set `COOKIE_SAMESITE=none` and `COOKIE_SECURE=true`; explicit CORS origins remain required.

No JWT signing secret or database credential belongs in source control or `.env.example` as a real value.
