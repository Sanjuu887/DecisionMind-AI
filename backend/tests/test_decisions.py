from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.api.v1.routes.intelligence import get_inference_service
from app.main import app
from app.services.meta_agent import MetaAgentPlan, PlannedAgent


@pytest.fixture
def decisions_client(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'decisions.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def register_user(client: TestClient, email: str) -> tuple[str, UUID]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Decision Test User",
            "email": email,
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert response.status_code == 201
    result = response.json()
    return result["access_token"], UUID(result["user"]["id"])


def payload(title: str = "Choose a launch date") -> dict[str, object]:
    return {
        "title": title,
        "problem_statement": "We need to choose when to launch the product.",
        "desired_outcome": "Choose a date that balances quality and demand.",
        "context": "The team can support either proposed date.",
        "alternatives": ["Launch next month", "Launch next quarter"],
    }


def test_decision_crud_is_user_scoped_and_submission_is_read_only(
    decisions_client: TestClient,
) -> None:
    client = decisions_client
    owner_token, _ = register_user(client, "owner@example.com")
    other_token, _ = register_user(client, "other@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}

    assert client.get("/api/v1/decisions").status_code == 401
    created = client.post(
        "/api/v1/decisions",
        headers=owner_headers,
        json=payload(),
    )
    assert created.status_code == 201
    draft = created.json()
    decision_id = draft["id"]
    assert draft["status"] == "DRAFT"
    assert draft["alternatives"] == ["Launch next month", "Launch next quarter"]
    assert "user_id" not in draft

    updated = client.patch(
        f"/api/v1/decisions/{decision_id}",
        headers=owner_headers,
        json={"title": "Choose a product launch date"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Choose a product launch date"

    disposable_draft = client.post(
        "/api/v1/decisions",
        headers=owner_headers,
        json=payload("Draft to delete"),
    )
    deleted = client.delete(
        f"/api/v1/decisions/{disposable_draft.json()['id']}",
        headers=owner_headers,
    )
    assert deleted.status_code == 204
    assert client.get(
        f"/api/v1/decisions/{disposable_draft.json()['id']}",
        headers=owner_headers,
    ).status_code == 404

    for method, path, body in (
        ("get", f"/api/v1/decisions/{decision_id}", None),
        ("patch", f"/api/v1/decisions/{decision_id}", {"title": "Tamper"}),
        ("delete", f"/api/v1/decisions/{decision_id}", None),
        ("post", f"/api/v1/decisions/{decision_id}/submit", None),
    ):
        response = client.request(
            method.upper(),
            path,
            headers=other_headers,
            json=body,
        )
        assert response.status_code == 404

    submitted = client.post(
        f"/api/v1/decisions/{decision_id}/submit",
        headers=owner_headers,
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "SUBMITTED"
    assert submitted.json()["submitted_at"] is not None
    assert client.patch(
        f"/api/v1/decisions/{decision_id}",
        headers=owner_headers,
        json={"title": "No longer editable"},
    ).status_code == 409
    assert client.delete(
        f"/api/v1/decisions/{decision_id}",
        headers=owner_headers,
    ).status_code == 409
    assert client.post(
        f"/api/v1/decisions/{decision_id}/submit",
        headers=owner_headers,
    ).status_code == 409


def test_decision_list_search_filter_pagination_and_summary(
    decisions_client: TestClient,
) -> None:
    client = decisions_client
    token, _ = register_user(client, "list@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post("/api/v1/decisions", headers=headers, json=payload("Alpha choice"))
    second = client.post("/api/v1/decisions", headers=headers, json=payload("Beta choice"))
    assert first.status_code == second.status_code == 201

    client.post(
        f"/api/v1/decisions/{second.json()['id']}/submit",
        headers=headers,
    )

    listed = client.get(
        "/api/v1/decisions",
        headers=headers,
        params={"q": "Alpha", "status": "DRAFT", "page": 1, "page_size": 1},
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["pages"] == 1
    assert listed.json()["items"][0]["id"] == first.json()["id"]

    sorted_list = client.get(
        "/api/v1/decisions",
        headers=headers,
        params={"sort_by": "title", "sort_order": "asc"},
    )
    assert [item["title"] for item in sorted_list.json()["items"]] == [
        "Alpha choice",
        "Beta choice",
    ]

    empty_page = client.get(
        "/api/v1/decisions",
        headers=headers,
        params={"page": 5, "page_size": 1},
    )
    assert empty_page.status_code == 200
    assert empty_page.json()["items"] == []

    summary = client.get("/api/v1/decisions/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["total"] == 2
    assert summary.json()["drafts"] == 1
    assert summary.json()["submitted"] == 1
    assert len(summary.json()["recent_decisions"]) == 2


def test_decision_rejects_client_owned_fields_and_invalid_updates(
    decisions_client: TestClient,
) -> None:
    client = decisions_client
    token, _ = register_user(client, "validation@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    injected_owner = payload()
    injected_owner["user_id"] = "00000000-0000-0000-0000-000000000001"
    assert client.post(
        "/api/v1/decisions",
        headers=headers,
        json=injected_owner,
    ).status_code == 422

    created = client.post("/api/v1/decisions", headers=headers, json=payload())
    decision_id = created.json()["id"]
    assert client.patch(
        f"/api/v1/decisions/{decision_id}",
        headers=headers,
        json={"title": None},
    ).status_code == 422
    assert client.patch(
        f"/api/v1/decisions/{decision_id}",
        headers=headers,
        json={"status": "SUBMITTED"},
    ).status_code == 422
    assert client.patch(
        f"/api/v1/decisions/{decision_id}",
        headers=headers,
        json={},
    ).status_code == 422


def test_meta_agent_plan_is_owner_scoped_and_server_capability_bounded(
    decisions_client: TestClient,
) -> None:
    client = decisions_client
    owner_token, _ = register_user(client, "planner-owner@example.com")
    other_token, _ = register_user(client, "planner-other@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}
    created = client.post(
        "/api/v1/decisions",
        headers=owner_headers,
        json=payload("Plan a team"),
    )
    decision_id = created.json()["id"]

    class FakeInference:
        async def generate_structured(self, prompt, response_model):
            assert "local_llm_reasoning" in prompt
            return MetaAgentPlan(
                team_name="Context-specific planning team",
                agents=[
                    PlannedAgent(
                        agent_id="context-review",
                        display_name="Context Reviewer",
                        role="Decision Context Analyst",
                        responsibility="Review the supplied decision context.",
                        objective="Identify bounded observations.",
                        task_scope=["Use only the supplied decision context."],
                        required_capabilities=["local_llm_reasoning"],
                    )
                ],
            )

    app.dependency_overrides[get_inference_service] = lambda: FakeInference()
    response = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=owner_headers,
        json={"requested_capabilities": ["local_llm_reasoning"]},
    )
    assert response.status_code == 200
    assert response.json()["team"]["agents"][0]["professional_role"] == (
        "Decision Context Analyst"
    )

    verified_plan = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=owner_headers,
        json={
            "requested_capabilities": [
                "local_llm_reasoning",
                "verification",
            ]
        },
    )
    assert verified_plan.status_code == 200
    assert any(
        "verification" in agent["required_capabilities"]
        for agent in verified_plan.json()["agents"]
    )
    verifier = next(
        agent
        for agent in verified_plan.json()["agents"]
        if "verification" in agent["required_capabilities"]
    )
    assert verifier["dependencies"] == ["context-review"]

    automatic_plan = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=owner_headers,
        json={},
    )
    assert automatic_plan.status_code == 200
    assert any(
        "critic_review" in agent["required_capabilities"]
        for agent in automatic_plan.json()["agents"]
    )

    forbidden_capability = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=owner_headers,
        json={"requested_capabilities": ["structured_output_contract"]},
    )
    assert forbidden_capability.status_code == 422

    unknown_capability = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=owner_headers,
        json={"requested_capabilities": ["unregistered_capability"]},
    )
    assert unknown_capability.status_code == 422

    other_user_response = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=other_headers,
        json={},
    )
    assert other_user_response.status_code == 404

    class UnavailableInference:
        async def generate_structured(self, prompt, response_model):
            raise RuntimeError("local model offline")

    app.dependency_overrides[get_inference_service] = (
        lambda: UnavailableInference()
    )
    unavailable = client.post(
        f"/api/v1/intelligence/decisions/{decision_id}/plan",
        headers=owner_headers,
        json={},
    )
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "meta_agent_unavailable"
