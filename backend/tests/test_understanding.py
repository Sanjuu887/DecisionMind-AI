import asyncio
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.api.v1.routes.intelligence import get_inference_service
from app.main import app
from app.models.decision import Decision
from app.models.understanding import FollowUpAnswer, UnderstandingRevision
from app.services.intelligence import InferenceUnavailableError
from app.services.semantic_understanding import generate_semantic_followups
from app.services.understanding import _domain_for


class EmptySemanticInference:
    async def generate_structured(self, prompt, response_model):
        return response_model(questions=[])


@pytest.fixture
def understanding_client(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'understanding.db'}")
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
    app.dependency_overrides[get_inference_service] = EmptySemanticInference
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Understanding Test User",
            "email": email,
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_decision(
    client: TestClient,
    headers: dict[str, str],
    *,
    problem: str,
    outcome: str | None = None,
    context: str | None = None,
    alternatives: list[str] | None = None,
    constraints: list[str] | None = None,
) -> str:
    response = client.post(
        "/api/v1/decisions",
        headers=headers,
        json={
            "title": "Choose a student intervention",
            "problem_statement": problem,
            "desired_outcome": outcome,
            "context": context,
            "alternatives": alternatives or [],
            "constraints": constraints or [],
            "resources": [],
            "assumptions": [],
            "assumptions_acknowledged": False,
            "known_evidence": [],
            "domain_override": None,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def answer_for(question: dict) -> object:
    return {
        "missing_objective": "Improve student learning by the end of term.",
        "unclear_decision": "Select a targeted intervention for the students.",
        "missing_alternatives": "Small-group tutoring\nAdditional practice sessions",
        "missing_constraints": "Budget limit is $5000\nFinish before the next term",
        "missing_resources": "Two teachers and four hours each week",
        "missing_evidence": "Recent topic-level assessment results",
        "unacknowledged_assumptions": True,
        "contradictory_constraints": "Must use suppliers in Canada",
    }.get(question["question_key"], "Clarified for this decision.")


def test_domain_detection_does_not_match_keywords_inside_other_words() -> None:
    assert _domain_for("Compare career growth across two job roles.") == "CAREER"
    assert _domain_for("The patient needs ongoing care.") == "HEALTHCARE"


def test_understanding_is_owner_scoped_and_uses_transparent_provenance(
    understanding_client,
) -> None:
    client, _ = understanding_client
    owner = register(client, "understanding-owner@example.com")
    other = register(client, "understanding-other@example.com")
    decision_id = create_decision(
        client,
        owner,
        problem="Students are performing poorly in mathematics.",
    )

    assert client.get(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=owner,
    ).status_code == 404
    started = client.post(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=owner,
    )
    assert started.status_code == 200
    body = started.json()
    assert body["fields"]["detected_domain"]["value"] == "EDUCATION"
    assert body["fields"]["detected_domain"]["provenance"] == "SYSTEM_DETECTED"
    assert body["fields"]["actual_decision"]["value"] is None
    assert "unclear_decision" in {gap["gap_key"] for gap in body["gaps"]}
    assert "insufficient_context" not in {gap["gap_key"] for gap in body["gaps"]}
    assert body["readiness_status"] == "BLOCKED"
    assert len([q for q in body["questions"] if q["status"] == "PENDING"]) <= 3

    assert client.get(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=other,
    ).status_code == 404
    assert client.post(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=other,
    ).status_code == 404
    assert client.get(
        f"/api/v1/decisions/{decision_id}/understanding/readiness",
        headers=owner,
    ).status_code == 200
    assert client.post(
        f"/api/v1/decisions/{decision_id}/understanding",
    ).status_code == 401


def test_semantic_followups_use_problem_context_and_can_be_skipped(
    understanding_client,
) -> None:
    client, _ = understanding_client

    class StakeholderInference:
        async def generate_structured(self, prompt, response_model):
            assert "customer support platform" in prompt
            assert "annual operating cost" in prompt
            return response_model(
                questions=[
                    {
                        "category": "STAKEHOLDERS",
                        "question_text": "Which teams must approve the platform migration?",
                        "purpose": "Identify required decision owners before comparing options.",
                        "why_it_matters": "Missing approvers can make the chosen migration infeasible.",
                        "target_field": "context",
                        "priority": "MEDIUM",
                    }
                ],
                attachments=[
                    {
                        "kind": "DOCUMENT",
                        "necessity": "OPTIONAL",
                        "reason": "A vendor support and service-level comparison would help assess migration reliability.",
                    }
                ],
            )

    app.dependency_overrides[get_inference_service] = StakeholderInference
    headers = register(client, "understanding-semantic@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem=(
            "Should our company move the customer support platform from legacy CRM A "
            "to hosted CRM B?"
        ),
        outcome="Reduce annual operating cost while maintaining response quality.",
        context="The migration requires staff retraining.",
        alternatives=["Keep legacy CRM A", "Move to hosted CRM B"],
        constraints=["Maintain existing customer-data protections"],
    )
    path = f"/api/v1/decisions/{decision_id}/understanding"
    started = client.post(path, headers=headers)
    assert started.status_code == 200, started.text
    state = started.json()
    assert state["readiness_status"] == "READY_FOR_REVIEW"
    assert state["attachment_guidance"] == [
        {
            "kind": "DOCUMENT",
            "necessity": "OPTIONAL",
            "reason": "A vendor support and service-level comparison would help assess migration reliability.",
        }
    ]
    question = next(
        item
        for item in state["questions"]
        if item["question_text"]
        == "Which teams must approve the platform migration?"
    )
    assert question["required"] is False
    assert state["fields"]["missing_information"]["source_detail"] == (
        "Local semantic review and deterministic checks"
    )

    skipped = client.post(
        f"{path}/questions/{question['id']}/skip",
        headers=headers,
        json={"expected_version": state["version"]},
    )
    assert skipped.status_code == 200, skipped.text
    after_skip = skipped.json()
    assert next(
        item for item in after_skip["questions"] if item["id"] == question["id"]
    )["status"] == "SKIPPED"
    assert not [
        item
        for item in after_skip["questions"]
        if item["status"] == "PENDING"
        and item["question_text"]
        == "Which teams must approve the platform migration?"
    ]


def test_semantic_field_suggestions_remain_unaccepted_until_user_saves(
    understanding_client,
) -> None:
    client, factory = understanding_client

    class CareerInference:
        async def generate_structured(self, prompt, response_model):
            assert "suggested_fields" in prompt
            return response_model(
                questions=[],
                suggested_fields={
                    "alternatives": [
                        "Accept the remote product analyst role",
                        "Stay in the current hybrid role",
                    ],
                    "constraints": [
                        "want long-term career growth",
                        "preserve monthly family income",
                    ],
                    "resources": ["six months of promotion-review data"],
                },
            )

    app.dependency_overrides[get_inference_service] = CareerInference
    headers = register(client, "understanding-suggestions@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem=(
            "Should I accept the remote product analyst role or stay in my current "
            "hybrid role? I want long-term career growth while preserving monthly "
            "family income."
        ),
    )

    response = client.post(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    state = response.json()
    assert state["readiness_status"] == "BLOCKED"
    assert any(
        item["question_key"] == "missing_objective"
        and item["status"] == "PENDING"
        for item in state["questions"]
    )
    assert state["fields"]["objective"]["value"] == (
        "long-term career growth while preserving monthly family income"
    )
    assert state["fields"]["objective"]["provenance"] == "SYSTEM_DETECTED"
    assert "save explicitly" in state["fields"]["objective"]["source_detail"]
    assert state["fields"]["actual_decision"]["value"].startswith("Choose between")
    assert state["fields"]["constraints"]["value"] == [
        "preserve monthly family income"
    ]
    assert state["fields"]["known_evidence"]["value"] == [
        "six months of promotion-review data"
    ]
    with factory() as session:
        decision = session.get(Decision, UUID(decision_id))
        assert decision is not None
        assert decision.desired_outcome is None
        assert decision.alternatives == []


def test_skipped_gap_stays_deferred_after_reassessment(understanding_client) -> None:
    client, _ = understanding_client
    headers = register(client, "understanding-skip-reassess@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem="Should we expand this service with our limited staff capacity?",
        outcome="Increase service coverage.",
        alternatives=["Expand the service", "Keep current coverage"],
    )
    path = f"/api/v1/decisions/{decision_id}/understanding"
    started = client.post(path, headers=headers)
    assert started.status_code == 200, started.text
    state = started.json()
    question = next(
        item for item in state["questions"]
        if item["question_key"] == "missing_resources"
    )
    skipped = client.post(
        f"{path}/questions/{question['id']}/skip",
        headers=headers,
        json={"expected_version": state["version"]},
    )
    assert skipped.status_code == 200, skipped.text
    state = skipped.json()
    reassessed = client.post(
        f"{path}/reassess",
        headers=headers,
        json={"expected_version": state["version"]},
    )
    assert reassessed.status_code == 200, reassessed.text
    state = reassessed.json()
    gap = next(item for item in state["gaps"] if item["gap_key"] == "missing_resources")
    question = next(item for item in state["questions"] if item["id"] == question["id"])
    assert gap["status"] == "DEFERRED"
    assert question["status"] == "SKIPPED"


def test_blocking_gap_gets_question_before_optional_question_cap(
    understanding_client,
) -> None:
    client, _ = understanding_client

    class ThreeOptionalQuestions:
        async def generate_structured(self, prompt, response_model):
            return response_model(
                questions=[
                    {
                        "category": "STAKEHOLDERS",
                        "question_text": f"Which stakeholder group {index} should be included?",
                        "purpose": "Identify a relevant stakeholder group.",
                        "why_it_matters": "The stakeholder view can help assess the problem.",
                        "target_field": "context",
                        "priority": "LOW",
                    }
                    for index in range(1, 4)
                ]
            )

    app.dependency_overrides[get_inference_service] = ThreeOptionalQuestions
    headers = register(client, "understanding-question-priority@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem="Compare the two options.",
        alternatives=["Option A", "Option B"],
    )
    response = client.post(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    state = response.json()
    assert len([item for item in state["questions"] if item["status"] == "PENDING"]) == 3
    assert any(
        item["question_key"] == "missing_objective"
        and item["status"] == "PENDING"
        and item["required"]
        for item in state["questions"]
    )


def test_semantic_review_failure_is_reported_without_blocking_basic_checks(
    understanding_client,
) -> None:
    client, _ = understanding_client

    class UnavailableInference:
        async def generate_structured(self, prompt, response_model):
            raise InferenceUnavailableError("Ollama inference timed out")

    app.dependency_overrides[get_inference_service] = UnavailableInference
    headers = register(client, "understanding-fallback@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem="We need to choose a site for a new warehouse.",
    )
    response = client.post(
        f"/api/v1/decisions/{decision_id}/understanding",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    state = response.json()
    assert state["readiness_status"] == "NEEDS_INFORMATION"
    assert state["fields"]["missing_information"]["source_detail"] == (
        "Deterministic checks only; local semantic review is unavailable"
    )


def test_semantic_output_is_normalized_and_avoids_unrequested_sensitive_files() -> None:
    class CareerInference:
        async def generate_structured(self, prompt, response_model):
            return response_model(
                questions=[
                    {
                        "category": "SCOPE",
                        "question_text": "What minimum monthly income must be preserved?",
                        "purpose": "Clarify the budget floor before comparing career choices.",
                        "why_it_matters": "The options cannot be assessed against the stated budget without this limit.",
                        "target_field": "resources",
                        "priority": "HIGH",
                    }
                ],
                attachments=[
                    {
                        "kind": "DOCUMENT",
                        "necessity": "ESSENTIAL",
                        "reason": "A payslip would show the exact income and deductions.",
                    },
                    {
                        "kind": "DOCUMENT",
                        "necessity": "ESSENTIAL",
                        "reason": "A job description would help compare responsibilities and growth.",
                    }
                ],
            )

    review = asyncio.run(
        generate_semantic_followups(
            CareerInference(),
            {
                "problem_statement": "Compare a remote product analyst role with my current hybrid role.",
                "desired_outcome": "Improve long-term career growth while preserving family budget.",
                "context": "Job-description details are not yet documented.",
            },
            [],
        )
    )

    assert review.available
    assert review.questions[0].category == "RESOURCES"
    assert review.questions[0].target_field == "resources"
    assert len(review.attachments) == 1
    assert review.attachments[0].necessity == "OPTIONAL"


def test_answer_reassessment_readiness_and_explicit_confirmation(
    understanding_client,
) -> None:
    client, factory = understanding_client
    headers = register(client, "understanding-flow@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem=(
            "We need to select an intervention for students before next term. "
            "The budget is limited and the deadline is soon."
        ),
    )
    path = f"/api/v1/decisions/{decision_id}/understanding"
    state = client.post(path, headers=headers).json()
    assert state["readiness_status"] == "NEEDS_INFORMATION"
    assert client.post(
        f"{path}/confirm",
        headers=headers,
        json={"expected_version": state["version"], "confirm": True},
    ).status_code == 409

    original_version = state["version"]
    question = next(
        question for question in state["questions"]
        if question["question_key"] == "missing_objective"
    )
    answered = client.post(
        f"{path}/questions/{question['id']}/answer",
        headers=headers,
        json={
            "expected_version": state["version"],
            "value": answer_for(question),
        },
    )
    assert answered.status_code == 200
    state = answered.json()
    assert state["version"] == original_version + 1
    assert state["fields"]["objective"]["value"] == answer_for(question)

    saved_answer = client.post(
        f"{path}/questions/{question['id']}/answer",
        headers=headers,
        json={"expected_version": state["version"], "value": answer_for(question)},
    )
    assert saved_answer.status_code == 200
    assert saved_answer.json()["version"] == state["version"]
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(FollowUpAnswer)) == 1
        assert session.scalar(select(func.count()).select_from(UnderstandingRevision)) >= 2

    for _ in range(10):
        state = client.get(path, headers=headers).json()
        if state["readiness_status"] == "READY_FOR_REVIEW":
            break
        pending = [
            item for item in state["questions"]
            if item["status"] == "PENDING"
        ]
        if not pending:
            state = client.post(
                f"{path}/reassess",
                headers=headers,
                json={"expected_version": state["version"]},
            ).json()
            pending = [
                item for item in state["questions"]
                if item["status"] == "PENDING"
            ]
        if not pending:
            break
        candidate = pending[0]
        if not candidate["required"]:
            skipped = client.post(
                f"{path}/questions/{candidate['id']}/skip",
                headers=headers,
                json={"expected_version": state["version"]},
            )
            assert skipped.status_code == 200
            continue
        response = client.post(
            f"{path}/questions/{candidate['id']}/answer",
            headers=headers,
            json={
                "expected_version": state["version"],
                "value": answer_for(candidate),
            },
        )
        assert response.status_code == 200, response.text

    state = client.get(path, headers=headers).json()
    assert state["readiness_status"] == "READY_FOR_REVIEW", {
        "gaps": [
            (gap["gap_key"], gap["status"], gap["blocks_readiness"])
            for gap in state["gaps"]
        ],
        "questions": [
            (question["question_key"], question["status"], question["answer"])
            for question in state["questions"]
        ],
    }
    confirmed = client.post(
        f"{path}/confirm",
        headers=headers,
        json={"expected_version": state["version"], "confirm": True},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["readiness_status"] == "CONFIRMED"
    assert confirmed.json()["confirmed_at"] is not None
    assert client.get(f"{path}/readiness", headers=headers).json()["status"] == "CONFIRMED"


def test_context_updates_are_versioned_and_detect_contradictions(
    understanding_client,
) -> None:
    client, _ = understanding_client
    headers = register(client, "understanding-conflict@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem="Choose a school intervention for students.",
        outcome="Improve learning outcomes.",
        context="The school can support either option.",
        alternatives=["Tutoring", "Practice sessions"],
        constraints=[
            "Must use suppliers in Canada",
            "Must not use suppliers in Canada",
        ],
    )
    path = f"/api/v1/decisions/{decision_id}/understanding"
    state = client.post(path, headers=headers).json()
    conflict = next(
        gap for gap in state["gaps"]
        if gap["gap_key"] == "contradictory_constraints"
    )
    assert conflict["severity"] == "CRITICAL"
    assert state["readiness_status"] == "BLOCKED"

    changed = client.patch(
        f"{path}/context",
        headers=headers,
        json={
            "expected_version": state["version"],
            "constraints": ["Must use suppliers in Canada"],
        },
    )
    assert changed.status_code == 200
    assert changed.json()["readiness_status"] == "READY_FOR_REVIEW"
    conflict_question = next(
        question for question in state["questions"]
        if question["question_key"] == "contradictory_constraints"
    )
    assert client.post(
        f"{path}/questions/{conflict_question['id']}/answer",
        headers=headers,
        json={
            "expected_version": changed.json()["version"],
            "value": "A stale question must not alter corrected constraints.",
        },
    ).status_code == 409
    stale = client.patch(
        f"{path}/context",
        headers=headers,
        json={
            "expected_version": state["version"],
            "context": "A stale update must not overwrite newer context.",
        },
    )
    assert stale.status_code == 409
    assert client.post(
        f"{path}/confirm",
        headers=headers,
        json={"expected_version": changed.json()["version"], "confirm": False},
    ).status_code == 422


def test_question_answers_validate_declared_response_type(understanding_client) -> None:
    client, _ = understanding_client
    headers = register(client, "understanding-validation@example.com")
    decision_id = create_decision(
        client,
        headers,
        problem="Students need an appropriate intervention.",
    )
    path = f"/api/v1/decisions/{decision_id}/understanding"
    state = client.post(path, headers=headers).json()
    question = next(
        q for q in state["questions"]
        if q["expected_response_type"] == "LONG_TEXT"
    )
    invalid = client.post(
        f"{path}/questions/{question['id']}/answer",
        headers=headers,
        json={"expected_version": state["version"], "value": 42},
    )
    assert invalid.status_code == 409
    assert client.get(path, headers=headers).json()["version"] == state["version"]


def test_budget_and_deadline_questions_use_numeric_and_date_answers(
    understanding_client,
) -> None:
    client, _ = understanding_client
    headers = register(client, "understanding-typed@example.com")
    for problem, response_type, answer, expected_constraint in (
        (
            "Students need to choose an intervention with a limited budget.",
            "NUMBER",
            12500,
            "Budget limit: 12500",
        ),
        (
            "Students need to choose an intervention before the deadline.",
            "DATE",
            "2027-01-30",
            "Decision deadline: 2027-01-30",
        ),
    ):
        decision_id = create_decision(client, headers, problem=problem)
        path = f"/api/v1/decisions/{decision_id}/understanding"
        state = client.post(path, headers=headers).json()
        question = next(
            item for item in state["questions"]
            if item["question_key"] == "missing_constraints"
        )
        assert question["expected_response_type"] == response_type
        response = client.post(
            f"{path}/questions/{question['id']}/answer",
            headers=headers,
            json={"expected_version": state["version"], "value": answer},
        )
        assert response.status_code == 200
        assert response.json()["fields"]["constraints"]["value"] == [
            expected_constraint
        ]


def test_choice_answer_types_validate_only_declared_options() -> None:
    from types import SimpleNamespace

    from app.core.decision_exceptions import UnderstandingStateError
    from app.services.understanding import _validated_answer

    question = SimpleNamespace(
        expected_response_type="MULTIPLE_CHOICE",
        available_options=["Option A", "Option B"],
    )
    assert _validated_answer(question, ["Option B", "Option A"]) == [
        "Option B",
        "Option A",
    ]
    with pytest.raises(UnderstandingStateError):
        _validated_answer(question, ["Not an option"])
