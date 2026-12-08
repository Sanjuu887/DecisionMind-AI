import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.models.workflows import WorkflowRun, WorkflowTask
from app.core.workflow_exceptions import (
    CapabilityContractError,
    CapabilityNotConfiguredError,
    TransientCapabilityHandlerError,
)
from app.schemas.agents import (
    AgentSpecification,
    CapabilityDefinition,
    ContractField,
    DataContract,
    PermissionBoundaries,
    ResolvedAgentConfiguration,
    ResourceConstraints,
)
from app.services.capability_executor import (
    CapabilityExecutionContext,
    CapabilityExecutor,
    CapabilityHandlerRegistry,
    CapabilityHandlerResult,
    _matches_retrieved_url_evidence,
    validate_contract,
)
from app.services.capability_registry import WORKFLOW_USER_PERMISSION_GRANTS
from app.services.capability_registry import (
    CapabilityRegistry,
    build_default_capability_registry,
)
from app.schemas.tasks import GeneralTaskAnswer, GeneralTaskCitation
from app.schemas.tasks import CriticReview
from app.api.v1.routes.workflows import _deterministic_dataset_totals_answer
from app.services.workflow_orchestration import (
    _allowed_evidence_references,
    _claim_evidence_records,
    _collect_task_sources,
    _decode_synthesized_answer,
    _apply_explicit_information_limits,
    _guard_research_answer,
    WorkflowOrchestrator,
)
from app.services.analysis import analyze_uploaded_dataset


def contract(name: str, field_type: str = "string") -> DataContract:
    return DataContract(
        fields=[
            ContractField(
                name=name,
                type=field_type,
                description=f"Structured {name} field.",
            )
        ]
    )


def capability(
    *,
    input_schema: DataContract | None = None,
    output_schema: DataContract | None = None,
) -> CapabilityDefinition:
    return CapabilityDefinition(
        capability_id="bounded_analysis",
        name="Bounded analysis",
        description="A test-only, deterministic analysis handler.",
        category="analysis",
        input_schema=input_schema or contract("decision_context"),
        output_schema=output_schema or contract("findings"),
        permission_requirements=[],
        execution_restrictions=["Receives only the validated task payload."],
        availability_status="available",
        execution_status="implemented",
        version="1.0.0",
    )


def configuration(
    *,
    capabilities: list[str] | None = None,
) -> ResolvedAgentConfiguration:
    specification = AgentSpecification(
        agent_id="reviewer",
        display_name="Independent reviewer",
        professional_role="Independent Transit Accessibility Planner",
        description="Reviews a decision from a user-defined professional perspective.",
        responsibility="Assess the supplied decision context.",
        objective="Return a bounded structured finding.",
        task_scope=["Review the context supplied by the workflow."],
        required_capabilities=capabilities or ["bounded_analysis"],
        input_contract=contract("decision_context"),
        output_contract=contract("findings"),
    )
    return ResolvedAgentConfiguration(
        specification=specification,
        resolved_capabilities=[capability()],
    )


def context() -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=uuid4(),
        general_task_id=None,
        agent_id="reviewer",
        capability_id="",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({"document:known"}),
    )


def _critic_workflow(
    tmp_path,
    review: CriticReview,
    *,
    register_reasoning_handler: bool = True,
):
    engine = create_engine(f"sqlite:///{tmp_path / 'critic-workflow.db'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(engine)
    registry = build_default_capability_registry()

    def agent_definition(
        agent_id: str,
        capability_id: str,
        dependencies: list[str] | None = None,
    ) -> dict:
        capability_definition = registry.get(capability_id)
        specification = AgentSpecification(
            agent_id=agent_id,
            display_name=agent_id.replace("-", " ").title(),
            professional_role="Workflow Test Specialist",
            description="A persisted workflow test agent.",
            responsibility="Review the supplied workflow context.",
            objective="Return a bounded structured finding.",
            task_scope=["Use only the supplied workflow context."],
            required_capabilities=[capability_id],
            dependencies=dependencies or [],
            permission_boundaries=PermissionBoundaries(
                allowed_permissions=capability_definition.permission_requirements
            ),
            input_contract=capability_definition.input_schema,
            output_contract=capability_definition.output_schema,
        )
        return ResolvedAgentConfiguration(
            specification=specification,
            resolved_capabilities=[capability_definition],
        ).model_dump(mode="json")

    handler_registry = CapabilityHandlerRegistry()

    async def reasoning_handler(_payload, _context):
        return CapabilityHandlerResult({"reasoning": "{}"})

    if register_reasoning_handler:
        handler_registry.register("local_llm_reasoning", reasoning_handler)
    run_id = uuid4()
    with session_factory() as session:
        run = WorkflowRun(
            id=run_id,
            general_task_id=uuid4(),
            owner_id=uuid4(),
            idempotency_key=uuid4(),
            status="RUNNING",
            decision_snapshot={},
            agent_team_specification={},
            execution_metadata={},
        )
        session.add(run)
        session.flush()
        session.add_all(
            [
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="specialist-a",
                    professional_role="Task Specialist",
                    execution_priority=50,
                    dependencies=[],
                    agent_definition=agent_definition(
                        "specialist-a",
                        "local_llm_reasoning",
                    ),
                    status="COMPLETED",
                    output={"reasoning": '{"answer":"Initial specialist result"}'},
                    evidence_references=[],
                    attempt_count=1,
                ),
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="verification",
                    professional_role="Verification Specialist",
                    execution_priority=90,
                    dependencies=["specialist-a"],
                    agent_definition=agent_definition("verification", "verification"),
                    status="COMPLETED",
                    output={"verification": "{}"},
                    evidence_references=[],
                    attempt_count=1,
                ),
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="quality-critic",
                    professional_role="Critic Specialist",
                    execution_priority=95,
                    dependencies=["specialist-a", "verification"],
                    agent_definition=agent_definition("quality-critic", "critic_review"),
                    status="COMPLETED",
                    output={"critic_review": review.model_dump_json()},
                    evidence_references=[],
                    attempt_count=1,
                ),
            ]
        )
        session.commit()

        session.add(
            WorkflowTask(
                workflow_run_id=run.id,
                agent_id="result-synthesizer",
                professional_role="Meta-Agent",
                execution_priority=100,
                dependencies=[
                    "specialist-a",
                    "verification",
                    "quality-critic",
                ],
                agent_definition=agent_definition(
                    "result-synthesizer",
                    "local_llm_reasoning",
                    ["specialist-a", "verification", "quality-critic"],
                ),
                status="COMPLETED",
                output={"reasoning": "{}"},
                evidence_references=[],
                attempt_count=1,
            )
        )
        session.commit()

    orchestrator = WorkflowOrchestrator(session_factory, registry, handler_registry)
    return engine, session_factory, run_id, orchestrator


def test_critic_schedules_one_targeted_rerun_and_verification(tmp_path) -> None:
    review = CriticReview(
        quality_status="NEEDS_REVISION",
        summary="The specialist omitted the stated time constraint.",
        material_issues=["The time constraint was not addressed."],
        reanalysis_requests=[
            {
                "target_agent_id": "specialist-a",
                "issue": "Address the user's stated time constraint.",
            }
        ],
    )
    engine, session_factory, run_id, orchestrator = _critic_workflow(tmp_path, review)

    with session_factory() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks = session.scalars(
            select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
        ).all()
        orchestrator._schedule_critic_reanalysis(session, run, tasks)
        session.commit()

    with session_factory() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks_by_agent = {
            task.agent_id: task
            for task in session.scalars(
                select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
            ).all()
        }
        assert tasks_by_agent["specialist-a"].status == "PENDING"
        assert tasks_by_agent["verification"].status == "PENDING"
        assert tasks_by_agent["result-synthesizer"].status == "PENDING"
        assert tasks_by_agent["quality-critic"].status == "COMPLETED"
        assert run.execution_metadata["critic_reanalysis_round"] == 1
        assert run.execution_metadata["critic_feedback"]["specialist-a"][0]["issue"] == (
            "Address the user's stated time constraint."
        )
        orchestrator._schedule_critic_reanalysis(
            session,
            run,
            list(tasks_by_agent.values()),
        )
        assert tasks_by_agent["specialist-a"].status == "PENDING"

    engine.dispose()


@pytest.mark.parametrize(
    "review",
    [
        CriticReview(
            quality_status="ACCEPTED",
            summary="The work addresses the task within the available evidence.",
        ),
        CriticReview(
            quality_status="NEEDS_REVISION",
            summary="The reported target is not part of this completed workflow.",
            reanalysis_requests=[
                {
                    "target_agent_id": "unknown-agent",
                    "issue": "Recheck the missing output.",
                }
            ],
        ),
    ],
)
def test_critic_does_not_rerun_on_acceptance_or_invalid_target(
    tmp_path,
    review: CriticReview,
) -> None:
    engine, session_factory, run_id, orchestrator = _critic_workflow(tmp_path, review)

    with session_factory() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks = session.scalars(
            select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
        ).all()
        orchestrator._schedule_critic_reanalysis(session, run, tasks)
        session.commit()
        assert all(task.status == "COMPLETED" for task in tasks)
        assert "critic_reanalysis_round" not in run.execution_metadata
        assert run.execution_metadata["critic_reanalysis"]["status"] == (
            "REJECTED" if review.reanalysis_requests else "NOT_REQUESTED"
        )

    engine.dispose()


def test_critic_rejects_target_without_registered_capability_handler(tmp_path) -> None:
    review = CriticReview(
        quality_status="NEEDS_REVISION",
        summary="The specialist result needs a targeted correction.",
        reanalysis_requests=[
            {
                "target_agent_id": "specialist-a",
                "issue": "Address the missing time constraint.",
            }
        ],
    )
    engine, session_factory, run_id, orchestrator = _critic_workflow(
        tmp_path,
        review,
        register_reasoning_handler=False,
    )

    with session_factory() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks = session.scalars(
            select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
        ).all()
        orchestrator._schedule_critic_reanalysis(session, run, tasks)
        session.commit()

    with session_factory() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks_by_agent = {
            task.agent_id: task
            for task in session.scalars(
                select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
            ).all()
        }
        assert tasks_by_agent["specialist-a"].status == "COMPLETED"
        assert run.execution_metadata["critic_reanalysis"]["status"] == "REJECTED"
        assert run.execution_metadata["critic_reanalysis"]["requests"][0]["reason"] == (
            "target_capability_handler_is_unavailable"
        )
        assert "critic_reanalysis_round" not in run.execution_metadata

    engine.dispose()


def test_critic_rerun_reverifies_and_synthesizes_updated_output(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'critic-live-flow.db'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(engine)
    registry = build_default_capability_registry()
    handler_registry = CapabilityHandlerRegistry()
    review = CriticReview(
        quality_status="NEEDS_REVISION",
        summary="The original analysis omitted the two-week limit.",
        material_issues=["The stated deadline was not addressed."],
        reanalysis_requests=[
            {
                "target_agent_id": "specialist-a",
                "issue": "Address the user's two-week deadline.",
            }
        ],
    )
    specialist_attempts = 0
    verification_inputs: list[str] = []
    synthesis_inputs: list[str] = []

    async def reasoning_handler(payload, execution_context):
        nonlocal specialist_attempts
        if execution_context.agent_id == "specialist-a":
            specialist_attempts += 1
            if "critic_feedback" in json.loads(payload["decision_context"]):
                result = {"answer": "Run a two-week pilot before expanding."}
            else:
                result = {"answer": "Run a pilot before expanding."}
            return CapabilityHandlerResult(
                {"reasoning": json.dumps(result, sort_keys=True)}
            )
        dependencies = json.loads(payload["dependency_results"])
        specialist_result = next(
            item["output"]["reasoning"]
            for item in dependencies
            if item["agent_id"] == "specialist-a"
        )
        synthesis_inputs.append(specialist_result)
        return CapabilityHandlerResult(
            {"reasoning": json.dumps({"answer": specialist_result})}
        )

    async def verification_handler(payload, _execution_context):
        dependencies = json.loads(payload["dependency_results"])
        specialist_result = next(
            item["output"]["reasoning"]
            for item in dependencies
            if item["agent_id"] == "specialist-a"
        )
        verification_inputs.append(specialist_result)
        return CapabilityHandlerResult(
            {"verification": json.dumps({"checked": specialist_result})}
        )

    async def critic_handler(_payload, _execution_context):
        return CapabilityHandlerResult({"critic_review": review.model_dump_json()})

    handler_registry.register("local_llm_reasoning", reasoning_handler)
    handler_registry.register("verification", verification_handler)
    handler_registry.register("critic_review", critic_handler)
    orchestrator = WorkflowOrchestrator(
        session_factory,
        registry,
        handler_registry,
    )
    def agent_definition(
        agent_id: str,
        capability_id: str,
        dependencies: list[str],
    ) -> dict:
        capability_definition = registry.get(capability_id)
        specification = AgentSpecification(
            agent_id=agent_id,
            display_name=agent_id.replace("-", " ").title(),
            professional_role="Workflow Acceptance Specialist",
            description="A bounded specialist used by the controlled acceptance flow.",
            responsibility="Address the assigned task from its available context.",
            objective="Return a structured result and preserve uncertainty.",
            task_scope=["Use only the supplied workflow context."],
            required_capabilities=[capability_id],
            dependencies=dependencies,
            permission_boundaries=PermissionBoundaries(
                allowed_permissions=capability_definition.permission_requirements
            ),
            input_contract=capability_definition.input_schema,
            output_contract=capability_definition.output_schema,
        )
        return ResolvedAgentConfiguration(
            specification=specification,
            resolved_capabilities=[capability_definition],
        ).model_dump(mode="json")

    run_id = uuid4()
    with session_factory() as session:
        run = WorkflowRun(
            id=run_id,
            general_task_id=uuid4(),
            owner_id=uuid4(),
            idempotency_key=uuid4(),
            status="PENDING",
            decision_snapshot={"problem_statement": "Plan a pilot within two weeks."},
            agent_team_specification={},
            execution_metadata={},
        )
        session.add(run)
        session.flush()
        session.add_all(
            [
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="specialist-a",
                    professional_role="Task Specialist",
                    execution_priority=50,
                    dependencies=[],
                    agent_definition=agent_definition(
                        "specialist-a",
                        "local_llm_reasoning",
                        [],
                    ),
                    status="PENDING",
                    output=None,
                    evidence_references=[],
                ),
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="verification",
                    professional_role="Verification Specialist",
                    execution_priority=90,
                    dependencies=["specialist-a"],
                    agent_definition=agent_definition(
                        "verification",
                        "verification",
                        ["specialist-a"],
                    ),
                    status="PENDING",
                    output=None,
                    evidence_references=[],
                ),
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="quality-critic",
                    professional_role="Critic Specialist",
                    execution_priority=95,
                    dependencies=["specialist-a", "verification"],
                    agent_definition=agent_definition(
                        "quality-critic",
                        "critic_review",
                        ["specialist-a", "verification"],
                    ),
                    status="PENDING",
                    output=None,
                    evidence_references=[],
                ),
                WorkflowTask(
                    workflow_run_id=run.id,
                    agent_id="result-synthesizer",
                    professional_role="Meta-Agent",
                    execution_priority=100,
                    dependencies=[
                        "specialist-a",
                        "verification",
                        "quality-critic",
                    ],
                    agent_definition=agent_definition(
                        "result-synthesizer",
                        "local_llm_reasoning",
                        ["specialist-a", "verification", "quality-critic"],
                    ),
                    status="PENDING",
                    output=None,
                    evidence_references=[],
                ),
            ]
        )
        session.commit()

    asyncio.run(
        orchestrator._execute_graph(
            run_id,
            max_concurrency=2,
            granted_permissions=WORKFLOW_USER_PERMISSION_GRANTS,
        )
    )

    with session_factory() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks_by_agent = {
            task.agent_id: task
            for task in session.scalars(
                select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
            ).all()
        }
        metadata = run.execution_metadata["critic_reanalysis"]
        assert run.status == "COMPLETED"
        assert specialist_attempts == 2
        assert tasks_by_agent["specialist-a"].attempt_count == 2
        assert tasks_by_agent["verification"].attempt_count == 2
        assert tasks_by_agent["result-synthesizer"].status == "COMPLETED"
        assert metadata["status"] == "COMPLETED", metadata
        assert metadata["execution_status"] == "COMPLETED"
        assert metadata["post_reanalysis_verification"] == "COMPLETED"
        assert metadata["synthesis_uses_updated_output"] is True
        assert metadata["original_output"]["reasoning"] == (
            '{"answer": "Run a pilot before expanding."}'
        )
        assert verification_inputs[-1] == tasks_by_agent["specialist-a"].output[
            "reasoning"
        ]
        assert synthesis_inputs[-1] == tasks_by_agent["specialist-a"].output[
            "reasoning"
        ]
        assert "two-week pilot" in synthesis_inputs[-1]

    engine.dispose()


def test_contract_validation_rejects_wrong_types_extra_fields_and_oversize() -> None:
    with pytest.raises(CapabilityContractError, match="invalid type"):
        validate_contract(contract("count", "integer"), {"count": True}, 100, "input")
    with pytest.raises(CapabilityContractError, match="undeclared"):
        validate_contract(contract("value"), {"value": "ok", "extra": "no"}, 100, "input")
    with pytest.raises(CapabilityContractError, match="size limit"):
        validate_contract(contract("value"), {"value": "x" * 100}, 2, "input")
    with pytest.raises(ValidationError):
        ContractField(name="invalid-array", type="array", description="Missing item type.")


def test_executor_runs_only_registered_handlers_and_validates_evidence() -> None:
    registry = CapabilityRegistry([capability()])
    handlers = CapabilityHandlerRegistry()
    contexts: list[CapabilityExecutionContext] = []

    async def handler(payload, handler_context):
        assert payload == {"decision_context": "confirmed"}
        contexts.append(handler_context)
        return CapabilityHandlerResult(
            {"findings": "Reviewed."},
            ("document:known",),
        )

    handlers.register("bounded_analysis", handler)
    executor = CapabilityExecutor(registry, handlers)
    workflow_context = context()
    heartbeats: list[bool] = []

    result = asyncio.run(
        executor.execute_agent(
            configuration(),
            {"decision_context": "confirmed"},
            workflow_context,
            frozenset(),
            heartbeat=lambda: heartbeats.append(True),
        )
    )

    assert result.output == {"findings": "Reviewed."}
    assert result.evidence_references == ("document:known",)
    assert contexts[0].capability_id == "bounded_analysis"
    assert contexts[0].idempotency_key != workflow_context.idempotency_key
    assert heartbeats == [True]


def test_dataset_claims_keep_hash_formula_and_source_row_provenance() -> None:
    document_id = "11111111-1111-4111-8111-111111111111"
    dataset = analyze_uploaded_dataset(
        "sales.csv",
        b"product,units,revenue\nA,2,20\nB,1,15\nA,3,30\nB,3,45\n",
    ).model_payload()
    dataset.update(
        {
            "document_id": document_id,
            "source_sha256": "a" * 64,
        }
    )
    prompt = "Calculate total units and revenue for each product and overall."
    context_data = {
        "problem_statement": prompt,
        "task_intent": {"task_type": "DATA_ANALYSIS"},
    }
    dependencies = [
        {"output": {"analysis": json.dumps({"datasets": [dataset]})}}
    ]

    answer = _deterministic_dataset_totals_answer(context_data, dependencies)
    assert answer is not None
    task = SimpleNamespace(
        status="COMPLETED",
        output={"analysis": json.dumps({"datasets": [dataset]})},
        evidence_references=[f"document:{document_id}"],
    )

    sources = _collect_task_sources([task], prompt)
    records = _claim_evidence_records(answer, sources)
    supported_calculations = [
        record
        for record in records
        if record.claim.startswith(("product A", "product B", "Overall"))
    ]

    assert len(supported_calculations) == 3
    assert all(
        record.verification_status == "SINGLE_SOURCE"
        for record in supported_calculations
    )
    product_a = next(
        record for record in supported_calculations
        if record.claim.startswith("product A")
    )
    source = product_a.supporting_sources[0]
    assert source.source_id == f"document:{document_id}"
    assert source.source_type == "calculated_dataset"
    assert source.location["document_hash"] == "a" * 64
    assert source.location["formula"] == "SUM(column) WHERE product = A"
    assert source.location["row_ranges"] == "units=2,4 / revenue=2,4"


def test_dataset_correlation_answer_is_grounded_in_complete_case_rows() -> None:
    document_id = "22222222-2222-4222-8222-222222222222"
    dataset = analyze_uploaded_dataset(
        "sales.csv",
        (
            b"product,x,y,revenue\n"
            b"A,1,10,20\n"
            b"B,1000,,15\n"
            b"A,2,20,30\n"
            b"B,3,30,45\n"
            b"B,,40,50\n"
            b"A,4,40,40\n"
        ),
    ).model_payload()
    dataset.update(
        {
            "document_id": document_id,
            "source_sha256": "b" * 64,
        }
    )
    prompt = (
        "Compute totals for x, y, and revenue; revenue totals by product; "
        "Pearson correlation for x vs y using only rows where both values are "
        "present; report missing values and exact line numbers."
    )
    context_data = {
        "problem_statement": prompt,
        "task_intent": {"task_type": "DATA_ANALYSIS"},
    }
    dependencies = [
        {"output": {"analysis": json.dumps({"datasets": [dataset]})}}
    ]

    answer = _deterministic_dataset_totals_answer(context_data, dependencies)

    assert answer is not None
    assert "Overall — x: 1010, y: 140, revenue: 200." in answer.answer
    assert (
        "Pearson correlation (x vs y) = 1 "
        "(n=4, CSV lines 2,4-5,7)."
    ) in answer.answer
    assert "Missing numeric cells — x: 1, y: 1, revenue: 0." in answer.answer
    assert (
        "product A — x: 7, y: 70, revenue: 90 "
        "(CSV lines: x=2,4,7 / y=2,4,7 / revenue=2,4,7)."
    ) in answer.answer

    task = SimpleNamespace(
        status="COMPLETED",
        output={"analysis": json.dumps({"datasets": [dataset]})},
        evidence_references=[f"document:{document_id}"],
    )
    sources = _collect_task_sources([task], prompt)
    records = _claim_evidence_records(answer, sources)
    unsupported_claims = [
        record.claim
        for record in records
        if record.verification_status == "UNSUPPORTED"
    ]
    assert not unsupported_claims, unsupported_claims
    correlation_claim = next(
        record
        for record in records
        if record.claim.startswith("Pearson correlation (x vs y)")
    )
    missing_claim = next(
        record
        for record in records
        if record.claim.startswith("Missing numeric cells")
    )

    assert correlation_claim.verification_status == "SINGLE_SOURCE"
    source = correlation_claim.supporting_sources[0]
    assert source.source_type == "calculated_dataset"
    assert source.location["formula"] == (
        "Pearson correlation over complete paired numeric rows"
    )
    assert source.location["pair_count"] == 4
    assert source.location["row_ranges"] == "2,4-5,7"
    assert missing_claim.verification_status == "SINGLE_SOURCE"


def test_executor_rejects_unregistered_handler_and_unapproved_evidence() -> None:
    registry = CapabilityRegistry([capability()])
    missing_handler_executor = CapabilityExecutor(
        registry,
        CapabilityHandlerRegistry(),
    )
    with pytest.raises(CapabilityNotConfiguredError):
        asyncio.run(
            missing_handler_executor.execute_agent(
                configuration(),
                {"decision_context": "confirmed"},
                context(),
                frozenset(),
            )
        )
    handlers = CapabilityHandlerRegistry()

    async def handler(payload, handler_context):
        assert payload["decision_context"] == "confirmed"
        assert handler_context.agent_id == "reviewer"
        return CapabilityHandlerResult(
            {"findings": "A claim with a forged reference."},
            ("document:other-user",),
        )

    handlers.register("bounded_analysis", handler)
    executor = CapabilityExecutor(registry, handlers)
    with pytest.raises(CapabilityContractError, match="unapproved evidence"):
        asyncio.run(
            executor.execute_agent(
                configuration(),
                {"decision_context": "confirmed"},
                context(),
                frozenset(),
            )
        )


def test_synthesized_citations_must_match_retrieved_evidence() -> None:
    answer = GeneralTaskAnswer(
        answer="Retrieved evidence describes these findings.",
        citations=[
            GeneralTaskCitation(
                claim="A sourced finding.",
                reference="url:https://example.org/report",
            ),
            GeneralTaskCitation(
                claim="An unsupported source claim.",
                reference="url:https://unretrieved.example/report",
            ),
        ],
    )
    task = SimpleNamespace(
        agent_id="result-synthesizer",
        status="COMPLETED",
        output={"reasoning": answer.model_dump_json()},
        evidence_references=[],
    )
    evidence_task = SimpleNamespace(
        agent_id="evidence-gatherer",
        status="COMPLETED",
        output={
            "evidence": json.dumps(
                {
                    "items": [
                        {
                            "reference": "url:https://example.org/report",
                            "url": "https://example.org/report",
                            "title": "Retrieved report",
                            "text": "Retrieved excerpt.",
                        }
                    ]
                }
            )
        },
        evidence_references=["url:https://example.org/report"],
    )

    decoded = _decode_synthesized_answer(
        [task, evidence_task],
        "Research the supplied topic.",
    )

    assert decoded is not None
    assert [citation.reference for citation in decoded.citations] == [
        "url:https://example.org/report"
    ]
    assert any("were omitted" in item for item in decoded.limitations)


def test_research_answer_guard_withholds_unsupported_authority_claims() -> None:
    answer = GeneralTaskAnswer(
        answer="The city requires three permits and a $900 fee.",
        sections=[{"title": "Requirements", "content": "Three permits are required."}],
        citations=[
            GeneralTaskCitation(
                claim="A fee applies.",
                reference="url:https://example.org/permit-guide",
            )
        ],
    )

    guarded = _guard_research_answer(
        answer,
        "Find official government requirements for Portland food carts.",
        [
            {
                "url": "https://example.org/permit-guide",
                "source_type": "web",
            }
        ],
    )

    assert "could not verify" in guarded.answer
    assert guarded.sections == []
    assert guarded.citations == []
    assert any("No authoritative government source" in item for item in guarded.limitations)


def test_synthesis_respects_unavailable_and_undecided_information() -> None:
    answer = GeneralTaskAnswer(
        answer=(
            "The feasibility comparison cannot be completed without a budget or "
            "location specification, which are required for meaningful analysis. "
            "Both options require significant capital investment."
        ),
        sections=[
            {
                "title": "Feasibility",
                "content": "The comparison cannot be completed without a budget.",
            }
        ],
        next_steps=[
            "Provide a budget range for comparison.",
            "Select a specific neighborhood.",
            "Compare startup costs using clearly labeled ranges.",
        ],
    )

    guarded = _apply_explicit_information_limits(
        answer,
        {
            "information_states": [
                {
                    "topic": "budget",
                    "status": "CANNOT_PROVIDE",
                    "necessity": "OPTIONAL",
                    "detail": "I cannot provide a budget.",
                },
                {
                    "topic": "location",
                    "status": "NOT_DECIDED",
                    "necessity": "OPTIONAL",
                    "detail": "No neighborhood has been selected.",
                },
            ]
        },
    )

    assert "cannot be completed" not in guarded.answer
    assert "a broader analysis can continue" in guarded.answer
    assert "cannot be completed" not in guarded.sections[0].content
    assert guarded.next_steps == [
        "Compare startup costs using clearly labeled ranges."
    ]
    assert any("No budget value is assumed." == item for item in guarded.assumptions)
    assert any("I cannot provide a budget" in item for item in guarded.limitations)
    assert any("No neighborhood has been selected" in item for item in guarded.limitations)


def test_synthesis_does_not_close_a_genuinely_unknown_information_gap() -> None:
    answer = GeneralTaskAnswer(
        answer="The budget remains unknown.",
        next_steps=["Provide a budget range if it is available."],
    )

    guarded = _apply_explicit_information_limits(
        answer,
        {
            "information_states": [
                {
                    "topic": "budget",
                    "status": "UNKNOWN",
                    "necessity": "REQUIRED",
                }
            ]
        },
    )

    assert guarded.next_steps == ["Provide a budget range if it is available."]


def test_closed_unknown_comparison_replaces_unsupported_synthesis_without_evidence() -> None:
    answer = GeneralTaskAnswer(
        answer=(
            "A coffee shop has higher initial capital and staffing needs than a "
            "mobile cart. Select a neighborhood before proceeding."
        ),
        sections=[
            {
                "title": "Recommendation",
                "content": "The mobile cart offers reduced overhead.",
            }
        ],
        assumptions=["The mobile cart is cheaper to operate."],
        next_steps=["Select a neighborhood."],
    )

    guarded = _apply_explicit_information_limits(
        answer,
        {
            "task_type": "COMPARISON",
            "alternatives": ["coffee shop", "mobile coffee cart"],
            "information_states": [
                {
                    "topic": "budget",
                    "status": "CANNOT_PROVIDE",
                    "necessity": "OPTIONAL",
                },
                {
                    "topic": "location",
                    "status": "NOT_DECIDED",
                    "necessity": "OPTIONAL",
                },
            ],
        },
    )

    assert "No evidence-backed winner" in guarded.answer
    assert "coffee shop, mobile coffee cart" in guarded.answer
    assert len(guarded.sections) == 1
    assert "These are checks to perform, not findings" in guarded.sections[0].content
    assert "higher initial capital" not in guarded.answer
    assert "cheaper to operate" not in guarded.assumptions
    assert guarded.citations == []
    assert all("neighborhood" not in step.casefold() for step in guarded.next_steps)
    assert any("budget value is assumed" in item for item in guarded.assumptions)


def test_qualified_comparison_framework_is_not_added_when_sources_exist() -> None:
    answer = GeneralTaskAnswer(
        answer="The mobile cart has lower operating costs.",
    )

    guarded = _apply_explicit_information_limits(
        answer,
        {
            "task_type": "COMPARISON",
            "alternatives": ["coffee shop", "mobile coffee cart"],
            "information_states": [
                {"topic": "budget", "status": "CANNOT_PROVIDE"},
            ],
        },
        has_retrieved_evidence=True,
    )

    assert guarded.sections == []
    assert "No evidence-backed feasibility winner" not in guarded.answer


def test_research_answer_guard_withholds_unsupported_fee_classification() -> None:
    answer = GeneralTaskAnswer(
        answer="The license is likely a one-time plan review fee.",
        citations=[
            GeneralTaskCitation(
                claim="The license is a one-time plan review fee.",
                reference="url:https://multco.us/info/food-cart-requirements",
            )
        ],
    )

    guarded = _guard_research_answer(
        answer,
        "Research official government requirements and fees for food carts.",
        [
            {
                "reference": "url:https://multco.us/info/food-cart-requirements",
                "url": "https://multco.us/info/food-cart-requirements",
                "source_type": "web",
                "excerpt": (
                    "Food cart requirements from Multnomah County. "
                    "Food worker cards are required for all persons working in a food cart."
                ),
            }
        ],
    )

    assert "do not substantiate" in guarded.answer
    assert "one-time" not in guarded.answer
    assert guarded.citations == []


def test_claim_evidence_preserves_passage_and_pdf_page_location() -> None:
    answer = GeneralTaskAnswer(
        answer="Food worker cards are required for all food cart employees.",
        citations=[
            GeneralTaskCitation(
                claim="Food worker cards are required for all food cart employees.",
                reference="document:food-cart-guide",
            )
        ],
    )
    records = _claim_evidence_records(
        answer,
        [
            {
                "reference": "document:food-cart-guide",
                "title": "Food Cart Guide",
                "source_type": "document",
                "location": {"source": "pdf_page", "page": 4},
                "excerpt": "Food worker cards are required for all food cart employees.",
            }
        ],
    )

    assert records
    assert records[0].verification_status == "SINGLE_SOURCE"
    source = records[0].supporting_sources[0]
    assert source.source_id == "document:food-cart-guide"
    assert source.passage == "Food worker cards are required for all food cart employees."
    assert source.location["page"] == 4


def test_scholarly_claim_verification_uses_title_and_publication_date_metadata() -> None:
    title = "Urban green spaces and mental health: Findings from Uganda"
    excerpt = (
        "Our study suggests that urban green spaces may improve mental health "
        "among residents of rapidly urbanizing African low-income cities."
    )
    answer = GeneralTaskAnswer(
        answer=(
            f"A 2025 study titled {title} suggests urban green spaces may "
            "improve mental health among residents."
        )
    )
    source = {
        "reference": "url:https://openalex.org/W4410055545",
        "title": title,
        "publication_date": "2025",
        "source_type": "scholarly",
        "excerpt": excerpt,
    }
    records = _claim_evidence_records(answer, [source])
    guarded = _guard_research_answer(
        answer,
        "Research academic findings on urban green space and mental health.",
        [source],
    )

    assert records[0].verification_status == "PARTIALLY_SUPPORTED"
    assert records[0].supporting_sources[0].title == title
    assert records[0].supporting_sources[0].publication_date == "2025"
    assert records[0].supporting_sources[0].passage == excerpt
    assert "Partially supported" in guarded.answer
    assert guarded.citations == [
        GeneralTaskCitation(
            claim=answer.answer,
            reference="url:https://openalex.org/W4410055545",
        )
    ]


def test_github_file_provenance_reaches_saved_claim_evidence() -> None:
    document_id = "11111111-1111-4111-8111-111111111111"
    claim = "The repository documents its evidence workflow."
    workflow_task = SimpleNamespace(
        status="COMPLETED",
        output={
            "evidence": json.dumps(
                {
                    "items": [
                        {
                            "document_id": document_id,
                            "document_name": "acme/decision",
                            "text": claim,
                            "source": {
                                "source": "github_file",
                                "source_type": "github_repository",
                                "repository": "acme/decision",
                                "branch": "main",
                                "path": "README.md",
                                "url": "https://github.com/acme/decision",
                            },
                        }
                    ]
                }
            )
        },
        evidence_references=[f"document:{document_id}"],
    )

    sources = _collect_task_sources(
        [workflow_task],
        "Summarize acme/decision evidence.",
    )
    records = _claim_evidence_records(GeneralTaskAnswer(answer=claim), sources)

    assert len(records) == 1
    assert records[0].verification_status == "SINGLE_SOURCE"
    source = records[0].supporting_sources[0]
    assert source.source_id == f"document:{document_id}"
    assert source.source_type == "github_repository"
    assert source.location["source"] == "github_file"
    assert source.location["repository"] == "acme/decision"
    assert source.location["path"] == "README.md"
    assert source.location["url"] == "https://github.com/acme/decision"


def test_source_requiring_answer_is_withheld_when_no_passages_were_retrieved() -> None:
    answer = GeneralTaskAnswer(
        answer="The uploaded report recommends the mobile cart.",
        sections=[
            {
                "title": "Recommendation",
                "content": "The mobile cart offers better flexibility.",
            }
        ],
        citations=[
            GeneralTaskCitation(
                claim="The uploaded report recommends the mobile cart.",
                reference="document:stale",
            )
        ],
    )

    guarded = _guard_research_answer(
        answer,
        "Based on the uploaded report, compare the options.",
        [],
    )

    assert "No relevant source passages" in guarded.answer
    assert guarded.sections == []
    assert guarded.citations == []
    assert any("No retrieved source passages" in item for item in guarded.limitations)


def test_research_guard_keeps_supported_claims_and_labels_unsupported_claims() -> None:
    answer = GeneralTaskAnswer(
        answer=(
            "The pilot district is Cedar Point. "
            "Cedar Point had 100,000 residents in 2024."
        )
    )
    sources = [
        {
            "reference": "document:pilot",
            "title": "pilot.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 1},
            "excerpt": "Pilot district: Cedar Point. Approved grant amount: 18,420 dollars.",
        },
        {
            "reference": "document:timeline",
            "title": "pilot.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 2},
            "excerpt": "Maximum evaluation period: 14 weeks.",
        },
    ]

    guarded = _guard_research_answer(
        answer,
        "According to the uploaded PDF, state the pilot district and population.",
        sources,
    )

    assert "The pilot district is Cedar Point." in guarded.answer
    assert "Cedar Point had 100,000 residents in 2024." in guarded.answer
    assert "Unsupported or conflicting in the retrieved sources:" in guarded.answer
    assert guarded.citations == [
        GeneralTaskCitation(
            claim="The pilot district is Cedar Point.",
            reference="document:pilot",
        )
    ]
    assert [section.title for section in guarded.sections] == [
        "Supported evidence",
        "Unsupported or conflicting",
    ]


def test_exact_quoted_pdf_claim_requires_matching_page_provenance() -> None:
    quote = (
        "Problem → Task Decomposition → Specialized Agents → RAG / Evidence "
        "→ Analysis → Tool Execution → Verification → Final Recommendation"
    )
    excerpt = (
        "4. Existing Methodology\n"
        "Problem → Task Decomposition → Specialized Agents → RAG / Evidence "
        "→ Analysis → Tool\n"
        "Execution → Verification → Final Recommendation\n\n"
        "5. Advantages of Existing Approaches"
    )
    source = {
        "reference": "document:decisionmind-pdf",
        "title": "DecisionMindAI.pdf",
        "source_type": "document",
        "location": {"source": "pdf_page", "page": 3},
        "excerpt": excerpt,
    }

    supported = _claim_evidence_records(
        GeneralTaskAnswer(
            answer=(
                "The existing methodology sequence is explicitly stated on page 3 "
                f"of DecisionMindAI.pdf as: '{quote}'."
            )
        ),
        [source],
    )[0]
    wrong_page = _claim_evidence_records(
        GeneralTaskAnswer(
            answer=(
                "The existing methodology sequence is explicitly stated on page 4 "
                f"of DecisionMindAI.pdf as: '{quote}'."
            )
        ),
        [source],
    )[0]
    additional_claims = _claim_evidence_records(
        GeneralTaskAnswer(
            answer=(
                "The existing methodology sequence is explicitly stated on page 3 "
                f"of DecisionMindAI.pdf as: '{quote}'. "
                "The workflow guarantees a successful decision."
            )
        ),
        [source],
    )

    assert supported.verification_status == "SINGLE_SOURCE"
    assert supported.supporting_sources[0].location["page"] == 3
    assert wrong_page.verification_status == "UNSUPPORTED"
    assert additional_claims[0].verification_status == "SINGLE_SOURCE"
    assert additional_claims[1].verification_status == "UNSUPPORTED"


def test_verbatim_pdf_section_answer_is_bounded_to_requested_passage() -> None:
    source = {
        "reference": "document:pdf-document-id",
        "title": "DecisionMindAI.pdf",
        "source_type": "document",
        "location": {"source": "pdf_page", "page": 3},
        "excerpt": (
            "DecisionMind AI | 3\n"
            "4. Existing Methodology\n"
            "Problem → Task Decomposition → Specialized Agents → RAG / Evidence "
            "→ Analysis → Tool\n"
            "Execution → Verification → Final Recommendation\n"
            "5. Advantages of Existing Approaches\n"
            "Multiple perspectives can be used."
        ),
    }

    guarded = _guard_research_answer(
        GeneralTaskAnswer(
            answer=(
                "The document provides a broad description of its methodology, "
                "architecture, and trust mechanisms."
            )
        ),
        (
            "From the attached DecisionMindAI.pdf, quote verbatim only the text "
            "after '4. Existing Methodology' through 'Final Recommendation'. "
            "Give the PDF page number. Do not summarize or add any other facts."
        ),
        [source],
    )

    expected_quote = (
        "Problem → Task Decomposition → Specialized Agents → RAG / Evidence "
        "→ Analysis → Tool Execution → Verification → Final Recommendation"
    )
    assert guarded.answer == f'Page 3 reads: "{expected_quote}"'
    assert guarded.citations[0].claim == expected_quote
    records = _claim_evidence_records(guarded, [source])
    assert records
    assert all(record.verification_status == "SINGLE_SOURCE" for record in records)


def test_claim_evidence_rejects_currency_mismatch_and_surfaces_conflicts() -> None:
    answer = GeneralTaskAnswer(answer="The permit costs $900.")
    currency_mismatch = _claim_evidence_records(
        answer,
        [
            {
                "reference": "url:https://example.org/permit",
                "excerpt": "The permit costs 900.",
            }
        ],
    )
    assert currency_mismatch[0].verification_status == "UNSUPPORTED"

    numeric_conflict = _claim_evidence_records(
        answer,
        [
            {
                "reference": "url:https://example.org/permit",
                "title": "Permit page",
                "excerpt": "The permit costs $750.",
            }
        ],
    )
    assert numeric_conflict[0].verification_status == "CONFLICTING"
    assert numeric_conflict[0].conflicting_evidence == [
        "Permit page: The permit costs $750."
    ]

    conflict = _claim_evidence_records(
        answer,
        [
            {
                "reference": "url:https://example.org/permit",
                "title": "Permit page",
                "excerpt": "The permit costs $900.",
            },
            {
                "reference": "url:https://example.org/fee-update",
                "title": "Fee update",
                "excerpt": "The permit does not cost $900.",
            },
        ],
    )
    assert conflict[0].verification_status == "CONFLICTING"
    assert conflict[0].conflicting_evidence == [
        "Fee update: The permit does not cost $900."
    ]

    duplicated_source = _claim_evidence_records(
        answer,
        [
            {
                "reference": "url:https://example.org/permit",
                "title": "Permit page",
                "excerpt": "The permit costs $900.",
            },
            {
                "reference": "url:https://example.org/permit",
                "title": "Permit page, duplicate retrieval",
                "excerpt": "The permit costs $900.",
            },
        ],
    )
    assert duplicated_source[0].verification_status == "SINGLE_SOURCE"
    assert len(duplicated_source[0].supporting_sources) == 1

    guarded = _guard_research_answer(
        answer,
        "Research current permit fees.",
        [
            {
                "reference": "url:https://example.org/permit",
                "url": "https://example.org/permit",
                "excerpt": "The permit costs $900.",
            },
            {
                "reference": "url:https://example.org/fee-update",
                "url": "https://example.org/fee-update",
                "excerpt": "The permit does not cost $900.",
            },
        ],
    )
    assert "do not substantiate all factual claims" in guarded.answer
    assert guarded.citations == []


def test_pdf_page_citations_and_currency_words_match_source_provenance() -> None:
    source = {
        "reference": "document:pilot",
        "title": "pilot.pdf",
        "source_type": "pdf_page",
        "location": {"source": "pdf_page", "page": 1},
        "excerpt": (
            "Pilot district: Cedar Point. "
            "Approved grant amount: 18,420 dollars."
        ),
    }

    records = _claim_evidence_records(
        GeneralTaskAnswer(
            answer=(
                "Page 1: Pilot district is Cedar Point. "
                "Page 1: Approved grant amount is $18,420."
            )
        ),
        [source],
    )
    wrong_page = _claim_evidence_records(
        GeneralTaskAnswer(answer="Page 2: Pilot district is Cedar Point."),
        [source],
    )

    assert [record.verification_status for record in records] == [
        "SINGLE_SOURCE",
        "SINGLE_SOURCE",
    ]
    assert all(
        record.supporting_sources[0].location["page"] == 1
        for record in records
    )
    assert wrong_page[0].verification_status == "UNSUPPORTED"


def test_pdf_page_claim_paraphrases_and_spelled_out_percent_are_supported() -> None:
    sources = [
        {
            "reference": "document:pilot",
            "title": "pilot.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 1},
            "excerpt": "The support team has 12 agents.",
        },
        {
            "reference": "document:pilot",
            "title": "pilot.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 2},
            "excerpt": (
                "The pilot lasts 14 days. Stop the pilot if the resolution "
                "rate falls below 82 percent."
            ),
        },
    ]

    records = _claim_evidence_records(
        GeneralTaskAnswer(
            answer=(
                "The support team size is 12 agents (page 1). "
                "The pilot duration is 14 days (page 2). "
                "The resolution rate falls below 82% (page 2)."
            )
        ),
        sources,
    )
    unsupported = _claim_evidence_records(
        GeneralTaskAnswer(answer="The resolution rate falls below 83% (page 2)."),
        sources,
    )

    assert [record.verification_status for record in records] == [
        "SINGLE_SOURCE",
        "SINGLE_SOURCE",
        "SINGLE_SOURCE",
    ]
    assert [record.supporting_sources[0].location["page"] for record in records] == [
        1,
        2,
        2,
    ]
    assert unsupported[0].verification_status == "CONFLICTING"


def test_combined_page_claim_sentence_is_split_without_losing_page_provenance() -> None:
    sources = [
        {
            "reference": "document:phoenix",
            "title": "project-phoenix.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 1},
            "excerpt": (
                "Project Phoenix page one. The pilot begins on 12 January 2027 "
                "and has a support team of 12 agents."
            ),
        },
        {
            "reference": "document:phoenix",
            "title": "project-phoenix.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 2},
            "excerpt": (
                "Project Phoenix page two. The pilot lasts 14 days. Stop the "
                "pilot if the resolution rate falls below 82 percent."
            ),
        },
    ]

    records = _claim_evidence_records(
        GeneralTaskAnswer(
            answer=(
                "The pilot start date is 12 January 2027 (page 1), "
                "support team size is 12 agents (page 1), "
                "pilot duration is 14 days (page 2), "
                "stop threshold is 82 percent (page 2)."
            )
        ),
        sources,
    )

    assert [record.verification_status for record in records] == [
        "SINGLE_SOURCE",
        "SINGLE_SOURCE",
        "SINGLE_SOURCE",
        "SINGLE_SOURCE",
    ]
    assert [record.supporting_sources[0].location["page"] for record in records] == [
        1,
        1,
        2,
        2,
    ]


def test_pdf_fact_answer_uses_exact_page_values() -> None:
    sources = [
        {
            "reference": "document:phoenix",
            "title": "project-phoenix.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 1},
            "excerpt": (
                "Project Phoenix page one. The pilot begins on 12 January 2027 "
                "and has a support team of 12 agents."
            ),
        },
        {
            "reference": "document:phoenix",
            "title": "project-phoenix.pdf",
            "source_type": "pdf_page",
            "location": {"source": "pdf_page", "page": 2},
            "excerpt": (
                "Project Phoenix page two. The pilot lasts 14 days. Stop the "
                "pilot if the resolution rate falls below 82 percent."
            ),
        },
    ]

    guarded = _guard_research_answer(
        GeneralTaskAnswer(answer="No grounded answer was produced."),
        (
            "Using the attached PDF, state the start date and team size from "
            "page 1, and the duration and stop threshold from page 2."
        ),
        sources,
    )

    assert "12 January 2027" in guarded.answer
    assert "12 agents" in guarded.answer
    assert "14 days" in guarded.answer
    assert "82 percent" in guarded.answer
    assert [citation.reference for citation in guarded.citations] == [
        "document:phoenix",
        "document:phoenix",
        "document:phoenix",
        "document:phoenix",
    ]
    assert all("(page " in citation.claim for citation in guarded.citations)


def test_unsupported_numeric_recommendation_is_not_verified() -> None:
    answer = GeneralTaskAnswer(
        answer="Choose the mobile cart because rent is $500 per month."
    )
    records = _claim_evidence_records(
        answer,
        [
            {
                "reference": "url:https://example.org/cart",
                "excerpt": "A mobile cart costs $500.",
            }
        ],
    )

    assert records[0].verification_status == "UNSUPPORTED"


def test_research_answer_guard_requires_an_eligible_scholarly_source() -> None:
    guarded = _guard_research_answer(
        GeneralTaskAnswer(
            answer="The intervention improves outcomes.",
            citations=[
                GeneralTaskCitation(
                    claim="Outcomes improve.",
                    reference="url:https://example.org/dissertation",
                )
            ],
        ),
        "Compare outcomes using peer-reviewed research.",
        [{"url": "https://example.org/dissertation", "source_type": "web"}],
    )

    assert "did not return an eligible published journal article" in guarded.answer
    assert guarded.citations == []

    with_article = _guard_research_answer(
        GeneralTaskAnswer(answer="A journal record provides supporting context."),
        "Compare outcomes using peer-reviewed research.",
        [
            {
                "url": "https://openalex.org/W123",
                "source_type": "scholarly",
            }
        ],
    )
    assert "peer-review status" in with_article.answer
    assert with_article.citations == []
    assert any(
        "not independent proof of peer review" in item
        for item in with_article.limitations
    )


def test_public_source_reference_requires_a_matching_retrieved_excerpt() -> None:
    reference = "url:https://example.org/report"
    output = {
        "evidence": json.dumps(
            {
                "items": [
                    {
                        "reference": reference,
                        "url": "https://example.org/report",
                        "text": "Retrieved excerpt.",
                    }
                ]
            }
        )
    }

    assert _matches_retrieved_url_evidence(output, reference)
    assert not _matches_retrieved_url_evidence(output, "url:https://evil.example/")
    assert not _matches_retrieved_url_evidence(
        {
            "evidence": json.dumps(
                {
                    "items": [
                        {
                            "reference": reference,
                            "url": "https://example.org/other",
                            "text": "Retrieved excerpt.",
                        }
                    ]
                }
            )
        },
        reference,
    )


def test_workflow_allows_verified_public_references_from_completed_dependencies() -> None:
    valid_url = "https://multco.us/health/food-carts"
    allowed = _allowed_evidence_references(
        ["document-owned"],
        [
            SimpleNamespace(
                status="COMPLETED",
                evidence_references=[
                    f"url:{valid_url}",
                    "document:dependency-document",
                    "url:javascript:alert(1)",
                ],
            ),
            SimpleNamespace(
                status="RUNNING",
                evidence_references=["url:https://example.org/not-completed"],
            ),
        ],
    )

    assert allowed == frozenset(
        {
            "document:document-owned",
            f"url:{valid_url}",
            "document:dependency-document",
        }
    )


def test_executor_enforces_capability_timeout() -> None:
    registry = CapabilityRegistry([capability()])
    handlers = CapabilityHandlerRegistry()

    async def slow_handler(payload, handler_context):
        assert payload["decision_context"] == "confirmed"
        assert handler_context.agent_id == "reviewer"
        await asyncio.sleep(1.1)
        return CapabilityHandlerResult({"findings": "Too late."})

    handlers.register("bounded_analysis", slow_handler)
    executor = CapabilityExecutor(registry, handlers)
    resolved = configuration()
    constrained_specification = resolved.specification.model_copy(
        update={
            "resource_constraints": ResourceConstraints(
                timeout_seconds=1,
                max_input_tokens=8192,
                max_output_tokens=2048,
            )
        }
    )
    constrained_configuration = ResolvedAgentConfiguration(
        specification=constrained_specification,
        resolved_capabilities=resolved.resolved_capabilities,
    )

    with pytest.raises(TransientCapabilityHandlerError, match="timed out"):
        asyncio.run(
            executor.execute_agent(
                constrained_configuration,
                {"decision_context": "confirmed"},
                context(),
                frozenset(),
            )
        )


def test_decision_payload_is_serializable_without_executing_agent_input() -> None:
    value = {"decision_context": json.dumps({"title": "Plan"}, separators=(",", ":"))}
    validate_contract(contract("decision_context"), value, 100, "input")
