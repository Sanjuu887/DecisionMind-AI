# LangGraph Orchestration

## Scope and current capability status

Sub-phase 1.10 adds a durable workflow foundation around the Agent Factory. User-defined professional roles remain arbitrary; team members are validated by the existing factory rather than selected from a role catalogue. LangGraph dispatches only validated agent tasks and does not plan teams.

The current production registry contains `structured_output_contract`, which is `configuration_only`. There are no production capability handlers. Requests may be validated and persisted, but the corresponding task ends as `NOT_CONFIGURED`; it does not return fabricated analysis. This phase adds no LLM, Meta-Agent, web research, RAG, external execution, or final synthesis. The Decision Workspace and persisted-event WebSocket are documented in [intelligence-workspace.md](intelligence-workspace.md).

## Workflow lifecycle

1. The authenticated user submits a dynamic team specification and idempotency key for an owned draft decision.
2. The service requires a confirmed understanding that is still current. A decision edit after confirmation invalidates eligibility until understanding is confirmed again.
3. The Agent Factory checks team size, unique IDs, dependency graph, capability availability, and permission grants. Client-supplied permission boundaries never expand the server grants.
4. The service stores a bounded snapshot of decision fields, confirmed structured understanding, and attached document IDs. It does not copy original document contents or credentials.
5. LangGraph's `Send` fans out dependency-ready tasks in waves, with `max_concurrency` bounded to 1–4. A dependent task runs only after every declared prerequisite completed successfully.
6. Server-registered async capability handlers receive the validated contract payload. Input/output schemas, execution status, permissions, execution timeout, output size, and evidence references are checked. Retry is limited to transient handler errors and the caller's `max_retries` (0–2).
7. Run, task, and event rows in PostgreSQL are the durable history. Reading a run after an API restart returns the persisted state. Capability calls refresh the execution lease; a stale `PENDING`/`RUNNING` run can be explicitly resumed after 16 minutes without a heartbeat. Interrupted tasks are retried only when their retry allowance permits.

Capability handlers that may produce side effects must honor the stable per-task/per-capability idempotency key in `CapabilityExecutionContext`. Handlers are server code registered by the application; agent definitions contain data only and are never imported or executed.

## Persistence

Migration `0006_langgraph_workflows` adds:

- `workflow_runs`: owner and decision references, request idempotency, status, bounded decision/team snapshots, and execution metadata.
- `workflow_tasks`: one row per validated agent, dependency IDs, attempt counters, validated agent configuration, output, evidence references, and safe error status.
- `workflow_events`: timestamped run/task transition records with bounded JSON payloads.

There is a unique owner/idempotency constraint and a partial unique index preventing concurrent active runs for the same decision. Deleting the owner or decision cascades through workflow history. There is no second copy of LangGraph state or third-party checkpointer table.

## API

All endpoints are authenticated and owner-scoped under `/api/v1/workflows`:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/decisions/{decision_id}/runs` | Validate and persist a workflow, then schedule graph execution in a response background task |
| `GET` | `/runs?decision_id={id}&limit=50` | List the caller's runs |
| `GET` | `/runs/{run_id}` | Retrieve a run and its tasks |
| `GET` | `/runs/{run_id}/tasks` | Retrieve task state |
| `GET` | `/runs/{run_id}/events?limit=100` | Retrieve persisted events (maximum 500) |
| `POST` | `/runs/{run_id}/resume` | Resume a stale/incomplete run owned by the caller |
| `WS` | `/runs/{run_id}/events/ws` | Authenticate and receive an initial snapshot plus persisted event updates |

The start body contains `idempotency_key`, `team`, `max_retries` (default 1; range 0–2), and `max_concurrency` (default 2; range 1–4). The POST response contains the persisted run as `PENDING`; clients should subscribe to events and refresh the run to observe later status. Reusing an idempotency key with the same request returns the existing run; using it for a different request returns a conflict. Only one active workflow may exist per decision.

The Agent Factory caps a team at 20 agents and each agent at 8 requested capabilities. Persisted decision snapshots are limited to 256 KiB, serialized team configuration to 1 MiB, and event payloads to 16 KiB. Per-agent resource constraints and the validated workflow concurrency/retry limits apply during execution.

Run statuses are `PENDING`, `RUNNING`, `COMPLETED`, `PARTIAL`, `FAILED`, `NOT_CONFIGURED`, and `INTERRUPTED`. Task statuses include `PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `NOT_CONFIGURED`, `BLOCKED`, and `INTERRUPTED`. Task responses include attempt/retry counts and whether an interrupted operation still has retry allowance. Task errors returned to clients use safe summaries and do not expose handler exception text.

## Agent and capability contracts

The workflow supplies two top-level string fields to each agent and its capabilities:

- `decision_context`: JSON-serialized bounded snapshot of the confirmed decision and attached document IDs.
- `dependency_results`: JSON-serialized list of prerequisite agent IDs and their validated output objects.

Agent input contracts and each capability's input contract must declare the fields the handler consumes. Capability and agent output objects are checked against their declared `DataContract`; undeclared fields and invalid types fail the task. JSON payload sizes are bounded using the agent's input/output token limits. The only approved evidence references currently are `document:{uuid}` values present in the decision snapshot.

The registry defines capability metadata separately from execution. The runtime verifies each requested capability is still available, marked `implemented`, has an unchanged contract/version snapshot, has a registered server handler, and is authorized by both the agent boundary and server permission grants. Authenticated workflows currently receive only the server-defined `agent.configuration.validate` and owner-scoped `decision.context.read` permissions. Missing handlers, configuration-only capabilities, and unavailable implementations do not execute.

## Example role specifications

The following are illustrative, valid role definitions, not a predefined team catalogue. Each example uses the only currently available configuration capability; it can be validated, but its workflow task will report `NOT_CONFIGURED` until a corresponding executable server handler exists.

### Startup strategy

```json
{
  "agent_id": "startup-finance-review",
  "display_name": "Startup finance review",
  "professional_role": "Early-Stage CFO",
  "description": "Assesses runway and the affordability of the proposed launch.",
  "responsibility": "Review supplied budget and cash-flow assumptions.",
  "objective": "Identify financial considerations for the decision.",
  "task_scope": ["Review only the supplied financial context."],
  "required_capabilities": ["structured_output_contract"],
  "input_contract": {
    "fields": [
      {"name": "decision_context", "type": "string", "description": "Decision snapshot."},
      {"name": "dependency_results", "type": "string", "description": "Prerequisite results."}
    ]
  },
  "output_contract": {
    "fields": [
      {"name": "financial_findings", "type": "string", "description": "Bounded financial findings."}
    ]
  },
  "dependencies": [],
  "execution_priority": 40,
  "permission_boundaries": {"allowed_permissions": ["agent.configuration.validate"]}
}
```

### College infrastructure

```json
{
  "agent_id": "campus-facilities-review",
  "display_name": "Campus facilities review",
  "professional_role": "Campus Infrastructure Planner",
  "description": "Assesses capacity and operational constraints for proposed facilities.",
  "responsibility": "Review the supplied infrastructure context.",
  "objective": "Identify infrastructure considerations.",
  "task_scope": ["Review the decision context and no external sources."],
  "required_capabilities": ["structured_output_contract"],
  "input_contract": {
    "fields": [
      {"name": "decision_context", "type": "string", "description": "Decision snapshot."},
      {"name": "dependency_results", "type": "string", "description": "Prerequisite results."}
    ]
  },
  "output_contract": {
    "fields": [
      {"name": "infrastructure_findings", "type": "string", "description": "Bounded findings."}
    ]
  },
  "dependencies": [],
  "execution_priority": 50,
  "permission_boundaries": {"allowed_permissions": ["agent.configuration.validate"]}
}
```

### Technology architecture

```json
{
  "agent_id": "architecture-security-review",
  "display_name": "Architecture security review",
  "professional_role": "Application Security Architect",
  "description": "Reviews security constraints in the proposed technology architecture.",
  "responsibility": "Assess only the supplied decision context.",
  "objective": "Return bounded security considerations.",
  "task_scope": ["Review the supplied architecture options and constraints."],
  "required_capabilities": ["structured_output_contract"],
  "input_contract": {
    "fields": [
      {"name": "decision_context", "type": "string", "description": "Decision snapshot."},
      {"name": "dependency_results", "type": "string", "description": "Prerequisite results."}
    ]
  },
  "output_contract": {
    "fields": [
      {"name": "security_findings", "type": "string", "description": "Bounded findings."}
    ]
  },
  "dependencies": [],
  "execution_priority": 30,
  "permission_boundaries": {"allowed_permissions": ["agent.configuration.validate"]}
}
```

## Testing and operations

From `backend/`:

```powershell
uv run pytest -q tests/test_workflow_orchestration.py tests/test_workflow_api.py tests/test_migrations.py
uv run pytest -q
uv run alembic upgrade head
uv run alembic check
```

The integration test fixture uses `TEST_DATABASE_URL` when supplied. Apply the additive migration before exercising the API against a live PostgreSQL service. The workflow tests cover dynamic roles, contract enforcement, server capability boundaries, dependency ordering, bounded `Send` fan-out, retry behavior, stale-run recovery, idempotency, and owner isolation. No Qdrant interaction is needed by orchestration in this phase.

The workflow API tests also cover the authenticated WebSocket snapshot, persisted event updates, invalid-token rejection, and owner isolation. The API test client waits for response background tasks to finish, but the POST response body intentionally represents the state captured before background execution.

### Verification record

The final backend run against the existing local PostgreSQL and Qdrant services completed with **93 passed, 0 skipped**. This includes the PostgreSQL workflow persistence/reload/cleanup integration test. The process-only test URLs were set for the test command; `.env` was not changed or printed. PostgreSQL is at Alembic revision `0006_langgraph_workflows`, and `alembic check` reported no schema drift. `uv run python -m compileall -q app migrations tests`, `uv lock --check`, and `docker compose config --quiet` passed. The API and infrastructure health endpoints reported backend, PostgreSQL, and Qdrant healthy. Ruff is not configured in the backend project and is not included in its dependency groups; frontend tests/build were not run because no frontend files changed.

