# Development Environment Setup

This guide covers the supported local development setup for DecisionMind AI on Windows 11, including the PostgreSQL and Qdrant services.

## Required software

| Tool | Required version |
| --- | --- |
| Windows | Windows 11 |
| Visual Studio Code | Current stable |
| Git | Current stable |
| Node.js | 24 LTS (includes npm) |
| Python | 3.12 (managed by uv) |
| uv | Current stable |
| Docker Desktop | Current stable, using the WSL2 backend |

Backend runtime dependencies are exact-pinned in `backend/pyproject.toml` and `backend/uv.lock`. Current pins include FastAPI 0.165.0, Pydantic Settings 2.16.3, SQLAlchemy 2.1.9, Alembic 1.20.1, psycopg 3.3.9, qdrant-client 1.20.0, python-multipart 0.0.20, python-docx 1.2.0, PyMuPDF 1.26.7, and openpyxl 3.1.5.

Install the prerequisites using your organization's approved methods. For systems using Windows Package Manager, the following package IDs can be used:

```powershell
winget install --exact --id OpenJS.NodeJS.LTS
winget install --exact --id Python.Python.3.12
winget install --exact --id astral-sh.uv
winget install --exact --id Git.Git
winget install --exact --id Microsoft.VisualStudioCode
winget install --exact --id Docker.DockerDesktop
```

Confirm versions in a new PowerShell window:

```powershell
node --version
npm --version
py -3.12 --version
uv --version
git --version
docker --version
docker compose version
```

## Environment setup

Open the existing repository in VS Code. Do not create another project directory. From the repository root, create `.env` only if it does not exist:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Replace `POSTGRES_PASSWORD` in `.env` with a strong local development password. `.env` is ignored by Git; do not put real credentials in source files or `.env.example`.

Demo sign-in is off by default. To enable it only for local testing, set
`DEMO_LOGIN_ENABLED=true`, a dedicated `DEMO_ACCOUNT_EMAIL`, and a unique
random `DEMO_ACCOUNT_PASSWORD` (at least 16 characters) in `.env`, then
recreate the backend container. This creates a separate owner-scoped demo
account; production settings reject demo login. See
[authentication-setup.md](authentication-setup.md) for details.

Backend foundation variables also include `CORS_ALLOW_CREDENTIALS`, `LOG_LEVEL`, and `APP_VERSION`. Keep `LOG_LEVEL` at `INFO` for normal local use; allowed values are `DEBUG`, `INFO`, `WARNING`, `ERROR`, and `CRITICAL`. CORS credentials require explicit origins rather than `*`.

Public research is enabled by default with free OpenAlex scholarly search. With
no search key configured, general research also uses OpenAlex abstracts. To
enable broader web search, optionally set `TAVILY_API_KEY` in the local `.env`;
Tavily Basic Search uses one credit per request (at most three results), and
the application enforces a shared monthly budget capped at 1,000 credits.
`TAVILY_MONTHLY_CREDIT_LIMIT` can lower that cap, but not raise it. Set
`RESEARCH_ENABLED=false` to disable external research. An optional
`RESEARCH_PROVIDER_URL` overrides Tavily for general searches. See
[rag-and-research.md](rag-and-research.md) for provider behavior and usage
accounting. Up to 500 characters of the task prompt may be sent as a search
query. Do not include sensitive personal information in prompts that may use
public research. Attached files and Knowledge Base contents are not sent to
public search providers.

### PostgreSQL and Qdrant

Docker Compose starts pinned PostgreSQL and Qdrant images, checks their health, and stores their data in named volumes:

```powershell
docker compose config --quiet
docker compose up -d postgres qdrant
docker compose ps
```

The database and Qdrant API ports are mapped to `127.0.0.1` for local-only access. The backend container uses the internal Compose service names. Avoid bind-mounting database data directories.

The backend's file store uses the persistent named `backend_storage` volume in Compose. `MAX_UPLOAD_FILE_SIZE_BYTES` defaults to 52,428,800 bytes (50 MiB). The Knowledge Base supports PDF/DOCX/TXT/MD documents and CSV/XLSX datasets; processing limits and supported behavior are described in [knowledge-base.md](knowledge-base.md).

### Frontend

```powershell
Set-Location frontend
npm ci
npm run dev
```

Visit <http://localhost:5173>. The app uses React Router, TanStack Query, Zustand, Motion, Tailwind CSS, and shadcn/ui-compatible configuration.

Build and type-check the frontend:

```powershell
npm run build
```

### Backend

For local development, open a second terminal and run:

```powershell
Set-Location backend
uv sync --python 3.12
uv run uvicorn app.main:app --reload
```

The API runs at <http://localhost:8000>. `uv sync` creates a Python 3.12 virtual environment and installs the exact versions recorded in `uv.lock`. Start PostgreSQL and Qdrant with Compose first.

### Health endpoint and tests

With the backend running, use another PowerShell window:

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/health
```

Expected response:

```json
{
  "status": "healthy",
  "service": "DecisionMind AI API"
}
```

Run the backend tests from `backend/`:

```powershell
uv run pytest
```

Run Alembic migrations from `backend/`:

```powershell
uv run alembic upgrade head
```

To run the application and all infrastructure in containers, from the repository root:

```powershell
docker compose up --build -d
docker compose ps
```

Stop containers without deleting persistent data:

```powershell
docker compose down
```

The frontend is served on port 5173 and the API on port 8000. The backend container's `FILE_STORAGE_ROOT` is backed by the named `backend_storage` volume.

### Integration tests

The normal backend suite runs without external services and includes SQLite-backed migration/session checks, storage filesystem tests, and client failure handling. To run optional live service checks, start PostgreSQL and Qdrant, then from `backend/` set test-only connection variables and run pytest:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://decisionmind:YOUR_LOCAL_PASSWORD@127.0.0.1:5432/decisionmind"
$env:TEST_QDRANT_URL = "http://127.0.0.1:6333"
uv run pytest -m integration
Remove-Item Env:TEST_DATABASE_URL, Env:TEST_QDRANT_URL
```

Use only a disposable local test database for integration testing.

## Common setup problems

- **A required runtime is not found:** Open a new terminal after installing it and confirm the executable is on `PATH`. Use `py -0p` to list installed Python runtimes.
- **The wrong Node or Python version is active:** Select Node.js 24 in the terminal and run backend setup with `uv sync --python 3.12`.
- **Port 5173 or 8000 is already occupied:** Stop the other local service using the port before starting this project. The Vite server intentionally fails rather than silently selecting a different port.
- **Frontend dependency or lockfile errors:** Run `npm ci` from `frontend/` and avoid editing `package-lock.json` by hand.
- **Backend dependency errors:** Run `uv sync --python 3.12` from `backend/`; check that `uv.lock` is present.
- **Docker commands fail:** Ensure Docker Desktop is installed, running, and configured for WSL2, then verify both `docker --version` and `docker compose version`.
- **Compose says the database password is missing:** Set a non-empty `POSTGRES_PASSWORD` in the local `.env`; do not store the real value in `.env.example`.
- **PostgreSQL health remains unhealthy:** Check `docker compose logs postgres`, verify the configured password/database, and ensure the loopback port is not already occupied.
- **Qdrant health remains unhealthy:** Check `docker compose logs qdrant` and confirm port 6333 is available. Compose checks Qdrant's TCP listener, and the backend infrastructure health check verifies the Qdrant API.
- **Infrastructure endpoint returns HTTP 503:** Check `docker compose ps` and `docker compose logs postgres qdrant backend`; credentials and stack traces are not returned by the health endpoint.
- **Migration connection fails:** Ensure PostgreSQL is healthy, check `POSTGRES_*` / `POSTGRES_URL`, and run Alembic from `backend/` with the project environment active.
- **The API rejects the frontend origin:** Local Compose configuration allows
  `http://localhost` and `http://127.0.0.1` on ports 5173 and 5174. If you change
  the frontend origin, add that exact origin to `CORS_ORIGINS` in your local
  `.env` and recreate the backend container.

## Reference material

The supplied source documents are kept in `docs/reference/`. They are preserved as-is, including the flowchart's original filename.
