# Authentication Setup

## Required environment

Set these values in the local `.env` only:

```text
JWT_SECRET=<at least 32 random characters>
JWT_ALGORITHM=HS256
JWT_ISSUER=decisionmind-ai
JWT_AUDIENCE=decisionmind-ai-api
ACCESS_TOKEN_EXPIRY_MINUTES=15
REFRESH_TOKEN_EXPIRY_DAYS=30
REFRESH_COOKIE_NAME=dm_refresh
CSRF_COOKIE_NAME=dm_csrf
COOKIE_SECURE=false
COOKIE_SAMESITE=lax
```

Production requires a long random `JWT_SECRET`, PostgreSQL configuration, HTTPS, `COOKIE_SECURE=true`, and explicit `CORS_ORIGINS`. Do not use wildcard CORS when credentialed cookies are enabled.

Generate a development secret:

```powershell
[Convert]::ToBase64String([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
```

### Development demo sign-in

Demo sign-in is disabled by default. To enable it locally, set the following
values in the ignored `.env` file and recreate the backend container:

```text
DEMO_LOGIN_ENABLED=true
DEMO_ACCOUNT_EMAIL=decisionmind-demo@local.invalid
DEMO_ACCOUNT_PASSWORD=<a unique random password of at least 16 characters>
```

The backend provisions or authenticates this dedicated account through the
normal password-hashing and session-token services. Its records are isolated
from other accounts by the usual owner scoping. The frontend only displays
"Demo for Testing" in a Vite development build after the backend reports the
demo is enabled. The backend rejects enabling demo login in production and
returns no demo session there. Never copy demo credentials into source files,
`.env.example`, or production configuration.

## Migration

Apply migrations from the running backend:

```powershell
docker compose exec backend uv run alembic upgrade head
```

Revision `0002_auth_users_sessions` creates users, refresh sessions, and password-reset tokens. It is additive and does not replace the baseline migration.

## Development flow

1. Start Compose.
2. Apply migrations.
3. Open `http://localhost:5173/register`.
4. Register an account.
5. The backend sets the refresh and CSRF cookies and returns an access token in the JSON response.
6. The frontend keeps the access token in memory and uses the refresh cookie for session recovery.

The forgot-password page in development may display a reset token. Production does not return it; an email provider must deliver reset instructions.

## Tests

```powershell
Set-Location backend
uv run pytest
```

Frontend tests:

```powershell
Set-Location frontend
npm test
npm run build
```

## Adding a protected endpoint

Add the endpoint to an API v1 router and depend on `get_current_user`. The dependency rejects missing/expired tokens and inactive users. Authorization remains in the backend, not the frontend route guard.

## Adding a protected frontend page

Place the route below `ProtectedRoute` in `frontend/src/router.tsx`, use the workspace layout, and read the actual user from `useAuthStore`. Do not create placeholder counts or records.
