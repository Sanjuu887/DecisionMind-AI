# Database Architecture

## PostgreSQL

PostgreSQL is the primary relational store. The backend connects through SQLAlchemy 2 using the synchronous `psycopg` driver. The database engine and session factory are lazily created and cached once per process; API code receives sessions from the `get_db_session` dependency, which closes each session at the end of its request. Connections use SQLAlchemy's pool pre-ping.

Connection settings are loaded by Pydantic Settings. `POSTGRES_URL`, when provided, takes precedence over the component settings; otherwise the backend builds a SQLAlchemy URL from `POSTGRES_DATABASE`, `POSTGRES_USERNAME`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`. Passwords are represented as `SecretStr` in settings and are not included in health responses.

The declarative `Base` exposes metadata for Alembic. Revision `0001_initial_schema` is a no-op baseline, followed by additive revisions for authentication, decisions, understanding, documents, workflows, results, and general-task conversations. Revision `0011_tavily_monthly_usage` adds the global monthly provider-credit counter. File bytes and processed artifacts remain in local persistent storage, not PostgreSQL. No embedding or vector records are defined.

Each decision has a UUID owner foreign key to `users`, title, problem statement, optional desired outcome and context, a JSON list of alternatives, status, and UTC creation/update/submission timestamps. An owner/status/update-time index supports the account-scoped history and dashboard queries. Decision requests never accept an owner ID; the authenticated user determines ownership.

`knowledge_documents` stores the owner, original display filename, generated internal storage key, file metadata and checksum, processing status, bounded processing summary, and retry count. `decision_documents` is a unique document/decision association with an owner foreign key; the API verifies both records belong to the authenticated user and only permits changes to draft decisions. Detailed processing and API behavior is documented in [docs/development/knowledge-base.md](../development/knowledge-base.md).

`research_usage_months` stores the application-wide Tavily credit reservation
count by provider and UTC calendar month. Atomic upserts enforce the configured
cap across concurrent requests. It contains no query text, API key, or user
content.

## Qdrant

Qdrant is the vector database service. The backend lazily creates and reuses a single `QdrantClient` from `QDRANT_URL`, or from `QDRANT_HOST` and `QDRANT_PORT`. The infrastructure health check calls Qdrant's collection-list endpoint to verify live connectivity. No collections are created in this phase.

The client is closed during FastAPI application shutdown. Connectivity exceptions are translated into a generic service-unavailable result; sensitive configuration and upstream exception details are not returned to callers.

## Local Compose services

`compose.yaml` pins PostgreSQL to `postgres:17.12-alpine3.24` and Qdrant to `qdrant/qdrant:v1.20.3`. PostgreSQL stores its data in `postgres_data`; Qdrant stores its data in `qdrant_data`. Both host ports are bound to loopback only. Containers communicate over the Compose network using service names.

The backend health endpoint `GET /api/v1/health/infrastructure` reports backend, PostgreSQL, and Qdrant separately. It returns HTTP 503 and marks the failed dependency `unavailable` if either service cannot be reached. The original `GET /api/v1/health` remains a backend-only liveness check.

## Migrations

Alembic reads metadata from `app.db.base.Base`. Run migrations from `backend/` with `uv run alembic upgrade head`. The initial baseline creates no application tables. The current head is `0011_tavily_monthly_usage`, which follows the general-task conversation revision and adds the monthly Tavily credit counter. Run `uv run alembic upgrade head` from `backend/` to apply all additive migrations; downgrade reverses these schema changes in revision order.
