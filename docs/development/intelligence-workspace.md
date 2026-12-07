# Decision Intelligence Workspace

## Scope and workspace structure

The authenticated workspace is available at `/decisions/{decision_id}/workspace/{section}`. The sidebar entry `/decisions/workspace` lists the caller's decisions. Workspace navigation contains Overview, Workflow, Agents, Evidence, Analysis, Alternatives, Decision, and Action Plan. Decision fields, workflow state/events, retrieval, deterministic dataset analysis, versioned synthesis and editable actions are loaded from authenticated owner-scoped APIs. Technical workflow details and manual JSON team configuration are available under an advanced disclosure; the default workflow action is natural-language-driven automatic planning and execution.

Normal users see one animated processing symbol, simple status messages, and the saved result. Agent cards, capability names, dependency graphs, raw output, and execution events are available only in the optional developer details disclosure. The default action asks the local Meta-Agent to plan a specialist team, validates the result with the Agent Factory, and starts the workflow. The planner uses only server-registered, enabled capabilities with implemented handlers; it cannot grant permissions. If Ollama is unavailable, planning returns a clear `503 meta_agent_unavailable` error and does not substitute a preset team.

Risk specialists are ordered after analysis specialists so they can inspect
their persisted findings. Independent verifiers run after the other planned
specialists, including risk review. The planner still derives roles from each
task and does not substitute a fixed agent roster.

## Data sources and workflow creation

The page reads the authenticated decision, current understanding, workflow list, workflow details, and persisted event history through the existing API client:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/decisions/{decision_id}` | Decision header and overview |
| `GET` | `/api/v1/decisions/{decision_id}/understanding` | Verify explicit, current confirmation |
| `GET` | `/api/v1/workflows/runs?decision_id={id}&limit=20` | Select a persisted run |
| `GET` | `/api/v1/workflows/runs/{run_id}` | Run status and safe agent-task details |
| `GET` | `/api/v1/workflows/runs/{run_id}/events?limit=500` | Rehydrate the persisted timeline |
| `POST` | `/api/v1/intelligence/decisions/{decision_id}/plan` | Create and validate an owner-scoped team plan |
| `POST` | `/api/v1/agent-factory/validate` | Validate a team specification |
| `POST` | `/api/v1/workflows/decisions/{decision_id}/runs` | Persist and enqueue a validated workflow |
| `WS` | `/api/v1/workflows/runs/{run_id}/events/ws` | Initial state synchronization and incremental persisted events |

The plan endpoint accepts an optional `requested_capabilities` list as a preference, not as an authorization grant. If omitted, the server supplies the planner with the currently enabled and implemented capability IDs from its registry. Unknown, disabled, configuration-only, or unimplemented capabilities are rejected. The generated team is validated against server permission grants and the capability registry before it is returned. The start control is enabled only for a draft whose explicit confirmation is newer than the decision's last update. The backend enforces this eligibility independently. Workflow creation returns a persisted `PENDING` response; graph execution continues in a response background task.

The developer view can inspect the safe agent fields returned by the API:
`display_name`, `professional_role`, `description`, `responsibility`,
`objective`, `task_scope`, and `required_capabilities`, together with persisted
status and event history. User content is rendered as text; structured output
is shown as escaped JSON text, never interpreted as HTML.

## WebSocket authentication and event contract

Connect to:

```text
ws(s)://<api-host>/api/v1/workflows/runs/{run_id}/events/ws
```

No access token is placed in a URL, query string, or subprotocol. After opening, the browser sends its in-memory access token in the first JSON frame:

```json
{"type":"authenticate","access_token":"<short-lived access token>"}
```

The backend validates the strict first-frame schema and JWT, verifies that the account is active and owns the run, and checks browser `Origin` against configured CORS origins. A missing, invalid, or expired token is closed with `4401`; a missing or non-owned run is closed with `4404`. Authentication must complete within five seconds. The API process caps active workflow WebSockets at 100; user and run ownership are rechecked every 30 seconds.

The first server frame is a single persisted synchronization snapshot:

```json
{
  "type": "snapshot",
  "workflow": {"id": "…", "status": "RUNNING", "tasks": []},
  "events": [
    {
      "id": "…",
      "workflow_task_id": "…",
      "event_type": "run.started",
      "payload": {},
      "created_at": "…"
    }
  ]
}
```

It includes at most 500 events, ordered by creation time and ID. Later frames contain one new persisted event each:

```json
{"type":"event","event":{"id":"…","event_type":"task.started","payload":{"agent_id":"…","attempt":1},"created_at":"…"}}
```

Event records are read from PostgreSQL; the server polls for new rows and does not depend on an in-memory queue or broker. The frontend validates each frame at the boundary, deduplicates events by persisted UUID, coalesces state refresh through TanStack Query, and reconnects with capped backoff. Each reconnect starts with a new snapshot, recovering missed events and current task state. If refresh authentication is needed, the existing CSRF-protected refresh endpoint is used; credentials remain out of browser storage and URLs.

The currently persisted event types are `run.created`, `run.started`, `run.resumed`, `run.completed`, `run.failed`, `task.started`, `task.retrying`, `task.completed`, `task.finished`, `task.blocked`, and `task.interrupted`. The UI uses those event names and payloads rather than inventing progress. Unknown event names remain visible as their event type.

## Result review and outcome

After a `COMPLETED` or `PARTIAL` run, the Decision view can create a versioned result from persisted task outputs. Recommendations require approved source references and a completed verifier result with evidence references checked, conservative objective/constraint coverage, and no reported unsupported conclusions or inconsistencies. Dataset findings can include category-level numeric aggregates; they do not prove an option meets a constraint unless the data explicitly supports that interpretation. Missing evidence, incomplete coverage, or verification yields `PARTIAL`; the UI does not show a fabricated confidence percentage. Decision owners can approve or decline a result, record an outcome status and notes, and edit the persisted action plan. These actions are persisted but do not execute the plan.

## Node status mapping and layout

Run status comes directly from `WorkflowResponse`. Task status comes directly from `WorkflowTaskResponse`, with only these display derivations:

- `PENDING` becomes **Ready** when every declared dependency is `COMPLETED`; otherwise it remains **Pending**.
- `RUNNING` is **Retrying** only while the latest persisted transition for that agent is `task.retrying`; a subsequent `task.started` returns it to **Running**.
- `COMPLETED`, `FAILED`, and `NOT_CONFIGURED` are displayed directly.
- `BLOCKED` and `INTERRUPTED` are shown as **Blocked**.

Graph depth is derived from each task's `dependencies`. Root tasks connect to the workflow start; dependency edges are generated from each task's actual predecessor list. Independent tasks occupy parallel branches. React Flow provides pan/zoom for large teams; there is no fixed agent catalogue or fixed number of nodes. Reduced-motion preferences are respected by limiting animation to subtle running/retry indicators.

## Limitations

- Automatic planning requires the configured local Ollama model. Planner failures are surfaced and do not create a workflow.
- Evidence and verifier checks are bounded to persisted outputs and approved references; they cannot guarantee the truth of source documents or correctness of a recommendation.
- The deterministic alternative rule only recognizes an unambiguous supported lower-risk/safety statement. Other comparisons remain unresolved rather than receiving a guessed recommendation.
- Evidence retrieval requires indexed owner-owned documents attached to the decision; dataset analysis requires attached ready CSV/XLSX files.
- Event recovery snapshots are bounded to 500 records. Current team-size, retry, and payload limits keep normal phase workflows within that bound.
- WebSocket connection limits are per backend process; this phase adds no broker or cross-process connection coordinator.

## Tests and verification

From `frontend/`:

```powershell
npm test
npm run build
```

`npm run build` runs the TypeScript project checks and Vite production build. No ESLint script or ESLint dependency is configured in the current frontend package.

From `backend/`:

```powershell
uv run pytest -q tests/test_workflow_api.py tests/test_workflow_orchestration.py
uv run pytest -q tests/test_workflow_postgres_integration.py
uv run pytest -q
uv run python -m compileall -q app migrations tests
```

The API tests cover authenticated snapshot synchronization, persisted event delivery, invalid-token rejection, owner isolation, and async workflow creation. Planner API tests cover capability bounds, local inference unavailability, and decision ownership. Result tests cover evidence references, verification gating, persistence, approval, outcomes, and owner isolation. Browser workspace tests cover automatic plan/validate/start, manual advanced configuration, team confirmation gating, and loading/error states.

## Historical: Phase 1.11 verification record

The Phase 1.11 live verification used a temporary browser registration, a temporary draft decision, explicit problem-understanding confirmation, and a user-defined infrastructure-review team.

- The live `/decisions/{decision_id}/workspace/workflow` route loaded after rebuilding the frontend container. The optional-route pattern was corrected to a wildcard workspace route; browser and component tests cover `/workflow` and `/agents`.
- The browser started the real workflow API with `structured_output_contract`. The persisted run reached `NOT_CONFIGURED`, its one dynamic `Infrastructure Reviewer` node showed `Not configured`, and no fabricated output or evidence was displayed.
- The timeline showed `run.created`, `run.started`, `task.started`, `task.finished`, and `run.completed` persisted events. The agent drawer showed the backend role, responsibility, objective, task scope, capability, timestamps, attempt/retry counts, empty output, and safe error.
- Reloading the page restored the dynamic node and all five persisted timeline events. The route now avoids opening a WebSocket for terminal runs, eliminating an unnecessary terminal-run handshake.
- The temporary browser account identity was deleted with its draft decision and cascaded records. Verification showed `before_decisions=1`, `before_user=present`, and `after_user=absent`.
- The browser captured no application-level 404 after the route fix or unexpected page failure. The temporary run remained correctly honest that no executable capability handler exists.

Historical command verification:

- Frontend: `npm test` — 30 passed.
- Frontend: `npm run build` — passed; TypeScript and Vite build succeeded.
- Backend: `uv run pytest -q` — 88 passed, 6 skipped.
- Backend: `uv run python -m compileall -q app migrations tests` — passed.
- Backend: `uv lock --check` — passed.
- Backend: `uv run alembic check` — no schema drift.
- Compose: `docker compose config --quiet` — passed.
- Health: API and infrastructure endpoints returned healthy for backend, PostgreSQL, and Qdrant.

## Current integration verification

The final integration pass verified automatic capability planning and evidence-grounded result behavior without adding Phase 2 functionality.

- The authenticated browser created a temporary decision and confirmed its understanding. Automatic planning produced a dynamic four-task workflow; the run completed and its result was persisted.
- The result page was reloaded and restored `Version 2 · PARTIAL`. With no evidence document or dataset attached, synthesis made no recommendation, returned no approved evidence references, and marked evidence and data trust `INSUFFICIENT`.
- The temporary user was logged out and deleted. Its one decision, two workflow runs, and two result records were confirmed absent after deletion. No documents were uploaded, so this verification created no document files or Qdrant points.
- This browser pass does not verify evidence-backed recommendation generation or document-to-Qdrant ingestion; those paths were not exercised in this scenario.

Current command verification:

- Frontend: `npm test -- --run` — 32 passed across 9 files.
- Frontend: `npm run build` — passed; TypeScript and Vite production build succeeded.
- Backend: `uv run pytest -q` — 111 passed against the local PostgreSQL and Qdrant services.
- Backend: `uv run python -m compileall -q app migrations tests` — passed.
- Backend: `uv lock --check` — passed.
- Backend: `uv run alembic check` — no schema drift; current revision is `0008_result_approval_outcomes (head)`.
- Compose: `docker compose config --quiet` — passed.
- Health: backend API and infrastructure health endpoints, PostgreSQL, Qdrant, and Ollama were reachable and healthy.
- Repository: `git diff --check` — passed.
