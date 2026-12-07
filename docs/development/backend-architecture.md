# Backend Architecture

## Layers

- **API:** Versioned routers and route-specific request/response schemas.
- **Schemas:** Pydantic v2 request and response contracts.
- **Dependencies:** Reusable FastAPI dependency functions.
- **Middleware:** Request correlation and future cross-cutting request processing.
- **Core:** Settings, structured logging, request context, application exceptions, and shared application constants.
- **Database:** SQLAlchemy engine, session factory, declarative metadata, and migration environment.
- **Services:** Reusable integrations such as Qdrant connectivity, deterministic decision-understanding rules, the Agent Factory, capability execution boundaries, and LangGraph orchestration.
- **Storage:** Filesystem abstractions for original uploads and processed artifacts.
- **Tests:** Unit, filesystem, migration, infrastructure, and live integration tests.

The existing modules remain in place rather than being cosmetically moved. The application entry point owns startup, middleware registration, exception handlers, and router inclusion; route definitions remain outside startup.

## API conventions

The API is exposed under `/api/v1`. Existing health routes remain unchanged:

- `GET /api/v1/health`
- `GET /api/v1/health/infrastructure`

Successful health responses remain plain Pydantic-backed JSON objects. A generic envelope is not applied to every response.

Operational errors use this structure:

```json
{
  "error": {
    "code": "validation_error",
    "message": "The request contains invalid fields",
    "details": {},
    "request_id": "request-id"
  }
}
```

`details` is optional. Validation details contain field locations, messages, and Pydantic error types; submitted values are not included. Unexpected server errors return `internal_error` without exception text or internal paths. HTTP 404 and 405 responses use predictable generic messages.

## Exception handling

Raise `DecisionMindError` subclasses for intentional application failures. Set `code`, `status_code`, and provide a safe message. Request validation, FastAPI/Starlette HTTP exceptions, and unexpected exceptions have centralized handlers. Unexpected exceptions are logged internally and never serialized to API clients.

## Request IDs

The request-ID middleware accepts a 1–128 character ASCII ID containing letters, digits, `.`, `_`, or `-`. Invalid or missing IDs are replaced by a UUID. The selected ID is stored in async context, included in `X-Request-ID`, and included in operational error responses. Context is reset after each request so concurrent requests do not share an ID.

Request logs include timestamp, severity, logger name, message, and request ID. Request exceptions include server-side exception details and stack traces in logs, but only safe structured messages reach clients.

## Configuration

The single settings source is `app.core.config.Settings` backed by Pydantic Settings and the repository-root `.env`. Development permits database and Qdrant settings to be unavailable because health endpoints report them separately. Production rejects startup when PostgreSQL configuration is absent. Production configuration must use `POSTGRES_PASSWORD` or `POSTGRES_URL`.

New environment variables belong in `.env.example` only if runtime code genuinely uses them. Never log or return settings values containing credentials.

## Logging

Python standard logging writes a JSON line per record. It includes UTC timestamp, level, logger name, message, request ID, and any safe request metadata. Passwords, authorization headers, database URLs, file content, and submitted secret values are not logged intentionally.

## Adding a router

Create a module under `app/api/v1/routes/`, define an `APIRouter`, and include it in [backend/app/api/v1/router.py](../../backend/app/api/v1/router.py). Add Pydantic schemas under `app/schemas`, use dependencies for sessions/settings/request context, and add focused tests. Do not register placeholder future route groups.

Authentication, Decisions, problem understanding, the owner-scoped Knowledge Base, and workflow orchestration are implemented under `app/api/v1/routes/`. Document ownership is derived from the authenticated user. Uploaded bytes are streamed to the filesystem abstraction; bounded extraction and dataset summaries are persisted as processed artifacts, while PostgreSQL stores metadata and reusable decision associations. See [knowledge-base.md](knowledge-base.md) and [langgraph-orchestration.md](langgraph-orchestration.md).

Problem understanding is implemented as an authenticated nested decision router. It reads decision ownership from the server-side user dependency, persists revisioned context, and uses an expected-version field to reject stale writes. See [problem-understanding.md](problem-understanding.md).

## Agent Factory boundary

The authenticated Agent Factory validates structured, problem-specific agent and team definitions against a central in-memory capability registry. Factory configurations remain stateless. The separate workflow service persists run/task/event history and uses LangGraph for bounded dependency-aware dispatch; it invokes only server-side capability handlers that pass permission, contract, timeout, and size checks. Workflow creation persists the validated run and returns its pending snapshot while graph execution continues in a response background task. The production handler registry is currently empty, and configuration-only capabilities end with `NOT_CONFIGURED`. No user-supplied code, model, research tool, or unrestricted executor is loaded. See [agent-factory.md](agent-factory.md), [langgraph-orchestration.md](langgraph-orchestration.md), and [intelligence-workspace.md](intelligence-workspace.md).

## Workflow event subscriptions

The authenticated `/api/v1/workflows/runs/{run_id}/events/ws` WebSocket is owner-scoped and sends an initial snapshot of the current run and persisted workflow events. It accepts a short-lived access token only in the first JSON message, not in the URL or subprotocol, checks the browser `Origin` against configured CORS origins, and limits active subscriptions per backend process. After the snapshot, it polls persisted PostgreSQL events and sends only new event envelopes; reconnecting clients receive a fresh snapshot, so no in-memory queue is required for recovery. See [intelligence-workspace.md](intelligence-workspace.md) for the exact contract and frontend recovery behavior.
