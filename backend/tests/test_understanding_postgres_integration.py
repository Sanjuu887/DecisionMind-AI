import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.routes.intelligence import get_inference_service
from app.core.config import Settings
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.models.auth import User
from app.models.decision import Decision
from app.models.understanding import (
    DecisionUnderstanding,
    FollowUpAnswer,
    FollowUpQuestion,
    InformationGap,
    UnderstandingRevision,
)


class EmptySemanticInference:
    async def generate_structured(self, prompt, response_model):
        return response_model(questions=[])


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL is not configured",
)
def test_understanding_answers_persist_in_postgres() -> None:
    database_url = os.environ["TEST_DATABASE_URL"]
    engine = create_engine(database_url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url=database_url,
        jwt_secret="live-understanding-integration-secret",
    )
    previous_overrides = app.dependency_overrides.copy()
    created_user_ids: set[UUID] = set()
    created_decision_ids: set[UUID] = set()
    marker = uuid4().hex

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_inference_service] = EmptySemanticInference
    try:
        with TestClient(app) as client:
            def register(label: str) -> tuple[UUID, dict[str, str]]:
                password = f"{uuid4().hex}Aa!"
                registered = client.post(
                    "/api/v1/auth/register",
                    json={
                        "full_name": f"Temporary Understanding Integration {label}",
                        "email": f"decisionmind-understanding-{marker}-{label}@example.invalid",
                        "password": password,
                        "confirm_password": password,
                    },
                )
                assert registered.status_code == 201
                user_id = UUID(registered.json()["user"]["id"])
                created_user_ids.add(user_id)
                return user_id, {
                    "Authorization": f"Bearer {registered.json()['access_token']}"
                }

            user_id, headers = register("a")
            _, other_headers = register("b")
            decision = client.post(
                "/api/v1/decisions",
                headers=headers,
                json={
                    "title": f"Live understanding {marker}",
                    "problem_statement": (
                        "Students with a mental health treatment issue need a choice "
                        "between tutoring and practice sessions."
                    ),
                    "desired_outcome": None,
                    "context": None,
                    "alternatives": ["Tutoring", "Practice sessions"],
                    "constraints": [],
                    "resources": [],
                    "assumptions": [],
                    "assumptions_acknowledged": False,
                    "known_evidence": [],
                    "domain_override": "Healthcare",
                },
            )
            assert decision.status_code == 201
            decision_id = UUID(decision.json()["id"])
            created_decision_ids.add(decision_id)

            path = f"/api/v1/decisions/{decision_id}/understanding"
            started = client.post(path, headers=headers)
            assert started.status_code == 200
            state = started.json()
            assert state["fields"]["detected_domain"]["value"] == "HEALTHCARE"
            assert state["fields"]["domain_override"]["value"] == "Healthcare"
            question = next(
                item
                for item in state["questions"]
                if item["question_key"] == "missing_objective"
            )

            other_state_path = (
                f"/api/v1/decisions/{decision_id}/understanding"
            )
            assert client.get(other_state_path, headers=other_headers).status_code == 404
            assert client.get(
                f"{other_state_path}/gaps", headers=other_headers
            ).status_code == 404
            assert client.get(
                f"{other_state_path}/questions", headers=other_headers
            ).status_code == 404
            assert client.post(
                f"{other_state_path}/questions/{question['id']}/answer",
                headers=other_headers,
                json={"expected_version": state["version"], "value": "unauthorized"},
            ).status_code == 404
            assert client.patch(
                f"{other_state_path}/context",
                headers=other_headers,
                json={
                    "expected_version": state["version"],
                    "context": "Unauthorized context update",
                },
            ).status_code == 404
            assert client.post(
                f"{other_state_path}/reassess",
                headers=other_headers,
                json={"expected_version": state["version"]},
            ).status_code == 404
            assert client.post(
                f"{other_state_path}/confirm",
                headers=other_headers,
                json={"expected_version": state["version"], "confirm": True},
            ).status_code == 404

            answered = client.post(
                f"{path}/questions/{question['id']}/answer",
                headers=headers,
                json={
                    "expected_version": state["version"],
                    "value": "Improve student learning by the end of term.",
                },
            )
            assert answered.status_code == 200
            assert answered.json()["fields"]["objective"]["value"] == (
                "Improve student learning by the end of term."
            )
            state = answered.json()
            optional_question = next(
                item
                for item in state["questions"]
                if item["question_key"] == "missing_evidence"
            )
            skipped = client.post(
                f"{path}/questions/{optional_question['id']}/skip",
                headers=headers,
                json={"expected_version": state["version"]},
            )
            assert skipped.status_code == 200
            state = skipped.json()
            context_update = client.patch(
                f"{path}/context",
                headers=headers,
                json={
                    "expected_version": state["version"],
                    "context": "The school can provide two tutors for four weeks.",
                },
            )
            assert context_update.status_code == 200
            state = context_update.json()
            assert state["fields"]["relevant_context"]["value"] == (
                "The school can provide two tutors for four weeks."
            )
            assert state["readiness_status"] == "READY_FOR_REVIEW"
            reassessed = client.post(
                f"{path}/reassess",
                headers=headers,
                json={"expected_version": state["version"]},
            )
            assert reassessed.status_code == 200
            state = reassessed.json()
            assert state["readiness_status"] == "READY_FOR_REVIEW"
            confirmed = client.post(
                f"{path}/confirm",
                headers=headers,
                json={"expected_version": state["version"], "confirm": True},
            )
            assert confirmed.status_code == 200
            assert confirmed.json()["readiness_status"] == "CONFIRMED"
            reloaded = client.get(path, headers=headers)
            assert reloaded.status_code == 200
            assert reloaded.json()["readiness_status"] == "CONFIRMED"
            assert reloaded.json()["confirmed_at"] is not None

            with factory() as session:
                stored_decision = session.get(Decision, decision_id)
                assert stored_decision is not None
                assert stored_decision.user_id == user_id
                assert stored_decision.desired_outcome == (
                    "Improve student learning by the end of term."
                )
                assert stored_decision.context == (
                    "The school can provide two tutors for four weeks."
                )
                understanding = session.scalar(
                    select(DecisionUnderstanding).where(
                        DecisionUnderstanding.decision_id == decision_id
                    )
                )
                assert understanding is not None
                assert understanding.version == reloaded.json()["version"]
                assert understanding.readiness_status == "CONFIRMED"
                assert understanding.confirmed_at is not None
                assert (
                    understanding.structured_data["objective"]["value"]
                    == "Improve student learning by the end of term."
                )
                assert (
                    understanding.structured_data["detected_domain"]["provenance"]
                    == "SYSTEM_DETECTED"
                )
                assert session.scalar(
                    select(func.count())
                    .select_from(FollowUpAnswer)
                    .join(
                        FollowUpQuestion,
                        FollowUpQuestion.id == FollowUpAnswer.question_id,
                    )
                    .where(FollowUpQuestion.understanding_id == understanding.id)
                ) == 1
                assert session.scalar(
                    select(func.count())
                    .select_from(UnderstandingRevision)
                    .where(UnderstandingRevision.understanding_id == understanding.id)
                ) >= 6
                assert session.scalar(
                    select(func.count())
                    .select_from(InformationGap)
                    .where(InformationGap.understanding_id == understanding.id)
                ) >= 2
                assert session.scalar(
                    select(func.count())
                    .select_from(FollowUpQuestion)
                    .where(FollowUpQuestion.understanding_id == understanding.id)
                ) >= 2
                stored_answer = session.scalar(
                    select(FollowUpAnswer)
                    .join(
                        FollowUpQuestion,
                        FollowUpQuestion.id == FollowUpAnswer.question_id,
                    )
                    .where(
                        FollowUpQuestion.understanding_id == understanding.id,
                        FollowUpQuestion.question_key == "missing_objective",
                    )
                )
                assert stored_answer is not None
                assert stored_answer.answer_value == (
                    "Improve student learning by the end of term."
                )
    finally:
        try:
            with factory() as cleanup:
                for user_id in created_user_ids:
                    user = cleanup.get(User, user_id)
                    if user is not None:
                        cleanup.delete(user)
                cleanup.commit()
                assert not cleanup.scalars(
                    select(User.id).where(User.id.in_(created_user_ids))
                ).all()
                assert not cleanup.scalars(
                    select(Decision.id).where(Decision.id.in_(created_decision_ids))
                ).all()
                if created_decision_ids:
                    assert not cleanup.scalars(
                        select(DecisionUnderstanding.id).where(
                            DecisionUnderstanding.decision_id.in_(created_decision_ids)
                        )
                    ).all()
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous_overrides)
            engine.dispose()
