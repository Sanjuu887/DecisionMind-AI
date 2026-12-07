from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.models.decision import Decision
from app.models.understanding import DecisionUnderstanding
from app.models.workflows import WorkflowRun, WorkflowTask
from app.services.decision_synthesis import synthesize_decision


def test_synthesis_uses_evidence_references_and_lower_risk_text() -> None:
    decision = Decision(
        id=uuid4(),
        user_id=uuid4(),
        title="Select a corridor",
        problem_statement="Which corridor should be selected?",
        desired_outcome="Choose the lower-risk corridor.",
        context="The corridors differ in cost and implementation risk.",
        alternatives=["Accept the North corridor", "Stay with the South corridor"],
        constraints=[],
        resources=[],
        assumptions=[],
        assumptions_acknowledged=False,
        known_evidence=[],
    )
    understanding = DecisionUnderstanding(
        decision_id=decision.id,
        version=1,
        readiness_status="CONFIRMED",
        structured_data={},
        user_overrides={},
        confirmed_at=datetime.now(timezone.utc),
    )
    now = datetime.now(timezone.utc)
    run = WorkflowRun(
        decision_id=decision.id,
        owner_id=decision.user_id,
        idempotency_key=uuid4(),
        status="COMPLETED",
        decision_snapshot={"document_ids": ["doc-1", "dataset-1"]},
        agent_team_specification={},
        execution_metadata={},
        created_at=now,
        updated_at=now,
    )
    evidence_task = WorkflowTask(
        workflow_run_id=uuid4(),
        agent_id="evidence-review",
        professional_role="Evidence Analyst",
        execution_priority=30,
        dependencies=[],
        agent_definition={
            "specification": {
                "required_capabilities": ["evidence_retrieval"],
            }
        },
        status="COMPLETED",
        output={
            "evidence": (
                '{"items":[{"document_id":"doc-1",'
                '"document_name":"corridor-evidence.txt",'
                '"chunk_id":"chunk-1",'
                '"text":"North corridor meets the stated risk objective and has a lower risk exposure.",'
                '"source":{"source":"txt","page":1}}]}'
            )
        },
        evidence_references=["document:doc-1"],
    )
    dataset_task = WorkflowTask(
        workflow_run_id=run.id,
        agent_id="dataset-review",
        professional_role="Dataset Analyst",
        execution_priority=40,
        dependencies=[],
        agent_definition={
            "specification": {
                "required_capabilities": ["dataset_analysis"],
            }
        },
        status="COMPLETED",
        output={
            "analysis": (
                '{"datasets":[{"document_id":"dataset-1",'
                '"document_name":"costs.csv","format":"csv","row_count":2,'
                '"column_count":2,"missing_values":0,"duplicate_rows":0,'
                '"warnings":[],"columns":[]}]}'
            )
        },
        evidence_references=["document:dataset-1"],
    )
    duplicate_evidence_task = WorkflowTask(
        workflow_run_id=run.id,
        agent_id="second-evidence-review",
        professional_role="Evidence Analyst",
        execution_priority=35,
        dependencies=[],
        agent_definition={
            "specification": {
                "required_capabilities": ["evidence_retrieval"],
            }
        },
        status="COMPLETED",
        output=evidence_task.output,
        evidence_references=["document:doc-1"],
    )
    verification_task = WorkflowTask(
        workflow_run_id=uuid4(),
        agent_id="independent-verifier",
        professional_role="Independent Verifier",
        execution_priority=50,
        dependencies=["evidence-review"],
        agent_definition={
            "specification": {
                "required_capabilities": ["verification"],
            }
        },
        status="COMPLETED",
        output={
            "verification": (
                '{"evidence_references_checked":1,'
                '"unsupported_conclusions":[],"inconsistencies":[],'
                '"objective_addressed":true,"constraint_addressed":true}'
            )
        },
    )

    payload, actions = synthesize_decision(
        decision,
        understanding,
        run,
        [
            evidence_task,
            duplicate_evidence_task,
            dataset_task,
            verification_task,
        ],
    )

    assert payload.status == "READY"
    assert payload.recommended_alternative == "Accept the North corridor"
    assert payload.evidence_and_sources
    assert payload.evidence_and_sources[0].source == {"source": "txt", "page": 1}
    assert payload.evidence_and_sources[0].document_name == "corridor-evidence.txt"
    assert payload.evidence_and_sources[0].chunk_id == "chunk-1"
    assert len(payload.evidence_and_sources) == 1
    assert payload.alternative_comparison[0].advantages
    assert payload.dataset_findings[0]["document_name"] == "costs.csv"
    assert actions

    evidence_task.evidence_references = ["document:unattached"]
    untrusted_payload, _ = synthesize_decision(
        decision,
        understanding,
        run,
        [evidence_task, dataset_task, verification_task],
    )
    assert untrusted_payload.evidence_and_sources == []
    assert untrusted_payload.recommended_alternative is None


def test_synthesis_does_not_recommend_without_independent_verification() -> None:
    decision = Decision(
        id=uuid4(),
        user_id=uuid4(),
        title="Select a corridor",
        problem_statement="Which corridor should be selected?",
        desired_outcome="Choose the lower-risk corridor.",
        context="Two corridor options are available.",
        alternatives=["North corridor", "South corridor"],
        constraints=[],
        resources=[],
        assumptions=[],
        assumptions_acknowledged=False,
        known_evidence=[],
    )
    understanding = DecisionUnderstanding(
        decision_id=decision.id,
        version=1,
        readiness_status="CONFIRMED",
        structured_data={},
        user_overrides={},
        confirmed_at=datetime.now(timezone.utc),
    )
    now = datetime.now(timezone.utc)
    run = WorkflowRun(
        decision_id=decision.id,
        owner_id=decision.user_id,
        idempotency_key=uuid4(),
        status="COMPLETED",
        decision_snapshot={},
        agent_team_specification={},
        execution_metadata={},
        created_at=now,
        updated_at=now,
    )
    evidence_task = WorkflowTask(
        workflow_run_id=run.id,
        agent_id="evidence-review",
        professional_role="Evidence Analyst",
        execution_priority=30,
        dependencies=[],
        agent_definition={
            "specification": {
                "required_capabilities": ["evidence_retrieval"],
            }
        },
        status="COMPLETED",
        output={
            "evidence": (
                '{"items":[{"text":"North corridor has lower implementation risk."}]}'
            )
        },
        evidence_references=["document:doc-1"],
    )
    dataset_task = WorkflowTask(
        workflow_run_id=run.id,
        agent_id="dataset-review",
        professional_role="Dataset Analyst",
        execution_priority=40,
        dependencies=[],
        agent_definition={
            "specification": {
                "required_capabilities": ["dataset_analysis"],
            }
        },
        status="COMPLETED",
        output={
            "analysis": (
                '{"datasets":[],"limitations":'
                '["No attached processed dataset is available."]}'
            )
        },
    )

    payload, _ = synthesize_decision(
        decision,
        understanding,
        run,
        [evidence_task, dataset_task],
    )

    assert payload.status == "PARTIAL"
    assert payload.recommended_alternative is None
    assert payload.trust_assessment["consistency_trust"] == "INSUFFICIENT"
    assert payload.trust_assessment["data_trust"] == "INSUFFICIENT"
    assert "no retrieved document text" in payload.executive_summary.lower()


def test_synthesis_surfaces_unverified_constraints_and_blocks_ready_status() -> None:
    decision = Decision(
        id=uuid4(),
        user_id=uuid4(),
        title="Compare two career roles",
        problem_statement="Which role should I accept?",
        desired_outcome=(
            "long-term career growth while preserving monthly family income "
            "needed for my budget"
        ),
        context="A synthetic income comparison is attached.",
        alternatives=["accept the remote role", "stay in my current role"],
        constraints=["preserve monthly family income needed for my budget"],
        resources=[],
        assumptions=[],
        assumptions_acknowledged=False,
        known_evidence=[],
    )
    understanding = DecisionUnderstanding(
        decision_id=decision.id,
        version=1,
        readiness_status="CONFIRMED",
        structured_data={},
        user_overrides={},
        confirmed_at=datetime.now(timezone.utc),
    )
    run = WorkflowRun(
        decision_id=decision.id,
        owner_id=decision.user_id,
        idempotency_key=uuid4(),
        status="COMPLETED",
        decision_snapshot={"document_ids": ["doc-1"]},
        agent_team_specification={},
        execution_metadata={},
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    evidence_task = WorkflowTask(
        workflow_run_id=run.id,
        agent_id="evidence-review",
        professional_role="Evidence Analyst",
        execution_priority=10,
        dependencies=[],
        agent_definition={
            "specification": {
                "required_capabilities": ["evidence_retrieval"],
            }
        },
        status="COMPLETED",
        output={
            "evidence": (
                '{"items":[{"document_id":"doc-1","document_name":"career.txt",'
                '"chunk_id":"chunk-1","text":"The remote role better supports '
                'long-term career growth. No claim is made about compensation, '
                'which still needs confirmation."}]}'
            )
        },
        evidence_references=["document:doc-1"],
    )
    verifier = WorkflowTask(
        workflow_run_id=run.id,
        agent_id="independent-verifier",
        professional_role="Independent Verifier",
        execution_priority=20,
        dependencies=["evidence-review"],
        agent_definition={
            "specification": {
                "required_capabilities": ["verification"],
            }
        },
        status="COMPLETED",
        output={
            "verification": (
                '{"evidence_references_checked":1,"unsupported_conclusions":[]'
                ',"inconsistencies":[],"objective_addressed":true,'
                '"constraint_addressed":false}'
            )
        },
    )

    payload, _ = synthesize_decision(
        decision,
        understanding,
        run,
        [evidence_task, verifier],
    )

    assert payload.status == "PARTIAL"
    assert payload.recommended_alternative is None
    assert any("preserve monthly family income" in item for item in payload.uncertainties)
    assert any(
        risk.get("title") == "Unverified constraint"
        for risk in payload.risks_and_limitations
    )


def test_decision_result_versions_action_plan_and_owner_isolation(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'decision-results.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="result-test-secret-at-least-32-characters",
    )
    previous = app.dependency_overrides.copy()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            password = "StrongPassword123!"
            registered = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Result Owner",
                    "email": "result-owner@example.com",
                    "password": password,
                    "confirm_password": password,
                },
            )
            other = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Result Other",
                    "email": "result-other@example.com",
                    "password": password,
                    "confirm_password": password,
                },
            )
            token = registered.json()["access_token"]
            other_token = other.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            created = client.post(
                "/api/v1/decisions",
                headers=headers,
                json={
                    "title": "Choose a corridor",
                    "problem_statement": "Which corridor should be selected?",
                    "desired_outcome": "Choose the lower-risk corridor.",
                    "context": "Two corridor options are available.",
                    "alternatives": ["North corridor", "South corridor"],
                },
            )
            assert created.status_code == 201
            decision_id = created.json()["id"]
            now = datetime.now(timezone.utc)
            with factory() as session:
                decision = session.get(Decision, UUID(decision_id))
                session.add(
                    DecisionUnderstanding(
                        decision_id=decision.id,
                        version=1,
                        readiness_status="CONFIRMED",
                        structured_data={"domain": "infrastructure"},
                        user_overrides={},
                        confirmed_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
                run = WorkflowRun(
                    decision_id=decision.id,
                    owner_id=decision.user_id,
                    idempotency_key=uuid4(),
                    status="COMPLETED",
                    decision_snapshot={"title": decision.title, "document_ids": []},
                    agent_team_specification={},
                    execution_metadata={"max_retries": 0, "max_concurrency": 1},
                    started_at=now,
                    completed_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(run)
                session.flush()
                session.add(
                    WorkflowTask(
                        workflow_run_id=run.id,
                        agent_id="evidence-review",
                        professional_role="Evidence Analyst",
                        execution_priority=30,
                        dependencies=[],
                        agent_definition={
                            "specification": {
                                "agent_id": "evidence-review",
                                "display_name": "Evidence Reviewer",
                                "professional_role": "Evidence Analyst",
                                "description": "Review evidence.",
                                "responsibility": "Review evidence.",
                                "objective": "Return evidence.",
                                "task_scope": ["Review evidence."],
                                "required_capabilities": ["evidence_retrieval"],
                                "input_contract": {
                                    "fields": [
                                        {"name": "decision_context", "type": "string", "description": "Context."},
                                        {"name": "dependency_results", "type": "string", "description": "Results."},
                                    ]
                                },
                                "output_contract": {
                                    "fields": [
                                        {"name": "evidence", "type": "string", "description": "Evidence."}
                                    ]
                                },
                            },
                            "resolved_capabilities": [],
                        },
                        status="COMPLETED",
                        output={"evidence": "North corridor is supported by the supplied evidence."},
                        evidence_references=["document:live-evidence"],
                        attempt_count=1,
                        retry_count=0,
                        started_at=now,
                        completed_at=now,
                    )
                )
                session.commit()
                run_id = run.id

            generated = client.post(
                f"/api/v1/decisions/{decision_id}/results",
                params={"workflow_run_id": str(run_id)},
                headers=headers,
            )
            assert generated.status_code == 200, generated.text
            result = generated.json()
            assert result["status"] in {"READY", "PARTIAL"}
            assert result["version"] == 1
            assert result["action_plan"]

            latest = client.get(
                f"/api/v1/decisions/{decision_id}/results/latest",
                headers=headers,
            )
            assert latest.status_code == 200
            assert latest.json()["id"] == result["id"]

            evidence = client.get(
                f"/api/v1/decisions/results/{result['id']}/evidence",
                headers=headers,
            )
            assert evidence.status_code == 200

            patch = client.patch(
                f"/api/v1/decisions/results/{result['id']}/action-plan",
                headers=headers,
                json={
                    "actions": [
                        {
                            "action_id": "edited-action",
                            "title": "Review evidence",
                            "description": "Review the source before implementation.",
                            "reason": "Evidence review is required.",
                            "priority": "HIGH",
                            "suggested_owner": None,
                            "dependencies": [],
                            "required_resources": ["Evidence access"],
                            "suggested_timeframe": "Estimated: before implementation",
                            "expected_deliverable": "Documented review",
                            "related_risk_or_evidence": "Document reference",
                        }
                    ]
                },
            )
            assert patch.status_code == 200
            assert patch.json()["action_plan"][0]["title"] == "Review evidence"

            regenerated = client.post(
                f"/api/v1/decisions/results/{result['id']}/regenerate",
                headers=headers,
            )
            assert regenerated.status_code == 200
            assert regenerated.json()["version"] == 2

            owner_isolation = client.get(
                f"/api/v1/decisions/{decision_id}/results/latest",
                headers={"Authorization": f"Bearer {other_token}"},
            )
            assert owner_isolation.status_code == 404
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        engine.dispose()
