from collections.abc import Iterator
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.schemas.agents import CapabilityDefinition, ContractField, DataContract
from app.services.capability_registry import CapabilityRegistry
from app.api.v1.routes.agent_factory import get_capability_registry


@pytest.fixture
def agent_api_client(tmp_path) -> Iterator[tuple[TestClient, sessionmaker]]:
    engine = create_engine(f"sqlite:///{tmp_path / 'agent-factory-api.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )
    existing_overrides = app.dependency_overrides.copy()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(existing_overrides)
        engine.dispose()


def register_user(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Factory API User",
            "email": "factory-api@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def agent_payload(
    *,
    agent_id: str = "financial-reviewer",
    role: str = "Climate Adaptation Economist",
    capabilities: list[str] | None = None,
    permissions: list[str] | None = None,
) -> dict:
    return {
        "team_name": "Problem-specific team",
        "agents": [
            {
                "agent_id": agent_id,
                "display_name": f"{role} profile",
                "professional_role": role,
                "description": "Assesses one professional perspective.",
                "responsibility": "Review the decision context.",
                "objective": "Produce structured, bounded findings.",
                "task_scope": ["Assess the supplied decision context."],
                "required_capabilities": capabilities or [],
                "input_contract": {
                    "fields": [
                        {
                            "name": "context",
                            "type": "string",
                            "description": "Decision context.",
                        }
                    ]
                },
                "output_contract": {
                    "fields": [
                        {
                            "name": "findings",
                            "type": "string",
                            "description": "Structured findings.",
                        }
                    ]
                },
                "permission_boundaries": {
                    "allowed_permissions": permissions or []
                },
            }
        ],
    }


def test_agent_factory_endpoints_require_authentication(
    agent_api_client,
) -> None:
    client, _ = agent_api_client

    responses = [
        client.get("/api/v1/agent-factory/capabilities"),
        client.get(
            "/api/v1/agent-factory/capabilities/structured_output_contract"
        ),
        client.post(
            "/api/v1/agent-factory/validate",
            json=agent_payload(),
        ),
        client.post(
            "/api/v1/agent-factory/configurations",
            json=agent_payload(),
        ),
    ]

    assert [response.status_code for response in responses] == [
        401,
        401,
        401,
        401,
    ]


def test_agent_factory_lists_and_creates_dynamic_configuration(
    agent_api_client,
) -> None:
    client, _ = agent_api_client
    token = register_user(client)
    headers = {"Authorization": f"Bearer {token}"}

    listing = client.get(
        "/api/v1/agent-factory/capabilities?category=configuration",
        headers=headers,
    )
    assert listing.status_code == 200
    assert [item["capability_id"] for item in listing.json()] == [
        "structured_output_contract"
    ]

    details = client.get(
        "/api/v1/agent-factory/capabilities/structured_output_contract",
        headers=headers,
    )
    assert details.status_code == 200
    assert details.json()["execution_status"] == "configuration_only"
    assert details.json()["input_schema"]["fields"][0]["name"] == (
        "contract_field_count"
    )
    assert details.json()["output_schema"]["fields"][0]["name"] == (
        "configuration_validated"
    )
    assert details.json()["permission_requirements"] == [
        "agent.configuration.validate"
    ]

    specification = agent_payload(
        role="Community Health Infrastructure Planner",
        capabilities=["structured_output_contract"],
        permissions=["agent.configuration.validate"],
    )
    validated = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=specification,
    )
    assert validated.status_code == 200
    assert validated.json()["agents"][0]["specification"]["professional_role"] == (
        "Community Health Infrastructure Planner"
    )

    created = client.post(
        "/api/v1/agent-factory/configurations",
        headers=headers,
        json=specification,
    )
    assert created.status_code == 200
    assert created.json()["configuration_id"]
    assert created.json()["execution_status"] == "configuration_only"
    assert "user_id" not in created.json()


def test_agent_factory_workflow_validation_accepts_workflow_capability_permissions(
    agent_api_client,
) -> None:
    client, _ = agent_api_client
    token = register_user(client)
    headers = {"Authorization": f"Bearer {token}"}
    for capability_id, permission_ids, output_field in [
        ("evidence_retrieval", ["knowledge.document.read"], "evidence"),
        (
            "dataset_analysis",
            ["knowledge.dataset.read", "analysis.calculate"],
            "analysis",
        ),
        ("verification", ["analysis.verify"], "verification"),
    ]:
        specification = {
            "team_name": "Five-agent integration team",
            "agents": [
                {
                    "agent_id": capability_id.replace("_", "-"),
                    "display_name": f"{capability_id} profile",
                    "professional_role": "Integration Specialist",
                    "description": "Uses a real workflow capability.",
                    "responsibility": "Inspect bounded workflow context.",
                    "objective": "Return structured output.",
                    "task_scope": ["Use only supplied context."],
                    "required_capabilities": [capability_id],
                    "input_contract": {
                        "fields": [
                            {
                                "name": "decision_context",
                                "type": "string",
                                "description": "Serialized decision context.",
                            },
                            {
                                "name": "dependency_results",
                                "type": "string",
                                "description": "Serialized prerequisite results.",
                            },
                        ]
                    },
                    "output_contract": {
                        "fields": [
                            {
                                "name": output_field,
                                "type": "string",
                                "description": "Structured result.",
                            }
                        ]
                    },
                    "permission_boundaries": {
                        "allowed_permissions": [
                            "decision.context.read",
                            *permission_ids,
                        ]
                    },
                }
            ],
        }
        response = client.post(
            "/api/v1/agent-factory/validate",
            headers=headers,
            json=specification,
        )
        assert response.status_code == 200, response.text
        assert response.json()["agents"][0]["resolved_capabilities"][0][
            "execution_status"
        ] == "implemented"


def test_agent_factory_api_returns_safe_validation_and_permission_errors(
    agent_api_client,
) -> None:
    client, _ = agent_api_client
    token = register_user(client)
    headers = {"Authorization": f"Bearer {token}"}

    invalid = agent_payload()
    invalid["agents"][0]["python_code"] = "print('not executed')"
    invalid_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=invalid,
    )
    assert invalid_response.status_code == 422
    assert "not executed" not in invalid_response.text

    unknown_capability = agent_payload(capabilities=["external_research"])
    unknown_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=unknown_capability,
    )
    assert unknown_response.status_code == 422
    assert unknown_response.json()["error"]["code"] == "unknown_capability"

    denied_permission = agent_payload(
        permissions=["research.external.read"]
    )
    denied_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=denied_permission,
    )
    assert denied_response.status_code == 403
    assert denied_response.json()["error"]["code"] == "agent_permission_denied"


def test_agent_factory_api_rejects_limits_dependencies_and_malformed_contracts(
    agent_api_client,
) -> None:
    client, _ = agent_api_client
    token = register_user(client)
    headers = {"Authorization": f"Bearer {token}"}

    oversized_team = {
        "team_name": "Oversized team",
        "agents": [],
    }
    for index in range(21):
        member = agent_payload(agent_id=f"team-member-{index}")["agents"][0]
        oversized_team["agents"].append(member)
    team_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=oversized_team,
    )
    assert team_response.status_code == 422
    assert team_response.json()["error"]["code"] == "invalid_agent_specification"

    too_many_capabilities = agent_payload(
        capabilities=[f"capability-{index}" for index in range(9)]
    )
    capability_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=too_many_capabilities,
    )
    assert capability_response.status_code == 422
    assert capability_response.json()["error"]["code"] == (
        "invalid_agent_specification"
    )

    missing_dependency = agent_payload()
    missing_dependency["agents"][0]["dependencies"] = ["missing-agent"]
    missing_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=missing_dependency,
    )
    assert missing_response.status_code == 422
    assert missing_response.json()["error"]["code"] == (
        "invalid_agent_specification"
    )

    cyclic_dependencies = {
        "team_name": "Cyclic team",
        "agents": [],
    }
    first = agent_payload(agent_id="first-reviewer")["agents"][0]
    second = deepcopy(agent_payload(agent_id="second-reviewer")["agents"][0])
    first["dependencies"] = ["second-reviewer"]
    second["dependencies"] = ["first-reviewer"]
    cyclic_dependencies["agents"] = [first, second]
    cycle_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=cyclic_dependencies,
    )
    assert cycle_response.status_code == 422
    assert cycle_response.json()["error"]["code"] == (
        "invalid_agent_specification"
    )

    malformed_contract = agent_payload()
    field = malformed_contract["agents"][0]["input_contract"]["fields"][0]
    malformed_contract["agents"][0]["input_contract"]["fields"].append(field)
    contract_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=malformed_contract,
    )
    assert contract_response.status_code == 422
    assert contract_response.json()["error"]["code"] == "validation_error"

    invalid_resources = agent_payload()
    invalid_resources["agents"][0]["resource_constraints"] = {
        "max_input_tokens": 8192,
        "max_output_tokens": 32001,
        "timeout_seconds": 120,
    }
    resource_response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=invalid_resources,
    )
    assert resource_response.status_code == 422
    assert resource_response.json()["error"]["code"] == "validation_error"


def test_agent_factory_api_rejects_disabled_capability(agent_api_client) -> None:
    client, _ = agent_api_client
    token = register_user(client)
    headers = {"Authorization": f"Bearer {token}"}

    input_schema = DataContract(
        fields=[
            ContractField(
                name="input",
                type="string",
                description="Capability input.",
            )
        ]
    )
    output_schema = DataContract(
        fields=[
            ContractField(
                name="output",
                type="string",
                description="Capability output.",
            )
        ]
    )
    disabled = CapabilityDefinition(
        capability_id="disabled_research",
        name="Disabled research",
        description="A capability definition that is unavailable.",
        category="research",
        input_schema=input_schema,
        output_schema=output_schema,
        execution_restrictions=["Not executable in this phase."],
        availability_status="disabled",
        execution_status="not_implemented",
        version="1.0.0",
    )
    app.dependency_overrides[get_capability_registry] = lambda: CapabilityRegistry(
        [disabled]
    )
    available = client.get(
        "/api/v1/agent-factory/capabilities",
        headers=headers,
    )
    assert available.status_code == 200
    assert available.json() == []
    response = client.post(
        "/api/v1/agent-factory/validate",
        headers=headers,
        json=agent_payload(capabilities=["disabled_research"]),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "capability_unavailable"
