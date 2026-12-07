# Dynamic Agent Factory

## Scope and boundary

The Agent Factory provides a reusable, stateless foundation for defining specialist teams around an actual decision problem. Professional roles are free-form validated strings; the platform does not select from a fixed role catalogue or require a Python class for each profession.

This phase creates configuration, not running agents. It does not execute specification content, load per-agent LLMs, call external tools, run research, persist team configurations, or orchestrate agents. `execution_status: "configuration_only"` on the resulting team and the currently registered capability makes this boundary explicit. No database migration or agent-runtime table is required.

## Agent and team definitions

An agent specification contains:

- A unique team-local `agent_id`, display name, professional role, description, responsibility, objective, and bounded task scope.
- Required capability IDs, strict input/output data contracts, and dependencies on other agents in the same team.
- An execution priority, bounded per-agent resource constraints, an explicit permission boundary, and scalar-only configuration metadata.

All models reject unknown fields and use strict Pydantic validation. Contract field names and capability IDs must be unique in their scopes. Executable code, nested arbitrary metadata, and wildcard permissions are rejected. Team names and required descriptions cannot normalize to blank.

Current bounds are 20 agents per team and 8 requested capabilities per agent (hard maximums are 50 and 20 respectively). Individual resource limits are bounded by the schema. Dependency references must exist within the team; self-dependencies and cycles are rejected. Valid dependencies are returned in deterministic topological order, with execution priority and ID used to order otherwise-ready agents.

## Capability registry

The in-memory `CapabilityRegistry` stores validated capability definitions separately from their execution. Each definition includes a unique ID, name, description, category, input/output contracts, required permissions, execution restrictions, availability, execution status, and semantic version.

The registry rejects duplicate IDs and unrecognized permission requirements. It supports lookup, category filtering, and request resolution; unknown and disabled capabilities produce safe application errors. A capability's presence alone does not mean it runs. The initial `structured_output_contract` entry is explicitly `configuration_only`, and no external research, file, network, or model-execution capability is registered.

Authenticated workflow users receive the server-defined workflow grant set:
`agent.configuration.validate`, `decision.context.read`,
`knowledge.document.read`, `knowledge.dataset.read`, `analysis.calculate`,
and `analysis.verify`. A specification cannot grant itself access: requested
permissions must be known, present in the agent's boundary, and granted by the
server-side policy. The Agent Factory validation endpoint uses this same
workflow grant set so frontend validation matches workflow execution. It does
not grant unrestricted tools, shell/filesystem access, external research
permissions or unrelated privileges.

## API

All routes require an authenticated bearer access token and use the `/api/v1` prefix:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/agent-factory/capabilities` | List available capability definitions; optional `category` filter |
| `GET` | `/agent-factory/capabilities/{capability_id}` | Inspect one capability definition |
| `POST` | `/agent-factory/validate` | Validate a team and return resolved definitions and execution order |
| `POST` | `/agent-factory/configurations` | Return a generated configuration ID and validated, non-executable team configuration |

Validation and configuration requests use the same `AgentTeamSpecification` JSON body. Expected errors use the application's safe error envelope: malformed or unsafe specifications and unknown/disabled capability requests return 422, missing capabilities return 404, permission failures return 403, and missing/expired authentication returns 401. The configuration endpoint does not persist the response and there is no configuration-retrieval endpoint.

### Request example

```json
{
  "team_name": "Startup expansion review",
  "agents": [
    {
      "agent_id": "cashflow-reviewer",
      "display_name": "Cash-flow Reviewer",
      "professional_role": "Early-stage Finance Analyst",
      "description": "Assesses financing and runway implications.",
      "responsibility": "Review the supplied decision context from a finance perspective.",
      "objective": "Produce structured, bounded findings for the decision owner.",
      "task_scope": ["Assess stated costs, funding constraints, and runway assumptions."],
      "required_capabilities": ["structured_output_contract"],
      "input_contract": {
        "fields": [
          {
            "name": "decision_context",
            "type": "string",
            "description": "User-provided problem context."
          }
        ]
      },
      "output_contract": {
        "fields": [
          {
            "name": "findings",
            "type": "string",
            "description": "Bounded structured findings."
          }
        ]
      },
      "dependencies": [],
      "execution_priority": 50,
      "resource_constraints": {
        "max_input_tokens": 8192,
        "max_output_tokens": 2048,
        "timeout_seconds": 120
      },
      "permission_boundaries": {
        "allowed_permissions": ["agent.configuration.validate"]
      },
      "configuration_metadata": {
        "decision_domain": "startup-expansion"
      }
    }
  ]
}
```

### Other problem-specific team shapes

The roles below are illustrative user-defined specifications, not built-in agents. Each role is supplied with its own responsibility, scope, contracts, permitted capabilities, and dependencies in the same request schema.

| Decision domain | Example dynamically defined roles |
| --- | --- |
| Startup expansion | CEO / Strategy Expert, CFO, CTO, Market Research Analyst, Risk Analyst |
| College infrastructure | Academic Expert, Financial Planner, Infrastructure Expert, Student Demand Analyst |
| Technology architecture | System Architect, Security Expert, Backend Engineer, Infrastructure Engineer, Cost Analyst |

## Integration boundary for later phases

The Meta-Agent can later produce an `AgentTeamSpecification` based on a decision and pass it to `AgentFactory.validate_specification`. A future execution/orchestration layer can consume `ValidatedAgentTeam`, its contracts, resolved capability definitions, and dependency order. This phase deliberately does not define LLM planning, execution state, LangGraph nodes, parallel work, external tool adapters, WebSocket events, or final synthesis.

## Tests

From `backend/`, run focused tests with:

```powershell
uv run pytest -q tests/test_agent_factory.py tests/test_agent_factory_api.py
```

The tests cover arbitrary roles, strict input contracts, code/extra-field rejection, capability and permission validation, team/capability bounds, duplicate IDs, dependency errors and cycles, registry behavior, endpoint authentication, and safe API responses.

### Live integration verification

The existing integration tests use `TEST_DATABASE_URL` and `TEST_QDRANT_URL`. For local verification, derive them from the existing Pydantic settings so credentials are neither copied into commands nor printed, and keep the values in the test process environment only. Run from `backend/`:

```powershell
@'
import os
import subprocess
import sys
from app.core.config import get_settings
from app.db.session import check_database_connection, create_database_engine
from app.services.qdrant import check_qdrant_connection, create_qdrant_client

settings = get_settings()
database_url = settings.sqlalchemy_database_url
engine = create_database_engine(database_url)
try:
    check_database_connection(engine)
finally:
    engine.dispose()
client = create_qdrant_client(settings)
try:
    check_qdrant_connection(client)
finally:
    client.close()
os.environ["TEST_DATABASE_URL"] = database_url.render_as_string(hide_password=False)
os.environ["TEST_QDRANT_URL"] = settings.qdrant_connection_url
result = subprocess.run(
    [sys.executable, "-m", "pytest", "-q", "-rs"],
    env=os.environ,
    check=False,
)
raise SystemExit(result.returncode)
'@ | uv run python -
```

The settings-derived database URL points to the existing local PostgreSQL service; the Qdrant URL points to the existing local Qdrant service. This does not edit `.env`, change credentials, create a database, or alter Docker volumes. Run only against the project development database with migrations already applied: the PostgreSQL integration fixtures create uniquely marked temporary accounts and records and assert their cleanup. The Qdrant check is read-only.

Final integration verification on 2026-12-04 confirmed both connections and ran the complete backend suite: **77 passed, 0 skipped**. The six integration-marked checks (PostgreSQL decision, understanding, document and connection tests; Qdrant connection; Compose validation) were included. The database reported Alembic revision `0005_knowledge_documents` at head. Compose configuration and both API health endpoints passed. One pre-existing Starlette/httpx deprecation warning remains.

Ruff is not configured in the project and is not included as a dependency, so no Ruff check was run. Agent configurations remain in-memory responses, not owner-persisted resources; user-to-user retrieval isolation therefore does not apply. This phase does not provide role-based entitlements beyond the server's current configuration-validation permission grant.
