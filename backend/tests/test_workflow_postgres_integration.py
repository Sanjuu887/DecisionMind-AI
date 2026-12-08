import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.api.v1.routes.agent_factory import get_capability_registry
from app.api.v1.routes.workflows import get_capability_handler_registry
from app.core.config import Settings
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.models.auth import User
from app.models.documents import DecisionDocument, KnowledgeDocument
from app.models.understanding import DecisionUnderstanding
from app.models.workflows import WorkflowEvent, WorkflowRun, WorkflowTask
from app.schemas.agents import CapabilityDefinition, ContractField, DataContract
from app.services.capability_executor import (
    CapabilityHandlerRegistry,
    CapabilityHandlerResult,
)
from app.services.capability_registry import CapabilityRegistry


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL is not configured",
)
def test_workflow_history_persists_and_cleans_up_in_postgres() -> None:
    database_url = os.environ["TEST_DATABASE_URL"]
    engine = create_engine(database_url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url=database_url,
        jwt_secret="live-workflow-integration-secret-at-least-32",
    )
    previous_overrides = app.dependency_overrides.copy()
    created_user_ids: set[UUID] = set()
    created_run_ids: set[UUID] = set()
    created_document_ids: set[UUID] = set()
    marker = uuid4().hex
    evidence_document_id = uuid4()

    input_schema = DataContract(
        fields=[
            ContractField(
                name="decision_context",
                type="string",
                description="Serialized decision context.",
            ),
            ContractField(
                name="dependency_results",
                type="string",
                description="Serialized prerequisite results.",
            ),
        ]
    )
    output_schema = DataContract(
        fields=[
            ContractField(
                name="findings",
                type="string",
                description="Deterministic integration finding.",
            )
        ]
    )
    capability = CapabilityDefinition(
        capability_id="live_workflow_check",
        name="Live workflow verification",
        description="A bounded deterministic integration test capability.",
        category="analysis",
        input_schema=input_schema,
        output_schema=output_schema,
        permission_requirements=[],
        execution_restrictions=["Test-only handler; no external access."],
        availability_status="available",
        execution_status="implemented",
        version="1.0.0",
    )
    registry = CapabilityRegistry([capability])
    handlers = CapabilityHandlerRegistry()

    async def handler(payload, context):
        assert "decision_context" in payload
        return CapabilityHandlerResult(
            {"findings": f"Verified task {context.agent_id}."},
            (f"document:{evidence_document_id}",),
        )

    handlers.register("live_workflow_check", handler)

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_capability_registry] = lambda: registry
    app.dependency_overrides[get_capability_handler_registry] = lambda: handlers
    try:
        with TestClient(app) as client:
            password = f"{uuid4().hex}Aa!"
            registered = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Temporary Workflow Integration",
                    "email": f"workflow-integration-{marker}@example.invalid",
                    "password": password,
                    "confirm_password": password,
                },
            )
            assert registered.status_code == 201
            user_id = UUID(registered.json()["user"]["id"])
            created_user_ids.add(user_id)
            headers = {
                "Authorization": f"Bearer {registered.json()['access_token']}"
            }
            other_password = f"{uuid4().hex}Aa!"
            other_registered = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Temporary Workflow Integration Other",
                    "email": f"workflow-integration-other-{marker}@example.invalid",
                    "password": other_password,
                    "confirm_password": other_password,
                },
            )
            assert other_registered.status_code == 201
            created_user_ids.add(UUID(other_registered.json()["user"]["id"]))
            other_headers = {
                "Authorization": f"Bearer {other_registered.json()['access_token']}"
            }
            decision_response = client.post(
                "/api/v1/decisions",
                headers=headers,
                json={
                    "title": f"Live workflow integration {marker}",
                    "problem_statement": "Select an accessible transit corridor.",
                    "desired_outcome": "Improve access within the approved budget.",
                    "context": "Two corridor options are under review.",
                    "alternatives": ["Corridor North", "Corridor South"],
                },
            )
            assert decision_response.status_code == 201
            decision_id = UUID(decision_response.json()["id"])
            created_document_ids.add(evidence_document_id)
            now = datetime.now(timezone.utc)
            with factory() as session:
                session.add(
                    KnowledgeDocument(
                        id=evidence_document_id,
                        owner_id=user_id,
                        original_filename="workflow-evidence.txt",
                        storage_key=f"{evidence_document_id}.txt",
                        file_extension=".txt",
                        mime_type="text/plain",
                        file_size_bytes=1,
                        sha256="c" * 64,
                        category="DOCUMENT",
                        processing_status="READY",
                    )
                )
                session.flush()
                session.add(
                    DecisionDocument(
                        decision_id=decision_id,
                        knowledge_document_id=evidence_document_id,
                        owner_id=user_id,
                    )
                )
                session.add(
                    DecisionUnderstanding(
                        decision_id=decision_id,
                        version=1,
                        readiness_status="CONFIRMED",
                        structured_data={"domain": "transport"},
                        user_overrides={},
                        confirmed_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.commit()

            workflow = client.post(
                f"/api/v1/workflows/decisions/{decision_id}/runs",
                headers=headers,
                json={
                    "idempotency_key": str(uuid4()),
                    "team": {
                        "team_name": "Live integration team",
                        "agents": [
                            {
                                "agent_id": "transit-reviewer",
                                "display_name": "Transit reviewer",
                                "professional_role": "Public Transit Accessibility Planner",
                                "description": "Reviews the confirmed decision context.",
                                "responsibility": "Assess the supplied decision fields.",
                                "objective": "Return one bounded integration finding.",
                                "task_scope": ["Review only the supplied context."],
                                "required_capabilities": ["live_workflow_check"],
                                "input_contract": {
                                    "fields": [
                                        {
                                            "name": "decision_context",
                                            "type": "string",
                                            "description": "Serialized context.",
                                        },
                                        {
                                            "name": "dependency_results",
                                            "type": "string",
                                            "description": "Serialized prerequisites.",
                                        },
                                    ]
                                },
                                "output_contract": {
                                    "fields": [
                                        {
                                            "name": "findings",
                                            "type": "string",
                                            "description": "Bounded findings.",
                                        }
                                    ]
                                },
                                "dependencies": [],
                                "permission_boundaries": {
                                    "allowed_permissions": []
                                },
                            }
                        ],
                    },
                    "max_concurrency": 1,
                    "max_retries": 1,
                },
            )
            assert workflow.status_code == 201, workflow.text
            run_id = UUID(workflow.json()["id"])
            created_run_ids.add(run_id)

            reloaded = client.get(
                f"/api/v1/workflows/runs/{run_id}",
                headers=headers,
            )
            assert reloaded.status_code == 200
            assert reloaded.json()["status"] == "COMPLETED"
            assert client.get(
                f"/api/v1/workflows/runs/{run_id}",
                headers=other_headers,
            ).status_code == 404

            with factory() as fresh_session:
                persisted_run = fresh_session.scalar(
                    select(WorkflowRun).where(
                        WorkflowRun.id == run_id,
                        WorkflowRun.owner_id == user_id,
                    )
                )
                assert persisted_run is not None
                assert persisted_run.status == "COMPLETED"
                assert persisted_run.execution_metadata["workflow_schema_version"] == 1
                assert persisted_run.execution_metadata["request_fingerprint"]
                persisted_task = fresh_session.scalar(
                    select(WorkflowTask).where(
                        WorkflowTask.workflow_run_id == run_id,
                        WorkflowTask.agent_id == "transit-reviewer",
                    )
                )
                assert persisted_task is not None
                assert persisted_task.status == "COMPLETED"
                assert persisted_task.output == {
                    "findings": "Verified task transit-reviewer."
                }
                assert persisted_task.evidence_references == [
                    f"document:{evidence_document_id}"
                ]
                assert persisted_task.attempt_count == 1
                assert fresh_session.scalar(
                    select(func.count()).select_from(WorkflowEvent).where(
                        WorkflowEvent.workflow_run_id == run_id
                    )
                ) >= 5

    finally:
        try:
            with factory() as session:
                for run_id in created_run_ids:
                    run = session.get(WorkflowRun, run_id)
                    if run is not None:
                        session.delete(run)
                for document_id in created_document_ids:
                    document = session.get(KnowledgeDocument, document_id)
                    if document is not None:
                        session.delete(document)
                for user_id in created_user_ids:
                    user = session.get(User, user_id)
                    if user is not None:
                        session.delete(user)
                session.commit()
                for run_id in created_run_ids:
                    assert session.get(WorkflowRun, run_id) is None
                    assert session.scalar(
                        select(func.count()).select_from(WorkflowTask).where(
                            WorkflowTask.workflow_run_id == run_id
                        )
                    ) == 0
                    assert session.scalar(
                        select(func.count()).select_from(WorkflowEvent).where(
                            WorkflowEvent.workflow_run_id == run_id
                        )
                    ) == 0
                for user_id in created_user_ids:
                    assert session.get(User, user_id) is None
                for document_id in created_document_ids:
                    assert session.get(KnowledgeDocument, document_id) is None
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous_overrides)
            engine.dispose()
