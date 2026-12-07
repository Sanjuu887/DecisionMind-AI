# Database and Storage Setup

## Configuration

At the repository root, create `.env` from the example only when it does not already exist. Set a strong development-only PostgreSQL password in `.env` before starting services:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Never commit `.env` or use the sample password outside local development.

| Variable | Local default | Purpose |
| --- | --- | --- |
| `POSTGRES_DATABASE` | `decisionmind` | Database name |
| `POSTGRES_USERNAME` | `decisionmind` | Database user |
| `POSTGRES_PASSWORD` | Set in local `.env` | Required local database password |
| `POSTGRES_HOST` | `127.0.0.1` | PostgreSQL host for a locally run backend |
| `POSTGRES_PORT` | `5433` | Loopback host port published by Compose; use this port for a Windows-run backend |
| `POSTGRES_URL` | Empty | Optional full `postgresql[+psycopg]` connection URL; overrides component values |
| `QDRANT_HOST` | `127.0.0.1` | Qdrant host for a locally run backend |
| `QDRANT_PORT` | `6333` | Qdrant HTTP API port |
| `QDRANT_URL` | Empty | Optional Qdrant HTTP(S) URL; overrides component values |
| `FILE_STORAGE_ROOT` | `./data` | Local persistent file root |
| `MAX_UPLOAD_FILE_SIZE_BYTES` | `52428800` | Configured maximum file size (50 MiB) |
| `QDRANT_TIMEOUT_SECONDS` | `3` | Client request timeout |

Pydantic Settings validates port ranges, positive timeout/size values, and URL formats. It requires `POSTGRES_PASSWORD` or a complete `POSTGRES_URL` during configuration. Compose explicitly requires `POSTGRES_PASSWORD` for its PostgreSQL container.

## Start services

Check the Compose configuration, then start PostgreSQL and Qdrant:

```powershell
docker compose config --quiet
docker compose up -d postgres qdrant
docker compose ps
```

Wait for both health statuses to become `healthy`. PostgreSQL uses `pg_isready`; Qdrant's health check verifies its TCP listener and the backend health endpoint verifies API connectivity. Host ports are loopback-only, and service data is kept in the named `postgres_data` and `qdrant_data` volumes. Compose maps host port 5433 to PostgreSQL's container port 5432 to avoid common local PostgreSQL port conflicts.

Start the backend container after those services are healthy:

```powershell
docker compose up --build -d backend
```

To run the backend directly on Windows instead, use `POSTGRES_HOST=127.0.0.1`, `QDRANT_HOST=127.0.0.1`, and the host ports in `.env`:

```powershell
Set-Location backend
uv sync --python 3.12
uv run uvicorn app.main:app --reload
```

## Migrations

From `backend/`, apply the current migration:

```powershell
uv run alembic upgrade head
```

Inside the backend container, run:

```powershell
docker compose exec backend uv run alembic upgrade head
```

The additive migrations create the auth tables and the current `decisions` table. Revision `0003_decisions` stores user-owned drafts and submissions; it does not add later-phase workflow or AI entities. To inspect the current revision, run `uv run alembic current` from `backend/`.

## Connectivity and health

The backend-only endpoint remains available at `GET http://localhost:8000/api/v1/health`. Check infrastructure status at `GET http://localhost:8000/api/v1/health/infrastructure`:

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/health/infrastructure
```

The response contains statuses for `backend`, `postgres`, and `qdrant`. Any failed dependency changes overall status to `unhealthy` and returns HTTP 503; credentials and stack traces are not exposed.

## Tests

From `backend/`:

```powershell
uv sync --python 3.12
uv run pytest
```

The default test suite uses isolated SQLite files for SQLAlchemy and migrations, temporary filesystem roots for file-storage tests, and controlled client failures. PostgreSQL and Qdrant live checks can be run against the local Compose services using test-only variables:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://decisionmind:YOUR_LOCAL_PASSWORD@127.0.0.1:5433/decisionmind"
$env:TEST_QDRANT_URL = "http://127.0.0.1:6333"
uv run pytest -m integration
Remove-Item Env:TEST_DATABASE_URL, Env:TEST_QDRANT_URL
```

Use a disposable local test database for integration tests.

## Local file layout

Local backend runs persist files under `FILE_STORAGE_ROOT` (default `backend/data/` when launched from the backend directory):

```text
data/
├── original_uploads/
└── processed_artifacts/
```

Compose mounts the named `backend_storage` volume at `/app/storage`, with the same two subdirectories. These files are separate from PostgreSQL and Qdrant data. `.gitignore` excludes generated data directories.

## Stop services and preserve data

```powershell
docker compose down
```

This removes containers and networks but preserves named volumes. `docker compose down -v` deletes the persistent database, Qdrant, and file-storage data; use it only when intentionally resetting all local data.

## Troubleshooting

- **Compose rejects missing password:** Set `POSTGRES_PASSWORD` in local `.env`; do not commit it.
- **PostgreSQL does not become healthy:** Run `docker compose logs postgres`, check `POSTGRES_*` values, and make sure host port 5433 is free.
- **Qdrant does not become healthy:** Run `docker compose logs qdrant` and check that the container's TCP listener on port 6333 has started.
- **Infrastructure health is HTTP 503:** Check `docker compose ps` and service logs. The endpoint reports only service status, not credentials or exception details.
- **Connection refused from a Windows-run backend:** Use `127.0.0.1` as the host and verify Compose published the ports to loopback.
- **Migration URL/configuration errors:** Run Alembic from `backend/`, ensure `.env` exists at the repository root, and check its database settings. A custom `POSTGRES_URL` must be a PostgreSQL URL accepted by psycopg.
- **Storage rejects a path:** Storage accepts relative POSIX keys only, and blocks traversal, absolute paths, and symlinks that escape the storage area.
