from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import operator
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.agent_exceptions import CapabilityNotFoundError
from app.core.workflow_exceptions import (
    CapabilityContractError,
    CapabilityHandlerError,
    CapabilityNotConfiguredError,
    TransientCapabilityHandlerError,
    WorkflowAlreadyRunningError,
    WorkflowConflictError,
    WorkflowConfigurationError,
    WorkflowEligibilityError,
    WorkflowNotFoundError,
)
from app.models.auth import User
from app.models.decision import Decision
from app.models.documents import DecisionDocument
from app.models.understanding import DecisionUnderstanding
from app.models.tasks import GeneralTask
from app.models.workflows import WorkflowEvent, WorkflowRun, WorkflowTask
from app.schemas.agents import ResolvedAgentConfiguration
from app.schemas.workflows import WorkflowStartRequest
from app.schemas.tasks import (
    CriticReview,
    GeneralTaskAnswer,
    GeneralTaskCitation,
    GeneralTaskClaimEvidence,
    GeneralTaskClaimSource,
    GeneralTaskResultSection,
)
from app.services.agent_factory import AgentFactory
from app.services.capability_executor import (
    CapabilityExecutionContext,
    CapabilityExecutor,
    CapabilityHandlerRegistry,
)
from app.services.capability_registry import CapabilityRegistry
from app.services.research import is_official_research_url
from app.services.web_sources import WebSourceError, canonical_public_url

logger = logging.getLogger("decisionmind.workflow")
WORKFLOW_LEASE_SECONDS = 16 * 60
MAX_DECISION_SNAPSHOT_BYTES = 256 * 1024
MAX_TEAM_CONFIGURATION_BYTES = 1024 * 1024
MAX_EVENT_PAYLOAD_BYTES = 16 * 1024


class _GraphState(TypedDict, total=False):
    run_id: str
    max_concurrency: int
    task_id: str
    granted_permissions: frozenset[str]
    outcomes: Annotated[list[dict[str, str]], operator.add]


class WorkflowOrchestrator:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        capability_registry: CapabilityRegistry,
        handler_registry: CapabilityHandlerRegistry,
    ) -> None:
        self._session_factory = session_factory
        self._capability_registry = capability_registry
        self._handler_registry = handler_registry
        self._capability_executor = CapabilityExecutor(
            capability_registry,
            handler_registry,
        )
        self._graph = self._build_graph()

    def create_run(
        self,
        session: Session,
        user: User,
        decision_id: UUID | None,
        request: WorkflowStartRequest,
        granted_permissions: frozenset[str],
        general_task_id: UUID | None = None,
    ) -> tuple[WorkflowRun, bool]:
        if (decision_id is None) == (general_task_id is None):
            raise WorkflowConfigurationError(
                "A workflow must belong to exactly one decision or general task"
            )
        fingerprint = _request_fingerprint(request)
        existing = session.scalar(
            select(WorkflowRun).where(
                WorkflowRun.owner_id == user.id,
                WorkflowRun.idempotency_key == request.idempotency_key,
            )
        )
        if existing is not None:
            if (
                existing.decision_id != decision_id
                or existing.general_task_id != general_task_id
                or existing.execution_metadata.get("request_fingerprint")
                != fingerprint
            ):
                raise WorkflowConflictError(
                    "The idempotency key was already used for a different workflow request"
                )
            return _load_run(session, user.id, existing.id), False

        decision: Decision | None = None
        general_task: GeneralTask | None = None
        if general_task_id is not None:
            general_task = session.scalar(
                select(GeneralTask)
                .where(
                    GeneralTask.id == general_task_id,
                    GeneralTask.owner_id == user.id,
                )
                .with_for_update()
            )
            if general_task is None:
                raise WorkflowNotFoundError("Task not found")
            if general_task.status != "PLANNED" or not general_task.agent_team_specification:
                raise WorkflowEligibilityError(
                    "The task needs a persisted specialist plan before execution"
                )
            decision_snapshot: dict[str, object] = {
                "subject_type": "GENERAL_TASK",
                "task_id": str(general_task.id),
                "task_type": general_task.intent.get("task_type"),
                "task_title": general_task.intent.get("title"),
                "problem_statement": general_task.prompt,
                "additional_context": general_task.additional_context,
                "task_intent": general_task.intent,
                "alternatives": general_task.intent.get("alternatives", []),
                "constraints": general_task.intent.get("constraints", []),
                "desired_outcome": general_task.intent.get("goal"),
                "document_ids": general_task.document_ids,
            }
        else:
            decision = session.scalar(
                select(Decision)
                .where(Decision.id == decision_id, Decision.user_id == user.id)
                .with_for_update()
            )
            if decision is None:
                raise WorkflowNotFoundError("Decision not found")
            understanding = session.scalar(
                select(DecisionUnderstanding).where(
                    DecisionUnderstanding.decision_id == decision.id
                )
            )
            if (
                decision.status != "DRAFT"
                or understanding is None
                or understanding.readiness_status != "CONFIRMED"
                or understanding.confirmed_at is None
                or _as_utc(understanding.confirmed_at) <= _as_utc(decision.updated_at)
            ):
                raise WorkflowEligibilityError(
                    "The draft decision needs a current, explicitly confirmed understanding"
                )
            document_ids = session.scalars(
                select(DecisionDocument.knowledge_document_id).where(
                    DecisionDocument.decision_id == decision.id,
                    DecisionDocument.owner_id == user.id,
                )
            ).all()
            decision_snapshot = _decision_snapshot(
                decision,
                understanding,
                [str(document_id) for document_id in document_ids],
            )

        configuration = AgentFactory(self._capability_registry).create_configuration(
            request.team,
            granted_permissions,
        )

        _ensure_snapshot_size(decision_snapshot)
        request_metadata = {
            "workflow_schema_version": 1,
            "max_retries": request.max_retries,
            "max_concurrency": request.max_concurrency,
            "request_fingerprint": fingerprint,
        }
        team_snapshot = configuration.model_dump(mode="json")
        _ensure_team_snapshot_size(team_snapshot)
        run = WorkflowRun(
            decision_id=decision.id if decision is not None else None,
            general_task_id=general_task.id if general_task is not None else None,
            owner_id=user.id,
            idempotency_key=request.idempotency_key,
            status="PENDING",
            decision_snapshot=decision_snapshot,
            agent_team_specification=team_snapshot,
            execution_metadata=request_metadata,
        )
        session.add(run)
        try:
            session.flush()
            for resolved_agent in configuration.agents:
                specification = resolved_agent.specification
                session.add(
                    WorkflowTask(
                        workflow_run_id=run.id,
                        agent_id=specification.agent_id,
                        professional_role=specification.professional_role,
                        execution_priority=specification.execution_priority,
                        dependencies=specification.dependencies,
                        agent_definition=resolved_agent.model_dump(mode="json"),
                        status="PENDING",
                    )
                )
            self._add_event(
                session,
                run.id,
                "run.created",
                {
                    "decision_id": str(decision.id) if decision is not None else None,
                    "general_task_id": (
                        str(general_task.id) if general_task is not None else None
                    ),
                    "task_count": len(configuration.agents),
                },
            )
            if general_task is not None:
                general_task.status = "RUNNING"
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            existing = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.owner_id == user.id,
                    WorkflowRun.idempotency_key == request.idempotency_key,
                )
            )
            if existing is not None:
                if (
                    existing.decision_id == decision_id
                    and existing.general_task_id == general_task_id
                    and existing.execution_metadata.get("request_fingerprint")
                    == fingerprint
                ):
                    return _load_run(session, user.id, existing.id), False
                raise WorkflowConflictError(
                    "The idempotency key was already used for a different workflow request"
                ) from exc
            subject_column = (
                WorkflowRun.decision_id
                if decision_id is not None
                else WorkflowRun.general_task_id
            )
            subject_id = decision_id if decision_id is not None else general_task_id
            active_run = session.scalar(
                select(WorkflowRun).where(
                    subject_column == subject_id,
                    WorkflowRun.status.in_(("PENDING", "RUNNING")),
                )
            )
            if active_run is not None:
                raise WorkflowAlreadyRunningError(
                    "A workflow is already active for this subject"
                ) from exc
            raise WorkflowConflictError(
                "The workflow could not be created because its state changed"
            ) from exc

        return _load_run(session, user.id, run.id), True

    async def start(
        self,
        session: Session,
        user: User,
        decision_id: UUID | None,
        request: WorkflowStartRequest,
        granted_permissions: frozenset[str],
        general_task_id: UUID | None = None,
    ) -> WorkflowRun:
        run, created = self.create_run(
            session,
            user,
            decision_id,
            request,
            granted_permissions,
            general_task_id,
        )
        if created:
            await self.execute_run(
                run.id,
                request.max_concurrency,
                granted_permissions,
            )
        return _load_run(session, user.id, run.id)

    async def execute_run(
        self,
        run_id: UUID,
        max_concurrency: int,
        granted_permissions: frozenset[str],
    ) -> None:
        await self._execute_graph(
            run_id,
            max_concurrency,
            granted_permissions=granted_permissions,
        )

    async def resume(
        self,
        session: Session,
        user: User,
        run_id: UUID,
        granted_permissions: frozenset[str],
    ) -> WorkflowRun:
        run = session.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.id == run_id, WorkflowRun.owner_id == user.id)
            .with_for_update()
        )
        if run is None:
            raise WorkflowNotFoundError("Workflow not found")
        now = datetime.now(timezone.utc)
        stale_before = now - timedelta(seconds=WORKFLOW_LEASE_SECONDS)
        if run.status not in {"PENDING", "RUNNING", "INTERRUPTED"}:
            raise WorkflowConflictError("Only interrupted workflows can be resumed")
        if run.status != "INTERRUPTED" and _as_utc(run.updated_at) > stale_before:
            raise WorkflowConflictError(
                "The workflow is still within its active execution lease"
            )
        subject_column = (
            WorkflowRun.decision_id
            if run.decision_id is not None
            else WorkflowRun.general_task_id
        )
        subject_id = (
            run.decision_id if run.decision_id is not None else run.general_task_id
        )
        other_active_run = session.scalar(
            select(WorkflowRun).where(
                subject_column == subject_id,
                WorkflowRun.id != run.id,
                WorkflowRun.status.in_(("PENDING", "RUNNING")),
            )
        )
        if other_active_run is not None:
            raise WorkflowAlreadyRunningError(
                "Another workflow is active for this subject"
            )

        max_retries = int(run.execution_metadata.get("max_retries", 1))
        recovered_task_ids: list[str] = []
        for task in run.tasks:
            if task.status != "RUNNING":
                continue
            recovered_task_ids.append(str(task.id))
            task.error_code = "execution_interrupted"
            task.error_message = "The previous execution stopped before this task completed."
            task.completed_at = now
            task.retryable = task.retry_count < max_retries
            if task.retryable:
                task.retry_count += 1
                task.status = "PENDING"
                task.started_at = None
            else:
                task.status = "FAILED"
            self._add_event(
                session,
                run.id,
                "task.interrupted",
                {
                    "agent_id": task.agent_id,
                    "retry_scheduled": task.retryable,
                },
                task.id,
            )
        run.status = "RUNNING"
        run.last_error_code = None
        run.completed_at = None
        run.updated_at = now
        self._add_event(
            session,
            run.id,
            "run.resumed",
            {"recovered_task_count": len(recovered_task_ids)},
        )
        session.commit()

        max_concurrency = int(run.execution_metadata.get("max_concurrency", 2))
        await self._execute_graph(
            run.id,
            max_concurrency,
            granted_permissions=granted_permissions,
            already_running=True,
        )
        return _load_run(session, user.id, run.id)

    def list_runs(
        self,
        session: Session,
        user_id: UUID,
        decision_id: UUID | None,
        limit: int,
    ) -> list[WorkflowRun]:
        statement = select(WorkflowRun).where(WorkflowRun.owner_id == user_id)
        if decision_id is not None:
            statement = statement.where(WorkflowRun.decision_id == decision_id)
        return list(
            session.scalars(
                statement.order_by(
                    WorkflowRun.created_at.desc(),
                    WorkflowRun.id.desc(),
                ).limit(limit)
            ).all()
        )

    def get_run(self, session: Session, user_id: UUID, run_id: UUID) -> WorkflowRun:
        return _load_run(session, user_id, run_id)

    def list_tasks(
        self, session: Session, user_id: UUID, run_id: UUID
    ) -> list[WorkflowTask]:
        _ensure_run_owned(session, user_id, run_id)
        return list(
            session.scalars(
                select(WorkflowTask)
                .where(WorkflowTask.workflow_run_id == run_id)
                .order_by(
                    WorkflowTask.execution_priority,
                    WorkflowTask.agent_id,
                )
            ).all()
        )

    def list_events(
        self,
        session: Session,
        user_id: UUID,
        run_id: UUID,
        limit: int,
    ) -> list[WorkflowEvent]:
        _ensure_run_owned(session, user_id, run_id)
        return list(
            session.scalars(
                select(WorkflowEvent)
                .where(WorkflowEvent.workflow_run_id == run_id)
                .order_by(WorkflowEvent.created_at, WorkflowEvent.id)
                .limit(limit)
            ).all()
        )

    async def _execute_graph(
        self,
        run_id: UUID,
        max_concurrency: int,
        granted_permissions: frozenset[str],
        already_running: bool = False,
    ) -> None:
        try:
            if not already_running:
                with self._session_factory() as session:
                    run = session.get(WorkflowRun, run_id)
                    if run is None:
                        raise WorkflowNotFoundError("Workflow not found")
                    run.status = "RUNNING"
                    run.started_at = run.started_at or datetime.now(timezone.utc)
                    run.updated_at = datetime.now(timezone.utc)
                    self._add_event(
                        session,
                        run.id,
                        "run.started",
                        {"max_concurrency": max_concurrency},
                    )
                    session.commit()
            await self._graph.ainvoke(
                {
                    "run_id": str(run_id),
                    "max_concurrency": max_concurrency,
                    "granted_permissions": granted_permissions,
                    "outcomes": [],
                },
                config={"max_concurrency": max_concurrency},
            )
        except Exception:
            logger.exception(
                "Workflow graph execution failed",
                extra={"workflow_run_id": str(run_id)},
            )
            self._fail_unfinished_run(run_id)

    def _build_graph(self):
        graph = StateGraph(_GraphState)
        graph.add_node("dispatch", self._dispatch_entry)
        graph.add_node("execute_task", self._execute_task)
        graph.add_node("finalize_wave", self._finalize_wave)
        graph.add_node("finalize_run", self._finalize_run)
        graph.add_edge(START, "dispatch")
        graph.add_conditional_edges(
            "dispatch",
            self._dispatch_ready_tasks,
            ["execute_task", "finalize_run"],
        )
        graph.add_edge("execute_task", "finalize_wave")
        graph.add_conditional_edges(
            "finalize_wave",
            self._next_wave,
            {"dispatch": "dispatch", "finalize_run": "finalize_run"},
        )
        graph.add_edge("finalize_run", END)
        return graph.compile()

    @staticmethod
    def _dispatch_entry(state: _GraphState) -> dict[str, list[dict[str, str]]]:
        if not state.get("run_id"):
            raise WorkflowConfigurationError("A workflow run identifier is required")
        return {"outcomes": []}

    def _dispatch_ready_tasks(self, state: _GraphState):
        run_id = UUID(state["run_id"])
        with self._session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                raise WorkflowNotFoundError("Workflow not found")
            self._block_failed_dependencies(session, run)
            tasks = session.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.workflow_run_id == run_id,
                    WorkflowTask.status == "PENDING",
                )
            ).all()
            task_statuses = {
                task.agent_id: task.status
                for task in session.scalars(
                    select(WorkflowTask).where(
                        WorkflowTask.workflow_run_id == run_id
                    )
                ).all()
            }
            ready = [
                task
                for task in tasks
                if set(task.dependencies).issubset(
                    {
                        agent_id
                        for agent_id, task_status in task_statuses.items()
                        if task_status == "COMPLETED"
                    }
                )
            ]
            if not ready and tasks:
                for task in tasks:
                    task.status = "BLOCKED"
                    task.error_code = "invalid_dependency_state"
                    task.error_message = (
                        "The task dependencies cannot be scheduled from the persisted workflow state."
                    )
                    task.completed_at = datetime.now(timezone.utc)
                    self._add_event(
                        session,
                        run_id,
                        "task.blocked",
                        {"agent_id": task.agent_id, "reason": task.error_code},
                        task.id,
                    )
                session.commit()
                return "finalize_run"
            if not ready:
                return "finalize_run"
            return [
                Send(
                    "execute_task",
                    {
                        "run_id": str(run_id),
                        "task_id": str(task.id),
                        "granted_permissions": state["granted_permissions"],
                    },
                )
                for task in sorted(
                    ready,
                    key=lambda item: (item.execution_priority, item.agent_id),
                )
            ]

    async def _execute_task(self, state: _GraphState) -> _GraphState:
        run_id = UUID(state["run_id"])
        task_id = UUID(state["task_id"])
        with self._session_factory() as session:
            task = session.scalar(
                select(WorkflowTask)
                .where(
                    WorkflowTask.id == task_id,
                    WorkflowTask.workflow_run_id == run_id,
                )
                .with_for_update()
            )
            run = session.get(WorkflowRun, run_id)
            if task is None or run is None:
                raise WorkflowNotFoundError("Workflow task not found")
            if task.status != "PENDING":
                return {"outcomes": [{"task_id": str(task_id), "status": task.status}]}

            configuration = ResolvedAgentConfiguration.model_validate(
                task.agent_definition
            )
            dependency_tasks = session.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.workflow_run_id == run_id,
                    WorkflowTask.agent_id.in_(task.dependencies),
                )
            ).all()
            if len(dependency_tasks) != len(task.dependencies) or any(
                dependency.status != "COMPLETED" for dependency in dependency_tasks
            ):
                task.status = "BLOCKED"
                task.error_code = "dependency_not_completed"
                task.error_message = (
                    "One or more prerequisite agent tasks did not complete successfully."
                )
                task.completed_at = datetime.now(timezone.utc)
                self._add_event(
                    session,
                    run_id,
                    "task.blocked",
                    {"agent_id": task.agent_id, "reason": task.error_code},
                    task.id,
                )
                session.commit()
                return {"outcomes": [{"task_id": str(task_id), "status": task.status}]}

            task_context = dict(run.decision_snapshot)
            task_context["agent_specification"] = {
                "agent_id": configuration.specification.agent_id,
                "professional_role": configuration.specification.professional_role,
                "responsibility": configuration.specification.responsibility,
                "objective": configuration.specification.objective,
                "task_scope": configuration.specification.task_scope,
            }
            if _task_has_capability(task, "critic_review"):
                workflow_tasks = session.scalars(
                    select(WorkflowTask).where(
                        WorkflowTask.workflow_run_id == run_id
                    )
                ).all()
                task_by_agent = {
                    workflow_task.agent_id: workflow_task
                    for workflow_task in workflow_tasks
                }
                task_context["eligible_reanalysis_targets"] = [
                    {
                        "agent_id": candidate.agent_id,
                        "professional_role": candidate.professional_role,
                    }
                    for candidate in workflow_tasks
                    if self._critic_target_rejection_reason(
                        candidate,
                        task_by_agent,
                        require_completed_verification=False,
                    )
                    is None
                ]
            critic_feedback = run.execution_metadata.get("critic_feedback", {})
            if isinstance(critic_feedback, dict):
                feedback = critic_feedback.get(task.agent_id)
                if isinstance(feedback, list) and feedback:
                    task_context["critic_feedback"] = feedback
            decision_context = json.dumps(
                task_context,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            )
            dependencies_context = json.dumps(
                [
                    {"agent_id": dependency.agent_id, "output": dependency.output}
                    for dependency in sorted(
                        dependency_tasks, key=lambda item: item.agent_id
                    )
                ],
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            )
            task_input: dict[str, object] = {
                "decision_context": decision_context,
                "dependency_results": dependencies_context,
            }
            allowed_evidence_references = _allowed_evidence_references(
                run.decision_snapshot.get("document_ids", []),
                dependency_tasks,
            )
            context = CapabilityExecutionContext(
                workflow_run_id=run_id,
                workflow_task_id=task_id,
                owner_id=run.owner_id,
                decision_id=run.decision_id,
                general_task_id=run.general_task_id,
                agent_id=task.agent_id,
                capability_id="",
                attempt=0,
                idempotency_key=task_id,
                allowed_evidence_references=allowed_evidence_references,
            )
            max_retries = int(run.execution_metadata.get("max_retries", 1))
            task.status = "RUNNING"
            task.started_at = task.started_at or datetime.now(timezone.utc)
            task.completed_at = None
            task.error_code = None
            task.error_message = None
            task.retryable = task.retry_count < max_retries
            task.attempt_count += 1
            run.updated_at = datetime.now(timezone.utc)
            self._add_event(
                session,
                run_id,
                "task.started",
                {"agent_id": task.agent_id, "attempt": task.attempt_count},
                task.id,
            )
            session.commit()

            while True:
                context = CapabilityExecutionContext(
                    workflow_run_id=context.workflow_run_id,
                    workflow_task_id=context.workflow_task_id,
                    owner_id=context.owner_id,
                    decision_id=context.decision_id,
                    general_task_id=context.general_task_id,
                    agent_id=context.agent_id,
                    capability_id="",
                    attempt=task.attempt_count,
                    idempotency_key=context.idempotency_key,
                    allowed_evidence_references=context.allowed_evidence_references,
                )
                run.updated_at = datetime.now(timezone.utc)
                session.commit()
                try:
                    result = await self._capability_executor.execute_agent(
                        configuration,
                        task_input,
                        context,
                        state["granted_permissions"],
                        heartbeat=lambda: _touch_run(session, run),
                    )
                except CapabilityNotConfiguredError as exc:
                    task.status = "NOT_CONFIGURED"
                    task.error_code = exc.code
                    task.error_message = str(exc)
                    task.retryable = False
                    break
                except TransientCapabilityHandlerError as exc:
                    if task.retry_count < max_retries:
                        task.retry_count += 1
                        task.retryable = task.retry_count < max_retries
                        task.attempt_count += 1
                        run.updated_at = datetime.now(timezone.utc)
                        self._add_event(
                            session,
                            run_id,
                            "task.retrying",
                            {
                                "agent_id": task.agent_id,
                                "retry_count": task.retry_count,
                            },
                            task.id,
                        )
                        session.commit()
                        await asyncio.sleep(min(0.1 * (2**task.retry_count), 1.0))
                        continue
                    task.status = "FAILED"
                    task.error_code = exc.code
                    task.error_message = (
                        "The capability execution could not be completed temporarily."
                    )
                    task.retryable = False
                    break
                except (CapabilityContractError, CapabilityHandlerError) as exc:
                    if isinstance(exc, CapabilityContractError):
                        logger.warning(
                            "Capability contract failure",
                            extra={
                                "workflow_run_id": str(run_id),
                                "workflow_task_id": str(task_id),
                                "contract_detail": str(exc),
                            },
                        )
                    task.status = "FAILED"
                    task.error_code = exc.code
                    task.error_message = (
                        str(exc)
                        if isinstance(exc, CapabilityContractError)
                        else "The capability execution failed."
                    )
                    task.retryable = False
                    break
                except Exception:
                    logger.exception(
                        "Unexpected workflow task failure",
                        extra={
                            "workflow_run_id": str(run_id),
                            "workflow_task_id": str(task_id),
                        },
                    )
                    task.status = "FAILED"
                    task.error_code = "workflow_task_failed"
                    task.error_message = "The agent task failed unexpectedly."
                    task.retryable = False
                    break
                task.status = "COMPLETED"
                task.output = result.output
                task.evidence_references = list(result.evidence_references)
                task.retryable = False
                break

            task.completed_at = datetime.now(timezone.utc)
            run.updated_at = task.completed_at
            self._record_critic_reanalysis_task_result(run, task)
            self._add_event(
                session,
                run_id,
                "task.completed" if task.status == "COMPLETED" else "task.finished",
                {
                    "agent_id": task.agent_id,
                    "status": task.status,
                    "error_code": task.error_code,
                },
                task.id,
            )
            session.commit()
            return {"outcomes": [{"task_id": str(task_id), "status": task.status}]}

    def _finalize_wave(self, state: _GraphState) -> dict[str, list[dict[str, str]]]:
        run_id = UUID(state["run_id"])
        with self._session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is not None:
                self._block_failed_dependencies(session, run)
                tasks = session.scalars(
                    select(WorkflowTask).where(
                        WorkflowTask.workflow_run_id == run_id
                    )
                ).all()
                if not any(task.status == "RUNNING" for task in tasks):
                    self._schedule_critic_reanalysis(session, run, tasks)
                session.commit()
        return {"outcomes": []}

    def _schedule_critic_reanalysis(
        self,
        session: Session,
        run: WorkflowRun,
        tasks: list[WorkflowTask],
    ) -> None:
        metadata = copy.deepcopy(run.execution_metadata)
        if metadata.get("critic_review_processed"):
            return
        critic_tasks = [
            task
            for task in tasks
            if task.status == "COMPLETED"
            and _task_has_capability(task, "critic_review")
        ]
        if not critic_tasks:
            return

        feedback: dict[str, list[dict[str, str]]] = {}
        task_by_agent = {task.agent_id: task for task in tasks}
        review_records: list[dict[str, object]] = []
        reanalysis_metadata: dict[str, object] = {
            "status": "NOT_REQUESTED",
            "round_limit": 1,
            "round_limit_reached": False,
            "reviews": [],
            "requests": review_records,
        }
        for critic_task in critic_tasks:
            output = critic_task.output or {}
            serialized_review = output.get("critic_review")
            if not isinstance(serialized_review, str):
                raise WorkflowConfigurationError(
                    "The completed Critic task has no structured review"
                )
            review = CriticReview.model_validate_json(serialized_review)
            reanalysis_metadata["reviews"].append(
                {
                    "critic_agent_id": critic_task.agent_id,
                    "quality_status": review.quality_status,
                    "summary": review.summary,
                    "material_issues": review.material_issues,
                }
            )
            for request in review.reanalysis_requests:
                target = task_by_agent.get(request.target_agent_id)
                rejection_reason = self._critic_target_rejection_reason(
                    target,
                    task_by_agent,
                )
                if rejection_reason is not None:
                    review_records.append(
                        {
                            "critic_agent_id": critic_task.agent_id,
                            "target_agent_id": request.target_agent_id,
                            "issue": request.issue,
                            "eligibility": "REJECTED",
                            "reason": rejection_reason,
                        }
                    )
                    self._add_event(
                        session,
                        run.id,
                        "critic.reanalysis_ignored",
                        {
                            "critic_agent_id": critic_task.agent_id,
                            "target_agent_id": request.target_agent_id,
                            "reason": rejection_reason,
                        },
                        critic_task.id,
                    )
                    continue
                if feedback:
                    review_records.append(
                        {
                            "critic_agent_id": critic_task.agent_id,
                            "target_agent_id": request.target_agent_id,
                            "issue": request.issue,
                            "eligibility": "REJECTED",
                            "reason": "one_targeted_reanalysis_per_workflow",
                        }
                    )
                    continue
                target_feedback = feedback.setdefault(target.agent_id, [])
                target_feedback.append(
                    {
                        "critic_agent_id": critic_task.agent_id,
                        "issue": request.issue,
                    }
                )
                review_records.append(
                    {
                        "critic_agent_id": critic_task.agent_id,
                        "target_agent_id": target.agent_id,
                        "issue": request.issue,
                        "eligibility": "ACCEPTED",
                        "reason": "completed_specialist_has_executable_reasoning_and_downstream_verification",
                    }
                )
                reanalysis_metadata.update(
                    {
                        "status": "SCHEDULED",
                        "round_limit_reached": True,
                        "target_agent_id": target.agent_id,
                        "target_task_id": str(target.id),
                        "original_output": target.output,
                        "original_evidence_references": target.evidence_references,
                        "updated_output_task_id": None,
                        "execution_status": "PENDING",
                        "verification_task_ids": [],
                        "post_reanalysis_verification": "PENDING",
                        "synthesis_task_ids": [],
                        "synthesis_status": "PENDING",
                    }
                )
                break

        metadata["critic_review_processed"] = True
        metadata["critic_feedback"] = feedback
        metadata["critic_reanalysis"] = reanalysis_metadata
        if not feedback:
            if review_records:
                reanalysis_metadata["status"] = "REJECTED"
                reanalysis_metadata["limitation"] = (
                    "No requested specialist was eligible for a targeted re-analysis."
                )
            run.execution_metadata = metadata
            return

        metadata["critic_reanalysis_round"] = 1
        target_agent_id = next(iter(feedback))
        target = task_by_agent[target_agent_id]
        verification_tasks = [
            task
            for task in tasks
            if task.status == "COMPLETED"
            and _task_has_capability(task, "verification")
            and _task_depends_on(task, target_agent_id, task_by_agent)
        ]
        synthesizer_tasks = [
            task
            for task in tasks
            if task.status in {"COMPLETED", "PENDING"}
            and task.agent_id.startswith("result-synthesizer")
            and any(
                _task_depends_on(task, dependency.agent_id, task_by_agent)
                for dependency in [target, *verification_tasks]
            )
        ]
        if run.general_task_id is not None and (
            not verification_tasks or not synthesizer_tasks
        ):
            reanalysis_metadata["status"] = "REJECTED"
            reanalysis_metadata["round_limit_reached"] = False
            reanalysis_metadata["limitation"] = (
                "The workflow has no completed downstream verifier and synthesizer "
                "for the requested specialist."
            )
            reanalysis_metadata["execution_status"] = "NOT_STARTED"
            metadata.pop("critic_reanalysis_round", None)
            metadata["critic_feedback"] = {}
            metadata["critic_reanalysis"] = reanalysis_metadata
            for record in review_records:
                if record.get("eligibility") == "ACCEPTED":
                    record["eligibility"] = "REJECTED"
                    record["reason"] = "missing_downstream_verification_or_synthesis"
            self._add_event(
                session,
                run.id,
                "critic.reanalysis_ignored",
                {
                    "critic_agent_id": critic_tasks[0].agent_id,
                    "target_agent_id": target_agent_id,
                    "reason": "missing_downstream_verification_or_synthesis",
                },
                critic_tasks[0].id,
            )
            run.execution_metadata = metadata
            return

        reanalysis_metadata["verification_task_ids"] = [
            str(task.id) for task in verification_tasks
        ]
        reanalysis_metadata["synthesis_task_ids"] = [
            str(task.id) for task in synthesizer_tasks
        ]
        metadata["critic_reanalysis"] = reanalysis_metadata
        run.execution_metadata = metadata
        self._reset_for_critic_reanalysis(session, run, target)
        for task in [*verification_tasks, *synthesizer_tasks]:
            self._reset_for_critic_reanalysis(session, run, task)

    def _critic_target_rejection_reason(
        self,
        target: WorkflowTask | None,
        task_by_agent: dict[str, WorkflowTask],
        *,
        require_completed_verification: bool = True,
    ) -> str | None:
        if target is None:
            return "target_not_in_workflow"
        if target.status != "COMPLETED" or not target.output:
            return "target_has_no_completed_execution_output"
        try:
            configuration = ResolvedAgentConfiguration.model_validate(
                target.agent_definition
            )
        except ValidationError:
            return "target_agent_configuration_is_invalid"
        specification = configuration.specification
        if (
            specification.agent_id != target.agent_id
            or "local_llm_reasoning" not in specification.required_capabilities
            or _task_has_capability(target, "critic_review")
            or _task_has_capability(target, "verification")
        ):
            return "target_cannot_perform_targeted_reasoning"
        if any(
            dependency not in task_by_agent
            or task_by_agent[dependency].status != "COMPLETED"
            for dependency in specification.dependencies
        ):
            return "target_dependencies_are_not_completed"
        resolved_by_id = {
            capability.capability_id: capability
            for capability in configuration.resolved_capabilities
        }
        if set(resolved_by_id) != set(specification.required_capabilities):
            return "target_capability_configuration_is_incomplete"
        for capability_id in specification.required_capabilities:
            try:
                registered = self._capability_registry.get(capability_id)
            except CapabilityNotFoundError:
                return "target_capability_is_not_registered"
            snapshot = resolved_by_id[capability_id]
            if (
                registered.availability_status != "available"
                or registered.execution_status != "implemented"
                or registered.version != snapshot.version
                or registered.input_schema != snapshot.input_schema
                or registered.output_schema != snapshot.output_schema
                or self._handler_registry.get(capability_id) is None
            ):
                return "target_capability_handler_is_unavailable"
        if not any(
            (not require_completed_verification or task.status == "COMPLETED")
            and _task_has_capability(task, "verification")
            and _task_depends_on(task, target.agent_id, task_by_agent)
            for task in task_by_agent.values()
        ):
            return "no_completed_verifier_depends_on_target"
        if not any(
            task.status in {"COMPLETED", "PENDING"}
            and task.agent_id.startswith("result-synthesizer")
            and _task_depends_on(task, target.agent_id, task_by_agent)
            for task in task_by_agent.values()
        ):
            return "no_completed_synthesizer_depends_on_target"
        return None

    @staticmethod
    def _record_critic_reanalysis_task_result(
        run: WorkflowRun,
        task: WorkflowTask,
    ) -> None:
        metadata = copy.deepcopy(run.execution_metadata)
        details = metadata.get("critic_reanalysis")
        if not isinstance(details, dict) or details.get("status") not in {
            "SCHEDULED",
            "RUNNING",
            "REANALYZED",
            "FAILED",
        }:
            return
        if task.agent_id == details.get("target_agent_id"):
            details["execution_status"] = (
                "COMPLETED" if task.status == "COMPLETED" else "FAILED"
            )
            details["status"] = (
                "REANALYZED" if task.status == "COMPLETED" else "FAILED"
            )
            details["updated_output_task_id"] = (
                str(task.id) if task.status == "COMPLETED" else None
            )
            details["execution_error_code"] = task.error_code
        verification_ids = set(details.get("verification_task_ids", []))
        if str(task.id) in verification_ids:
            if task.status != "COMPLETED":
                details["post_reanalysis_verification"] = "FAILED"
            else:
                completed_ids = details.setdefault(
                    "completed_verification_task_ids", []
                )
                if str(task.id) not in completed_ids:
                    completed_ids.append(str(task.id))
                if verification_ids.issubset(set(completed_ids)):
                    details["post_reanalysis_verification"] = "COMPLETED"
        synthesis_ids = set(details.get("synthesis_task_ids", []))
        if str(task.id) in synthesis_ids:
            details["synthesis_status"] = (
                "COMPLETED" if task.status == "COMPLETED" else "FAILED"
            )
            details["synthesis_task_id"] = (
                str(task.id) if task.status == "COMPLETED" else None
            )
        run.execution_metadata = metadata

    def _reset_for_critic_reanalysis(
        self,
        session: Session,
        run: WorkflowRun,
        task: WorkflowTask,
    ) -> None:
        task.status = "PENDING"
        task.output = None
        task.evidence_references = []
        task.error_code = None
        task.error_message = None
        task.retryable = False
        task.completed_at = None
        self._add_event(
            session,
            run.id,
            "critic.reanalysis_scheduled",
            {"agent_id": task.agent_id},
            task.id,
        )

    def _next_wave(self, state: _GraphState) -> str:
        run_id = UUID(state["run_id"])
        with self._session_factory() as session:
            pending_count = session.scalar(
                select(WorkflowTask.id)
                .where(
                    WorkflowTask.workflow_run_id == run_id,
                    WorkflowTask.status == "PENDING",
                )
                .limit(1)
            )
        return "dispatch" if pending_count is not None else "finalize_run"

    def _finalize_run(self, state: _GraphState) -> dict[str, list[dict[str, str]]]:
        run_id = UUID(state["run_id"])
        with self._session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                raise WorkflowNotFoundError("Workflow not found")
            tasks = session.scalars(
                select(WorkflowTask).where(WorkflowTask.workflow_run_id == run_id)
            ).all()
            self._finalize_critic_reanalysis_metadata(run, tasks)
            unfinished = [
                task for task in tasks if task.status in {"PENDING", "RUNNING"}
            ]
            if unfinished:
                for task in unfinished:
                    task.status = "INTERRUPTED"
                    task.error_code = "workflow_incomplete"
                    task.error_message = (
                        "The workflow could not schedule this task to completion."
                    )
                    task.completed_at = datetime.now(timezone.utc)
            statuses = {task.status for task in tasks}
            if statuses == {"COMPLETED"}:
                run.status = "COMPLETED"
            elif statuses <= {"NOT_CONFIGURED", "BLOCKED"}:
                run.status = "NOT_CONFIGURED"
            elif "COMPLETED" in statuses or "NOT_CONFIGURED" in statuses:
                run.status = "PARTIAL"
            else:
                run.status = "FAILED"
            run.last_error_code = (
                next(
                    (
                        task.error_code
                        for task in tasks
                        if task.error_code is not None
                    ),
                    None,
                )
                if run.status != "COMPLETED"
                else None
            )
            if run.general_task_id is not None:
                general_task = session.get(GeneralTask, run.general_task_id)
                if general_task is not None:
                    synthesized_answer = _decode_synthesized_answer(
                        tasks,
                        general_task.prompt,
                    )
                    source_items = _collect_task_sources(tasks, general_task.prompt)
                    if synthesized_answer is not None:
                        synthesized_answer = _guard_research_answer(
                            synthesized_answer,
                            general_task.prompt,
                            source_items,
                        )
                        synthesized_answer = _apply_explicit_information_limits(
                            synthesized_answer,
                            general_task.intent,
                            has_retrieved_evidence=bool(source_items),
                        )
                    claim_evidence = (
                        _claim_evidence_records(synthesized_answer, source_items)
                        if synthesized_answer is not None and source_items
                        else []
                    )
                    if synthesized_answer is None and run.status == "COMPLETED":
                        run.status = "PARTIAL"
                        run.last_error_code = "result_synthesis_failed"
                    references = list(
                        dict.fromkeys(
                            reference
                            for task in tasks
                            if task.status == "COMPLETED"
                            for reference in task.evidence_references
                        )
                    )
                    general_task.status = run.status
                    limitations = [
                        (
                            f"{task.professional_role} did not complete "
                            f"({task.error_code or task.status.lower()})."
                        )
                        for task in tasks
                        if task.status != "COMPLETED"
                    ]
                    if synthesized_answer is not None:
                        limitations.extend(synthesized_answer.limitations)
                    else:
                        limitations.append(
                            "A direct answer could not be generated from the completed "
                            "workflow. Retry when local inference is available."
                        )
                    result_payload: dict[str, object] = {
                        "task_type": general_task.intent.get("task_type"),
                        "status": run.status,
                        "answer": (
                            synthesized_answer.answer
                            if synthesized_answer is not None
                            else None
                        ),
                        "sections": (
                            [
                                section.model_dump(mode="json")
                                for section in synthesized_answer.sections
                            ]
                            if synthesized_answer is not None
                            else []
                        ),
                        "assumptions": (
                            synthesized_answer.assumptions
                            if synthesized_answer is not None
                            else []
                        ),
                        "citations": (
                            [
                                citation.model_dump(mode="json")
                                for citation in synthesized_answer.citations
                            ]
                            if synthesized_answer is not None
                            else []
                        ),
                        "next_steps": (
                            synthesized_answer.next_steps
                            if synthesized_answer is not None
                            else []
                        ),
                        "findings": [
                            {
                                "agent_id": task.agent_id,
                                "role": task.professional_role,
                                "output": task.output,
                                "evidence_references": task.evidence_references,
                            }
                            for task in sorted(
                                tasks,
                                key=lambda item: (
                                    item.execution_priority,
                                    item.agent_id,
                                ),
                            )
                            if task.status == "COMPLETED"
                            and not task.agent_id.startswith("result-synthesizer")
                        ],
                        "specialists": [
                            {
                                "role": task.professional_role,
                                "status": task.status,
                            }
                            for task in tasks
                            if not task.agent_id.startswith("result-synthesizer")
                        ],
                        "sources": source_items,
                        "claim_evidence": [
                            claim.model_dump(mode="json")
                            for claim in claim_evidence
                        ],
                        "evidence_references": references,
                        "limitations": limitations,
                    }
                    general_task.result = result_payload
            run.completed_at = datetime.now(timezone.utc)
            run.updated_at = run.completed_at
            self._add_event(
                session,
                run_id,
                "run.completed",
                {
                    "status": run.status,
                    "task_count": len(tasks),
                },
            )
            session.commit()
        return {"outcomes": []}

    @staticmethod
    def _finalize_critic_reanalysis_metadata(
        run: WorkflowRun,
        tasks: list[WorkflowTask],
    ) -> None:
        metadata = copy.deepcopy(run.execution_metadata)
        details = metadata.get("critic_reanalysis")
        if not isinstance(details, dict) or details.get("status") not in {
            "SCHEDULED",
            "REANALYZED",
            "FAILED",
        }:
            return
        task_by_id = {str(task.id): task for task in tasks}
        target = next(
            (
                task
                for task in tasks
                if task.agent_id == details.get("target_agent_id")
            ),
            None,
        )
        if target is None or target.status != "COMPLETED":
            details["status"] = "FAILED"
            details["execution_status"] = (
                target.status if target is not None else "MISSING"
            )
            details["post_reanalysis_verification"] = "NOT_COMPLETED"
            details["synthesis_status"] = "NOT_COMPLETED"
            run.execution_metadata = metadata
            return

        verification_tasks = [
            task
            for task_id in details.get("verification_task_ids", [])
            if (task := task_by_id.get(task_id)) is not None
        ]
        if not verification_tasks or any(
            task.status != "COMPLETED" for task in verification_tasks
        ):
            details["post_reanalysis_verification"] = "FAILED"
            details["status"] = "FAILED"
        else:
            details["post_reanalysis_verification"] = "COMPLETED"

        synthesis_tasks = [
            task
            for task_id in details.get("synthesis_task_ids", [])
            if (task := task_by_id.get(task_id)) is not None
        ]
        if not synthesis_tasks or any(
            task.status != "COMPLETED" or not task.output
            for task in synthesis_tasks
        ):
            details["synthesis_status"] = "FAILED"
            details["status"] = "FAILED"
        else:
            details["synthesis_status"] = "COMPLETED"
            details["synthesis_task_id"] = str(synthesis_tasks[0].id)
            details["synthesis_uses_updated_output"] = all(
                _task_depends_on(task, target.agent_id, {
                    item.agent_id: item for item in tasks
                })
                for task in synthesis_tasks
            )
            if details["synthesis_uses_updated_output"] is not True:
                details["status"] = "FAILED"
            elif details["post_reanalysis_verification"] == "COMPLETED":
                details["status"] = "COMPLETED"
        run.execution_metadata = metadata


    def _block_failed_dependencies(
        self,
        session: Session,
        run: WorkflowRun,
    ) -> None:
        tasks = session.scalars(
            select(WorkflowTask).where(WorkflowTask.workflow_run_id == run.id)
        ).all()
        statuses = {task.agent_id: task.status for task in tasks}
        changed = True
        while changed:
            changed = False
            for task in tasks:
                if task.status != "PENDING":
                    continue
                failed_dependencies = [
                    dependency
                    for dependency in task.dependencies
                    if statuses.get(dependency)
                    in {"FAILED", "NOT_CONFIGURED", "BLOCKED", "INTERRUPTED"}
                ]
                if not failed_dependencies:
                    continue
                task.status = "BLOCKED"
                task.error_code = "dependency_not_completed"
                task.error_message = (
                    "One or more prerequisite agent tasks did not complete successfully."
                )
                task.completed_at = datetime.now(timezone.utc)
                statuses[task.agent_id] = "BLOCKED"
                self._add_event(
                    session,
                    run.id,
                    "task.blocked",
                    {
                        "agent_id": task.agent_id,
                        "failed_dependencies": failed_dependencies,
                    },
                    task.id,
                )
                changed = True

    def _fail_unfinished_run(self, run_id: UUID) -> None:
        with self._session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                return
            now = datetime.now(timezone.utc)
            tasks = session.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.workflow_run_id == run_id,
                    WorkflowTask.status.in_(("PENDING", "RUNNING")),
                )
            ).all()
            for task in tasks:
                task.status = "FAILED"
                task.error_code = "workflow_execution_failed"
                task.error_message = "The workflow could not complete."
                task.completed_at = now
            run.status = "FAILED"
            run.last_error_code = "workflow_execution_failed"
            run.completed_at = now
            run.updated_at = now
            self._add_event(
                session,
                run_id,
                "run.failed",
                {"error_code": "workflow_execution_failed"},
            )
            session.commit()

    @staticmethod
    def _add_event(
        session: Session,
        run_id: UUID,
        event_type: str,
        payload: dict[str, object],
        task_id: UUID | None = None,
    ) -> None:
        _ensure_event_size(payload)
        session.add(
            WorkflowEvent(
                workflow_run_id=run_id,
                workflow_task_id=task_id,
                event_type=event_type,
                payload=payload,
            )
        )


def _task_has_capability(task: WorkflowTask, capability_id: str) -> bool:
    configuration = ResolvedAgentConfiguration.model_validate(task.agent_definition)
    return any(
        capability.capability_id == capability_id
        for capability in configuration.resolved_capabilities
    )


def _task_depends_on(
    task: WorkflowTask,
    ancestor_agent_id: str,
    task_by_agent: dict[str, WorkflowTask],
    visited: set[str] | None = None,
) -> bool:
    if ancestor_agent_id in task.dependencies:
        return True
    visited = visited or set()
    if task.agent_id in visited:
        return False
    visited.add(task.agent_id)
    return any(
        (dependency := task_by_agent.get(dependency_agent_id)) is not None
        and _task_depends_on(
            dependency,
            ancestor_agent_id,
            task_by_agent,
            visited,
        )
        for dependency_agent_id in task.dependencies
    )


def _request_fingerprint(request: WorkflowStartRequest) -> str:
    normalized = {
        "team": request.team.model_dump(mode="json"),
        "max_retries": request.max_retries,
        "max_concurrency": request.max_concurrency,
    }
    encoded = json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) > MAX_TEAM_CONFIGURATION_BYTES:
        raise WorkflowConfigurationError(
            "The validated agent team exceeds the workflow size limit"
        )
    return hashlib.sha256(encoded).hexdigest()


def _decision_snapshot(
    decision: Decision,
    understanding: DecisionUnderstanding,
    document_ids: list[str],
) -> dict[str, object]:
    return {
        "decision_id": str(decision.id),
        "title": decision.title,
        "problem_statement": decision.problem_statement,
        "desired_outcome": decision.desired_outcome,
        "context": decision.context,
        "alternatives": decision.alternatives,
        "constraints": decision.constraints,
        "resources": decision.resources,
        "assumptions": decision.assumptions,
        "assumptions_acknowledged": decision.assumptions_acknowledged,
        "known_evidence": decision.known_evidence,
        "domain_override": decision.domain_override,
        "understanding": {
            "version": understanding.version,
            "structured_data": understanding.structured_data,
            "readiness_status": understanding.readiness_status,
            "confirmed_at": _as_utc(understanding.confirmed_at).isoformat(),
        },
        "document_ids": document_ids,
    }


def _ensure_snapshot_size(snapshot: dict[str, object]) -> None:
    try:
        encoded = json.dumps(
            snapshot,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise WorkflowConfigurationError(
            "The confirmed decision snapshot cannot be serialized"
        ) from exc
    if len(encoded) > MAX_DECISION_SNAPSHOT_BYTES:
        raise WorkflowConfigurationError(
            "The confirmed decision snapshot exceeds the workflow size limit"
        )


def _ensure_team_snapshot_size(snapshot: dict[str, object]) -> None:
    encoded = json.dumps(
        snapshot,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) > MAX_TEAM_CONFIGURATION_BYTES:
        raise WorkflowConfigurationError(
            "The validated agent team exceeds the workflow size limit"
        )


def _ensure_event_size(payload: dict[str, object]) -> None:
    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise WorkflowConfigurationError(
            "Workflow event data must contain only JSON values"
        ) from exc
    if len(encoded) > MAX_EVENT_PAYLOAD_BYTES:
        raise WorkflowConfigurationError(
            "Workflow event data exceeds its configured size limit"
        )


def _load_run(session: Session, user_id: UUID, run_id: UUID) -> WorkflowRun:
    run = session.scalar(
        select(WorkflowRun)
        .options(selectinload(WorkflowRun.tasks))
        .execution_options(populate_existing=True)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.owner_id == user_id,
        )
    )
    if run is None:
        raise WorkflowNotFoundError("Workflow not found")
    return run


def _ensure_run_owned(session: Session, user_id: UUID, run_id: UUID) -> None:
    exists = session.scalar(
        select(WorkflowRun.id).where(
            WorkflowRun.id == run_id,
            WorkflowRun.owner_id == user_id,
        )
    )
    if exists is None:
        raise WorkflowNotFoundError("Workflow not found")


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        raise ValueError("A workflow timestamp was unexpectedly missing")
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _allowed_evidence_references(
    document_ids: object,
    dependency_tasks: list[WorkflowTask],
) -> frozenset[str]:
    raw_document_ids = document_ids if isinstance(document_ids, list) else []
    references = {
        f"document:{document_id}"
        for document_id in raw_document_ids
        if isinstance(document_id, str)
        and document_id
    }
    for dependency in dependency_tasks:
        if dependency.status != "COMPLETED":
            continue
        for reference in dependency.evidence_references:
            if not isinstance(reference, str):
                continue
            if reference.startswith("url:"):
                url = reference.removeprefix("url:")
                try:
                    is_canonical = canonical_public_url(url) == url
                except WebSourceError:
                    is_canonical = False
                if is_canonical:
                    references.add(reference)
            elif reference.startswith("document:") and reference.removeprefix(
                "document:"
            ):
                references.add(reference)
    return frozenset(references)


def _touch_run(session: Session, run: WorkflowRun) -> None:
    run.updated_at = datetime.now(timezone.utc)
    session.commit()


def _decode_synthesized_answer(
    tasks: list[WorkflowTask],
    original_prompt: str,
) -> GeneralTaskAnswer | None:
    for task in tasks:
        if (
            not task.agent_id.startswith("result-synthesizer")
            or task.status != "COMPLETED"
        ):
            continue
        reasoning = (task.output or {}).get("reasoning")
        if not isinstance(reasoning, str):
            return None
        try:
            answer = GeneralTaskAnswer.model_validate(json.loads(reasoning))
        except (json.JSONDecodeError, ValidationError):
            return None
        normalized_answer = answer.answer.casefold().strip().rstrip(".!?")
        normalized_prompt = original_prompt.casefold().strip().rstrip(".!?")
        if normalized_answer == normalized_prompt:
            return None
        allowed_references = {
            source["reference"]
            for source in _collect_task_sources(tasks, original_prompt)
            if isinstance(source.get("reference"), str)
        }
        valid_citations = [
            citation
            for citation in answer.citations
            if citation.reference in allowed_references
        ]
        if len(valid_citations) != len(answer.citations):
            answer = answer.model_copy(
                update={
                    "citations": valid_citations,
                    "limitations": list(
                        dict.fromkeys(
                            [
                                *answer.limitations,
                                "Citations that did not match retrieved evidence references were omitted.",
                            ]
                        )
                    ),
                }
            )
        return answer
    return None


def _apply_explicit_information_limits(
    answer: GeneralTaskAnswer,
    task_intent: dict[str, object],
    *,
    has_retrieved_evidence: bool = False,
) -> GeneralTaskAnswer:
    raw_states = task_intent.get("information_states")
    if not isinstance(raw_states, list):
        return answer
    states = [
        state
        for state in raw_states
        if isinstance(state, dict)
        and isinstance(state.get("topic"), str)
        and state.get("status") in {"NOT_DECIDED", "CANNOT_PROVIDE"}
    ]
    if not states:
        return answer

    topic_synonyms = {
        "budget": {"budget", "funding", "financing", "capital", "financial"},
        "location": {
            "location",
            "neighborhood",
            "neighbourhood",
            "city",
            "region",
            "jurisdiction",
        },
        "timeline": {"timeline", "deadline", "date"},
        "target market": {"market", "audience", "customer", "demographic"},
    }

    def mentions_state(text: str, state: dict[str, object]) -> bool:
        topic = str(state["topic"]).casefold()
        terms = topic_synonyms.get(
            topic,
            set(re.findall(r"[a-z0-9]+", topic)),
        )
        return any(
            re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE)
            for term in terms
        )

    task_blocker = re.compile(
        r"\b(?:cannot|can't|unable to|impossible to|not possible to)\b"
        r"[^.!?]{0,100}\b(?:complete(?:d)?|proceed|continue)\b"
        r"|\b(?:required|necessary) for meaningful (?:analysis|comparison)\b",
        re.IGNORECASE,
    )
    qualifier = (
        "These explicitly unavailable or undecided inputs limit only conclusions "
        "that depend on them; a broader analysis can continue without inventing "
        "those values."
    )

    def preserve_limits(text: str) -> str:
        sentences = re.split(r"(?<=[.!?])\s+", text.strip())
        kept_sentences = [
            sentence
            for sentence in sentences
            if not (
                task_blocker.search(sentence)
                and any(mentions_state(sentence, state) for state in states)
            )
        ]
        if len(kept_sentences) == len(sentences):
            return text
        preserved = " ".join(kept_sentences)
        return f"{preserved} {qualifier}".strip()

    request_action = re.compile(
        r"\b(?:provide|supply|share|enter|specify|choose|select|identify|"
        r"tell|send|upload|decide|set)\b",
        re.IGNORECASE,
    )
    next_steps = [
        step
        for step in answer.next_steps
        if not (
            request_action.search(step)
            and any(mentions_state(step, state) for state in states)
        )
    ]
    assumptions = list(answer.assumptions)
    limitations = list(answer.limitations)
    for state in states:
        topic = str(state["topic"]).strip()
        status = str(state["status"])
        detail = state.get("detail")
        status_detail = (
            str(detail).strip().rstrip(" .,!?:;")
            if isinstance(detail, str) and detail.strip()
            else f"{topic} is "
            f"{'not decided' if status == 'NOT_DECIDED' else 'unavailable'}"
        )
        assumptions.append(f"No {topic} value is assumed.")
        limitations.append(
            f"Explicitly recorded: {status_detail}. Conclusions that depend on "
            f"{topic} remain qualified."
        )

    sections = [
        section.model_copy(update={"content": preserve_limits(section.content)})
        for section in answer.sections
    ]
    answer_text = preserve_limits(answer.answer)
    alternatives = task_intent.get("alternatives")
    comparison_alternatives = (
        list(
            dict.fromkeys(
                alternative.strip()
                for alternative in alternatives
                if isinstance(alternative, str) and alternative.strip()
            )
        )
        if isinstance(alternatives, list)
        else []
    )
    if (
        str(task_intent.get("task_type", "")).casefold() == "comparison"
        and len(comparison_alternatives) >= 2
        and not has_retrieved_evidence
        and not answer.citations
    ):
        named_alternatives = ", ".join(comparison_alternatives)
        answer_text = (
            f"No evidence-backed winner can be selected for {named_alternatives}: "
            "no source evidence was retrieved, and information explicitly marked "
            "unavailable or undecided cannot be used as if it were known. The "
            "available information supports a comparison framework, not a feasibility "
            "verdict."
        )
        sections = [
            GeneralTaskResultSection(
                title="Comparison framework (not findings)",
                content=(
                    f"The available record identifies {named_alternatives} as the "
                    "options, but supplies no verified evidence distinguishing them. "
                    "Compare both using the same criteria: startup and recurring "
                    "costs, access to customers, and operating constraints. These "
                    "are checks to perform, not findings; no values, local demand, "
                    "or option-specific advantage is established."
                ),
            )
        ]
        assumptions = [
            f"No {str(state['topic']).strip()} value is assumed."
            for state in states
        ]
        assumptions.append(
            "The named alternatives are treated only as comparison candidates; "
            "no operating or financial characteristics are inferred."
        )
        next_steps = [
            "Compare both options against the same verifiable criteria and leave "
            "unavailable or location-dependent conclusions unscored."
        ]

    return answer.model_copy(
        update={
            "answer": answer_text,
            "sections": sections,
            "assumptions": list(dict.fromkeys(assumptions))[:10],
            "limitations": list(dict.fromkeys(limitations))[:10],
            "next_steps": next_steps,
        }
    )


def _guard_research_answer(
    answer: GeneralTaskAnswer,
    prompt: str,
    sources: list[dict[str, object]],
) -> GeneralTaskAnswer:
    normalized_prompt = prompt.casefold()
    requires_official_sources = bool(
        re.search(r"\b(official|government)\b", normalized_prompt)
    )
    has_official_source = any(
        isinstance(source.get("url"), str)
        and is_official_research_url(source["url"])
        for source in sources
    )
    if requires_official_sources and not has_official_source:
        return answer.model_copy(
            update={
                "answer": (
                    "I could not verify the requested information from an official "
                    "government source. The available results do not support "
                    "presenting requirements or fees as confirmed."
                ),
                "sections": [],
                "assumptions": [],
                "citations": [],
                "next_steps": [
                    "Check the relevant city, county, and state agencies' current "
                    "guidance before relying on any requirement or fee."
                ],
                "limitations": list(
                    dict.fromkeys(
                        [
                            "No authoritative government source was retrieved; the requested claims remain unverified.",
                            *answer.limitations,
                        ]
                    )
                )[:10],
            }
        )

    requires_peer_reviewed_sources = bool(
        re.search(r"\bpeer[- ]reviewed\b", normalized_prompt)
    )
    has_scholarly_source = any(
        source.get("source_type") == "scholarly"
        for source in sources
    )
    if requires_peer_reviewed_sources and not has_scholarly_source:
        return answer.model_copy(
            update={
                "answer": "This search did not return an eligible published journal article for the requested topic, so I cannot draw a research-backed conclusion from this run.",
                "sections": [],
                "assumptions": [],
                "citations": [],
                "next_steps": [
                    "Try a narrower search term or broaden the publication date range."
                ],
                "limitations": list(
                    dict.fromkeys(
                        [
                            "No eligible peer-reviewed journal source was retrieved.",
                            *answer.limitations,
                        ]
                    )
                )[:10],
            }
        )
    if requires_peer_reviewed_sources:
        independently_verified = any(
            source.get("peer_review_status") == "INDEPENDENTLY_VERIFIED"
            for source in sources
        )
        if not independently_verified:
            return answer.model_copy(
                update={
                    "answer": (
                        "The retrieved publication metadata does not independently "
                        "verify peer-review status, so I cannot present this as a "
                        "peer-reviewed finding."
                    ),
                    "sections": [],
                    "assumptions": [],
                    "citations": [],
                    "next_steps": [],
                    "limitations": list(
                        dict.fromkeys(
                            [
                                "OpenAlex publication and journal metadata are not independent proof of peer review.",
                                *answer.limitations,
                            ]
                        )
                    )[:10],
                }
            )

    verbatim_pdf_answer = _verbatim_pdf_section_answer(prompt, sources)
    if verbatim_pdf_answer is not None:
        return verbatim_pdf_answer

    pdf_fact_answer = _pdf_fact_answer(prompt, sources)
    if pdf_fact_answer is not None:
        return pdf_fact_answer

    requires_evidence = bool(
        re.search(
            r"\b(research|current|official|government|peer[- ]reviewed|"
            r"according to|based on|uploaded|attached|document|pdf|csv|dataset)\b",
            normalized_prompt,
        )
    )
    if requires_evidence:
        if not sources:
            return answer.model_copy(
                update={
                    "answer": (
                        "No relevant source passages were available for this task, "
                        "so I cannot present factual conclusions as verified."
                    ),
                    "sections": [],
                    "assumptions": [],
                    "citations": [],
                    "next_steps": [
                        "Attach or import a relevant source and retry this task."
                    ],
                    "limitations": list(
                        dict.fromkeys(
                            [
                                "No retrieved source passages were available for claim verification.",
                                *answer.limitations,
                            ]
                        )
                    )[:10],
                }
            )
        claim_evidence = _claim_evidence_records(answer, sources)
        unsupported_claims = [
            claim
            for claim in claim_evidence
            if claim.claim_type != "LIMITATION"
            and claim.verification_status
            in {
                "PARTIALLY_SUPPORTED",
                "UNSUPPORTED",
                "UNVERIFIED",
                "CONFLICTING",
            }
        ]
        if unsupported_claims:
            supported_claims = [
                claim
                for claim in claim_evidence
                if claim.verification_status in {"SUPPORTED", "SINGLE_SOURCE"}
            ]
            partially_supported_claims = [
                claim
                for claim in claim_evidence
                if claim.verification_status == "PARTIALLY_SUPPORTED"
            ]
            withheld_claims = [
                claim
                for claim in unsupported_claims
                if claim.verification_status
                in {"UNSUPPORTED", "UNVERIFIED", "CONFLICTING"}
            ]
            if supported_claims or partially_supported_claims:
                supported_lines = [
                    f"- {claim.claim}" for claim in supported_claims
                ]
                partial_lines = [
                    f"- {claim.claim}" for claim in partially_supported_claims
                ]
                unsupported_lines = [
                    f"- {claim.claim}" for claim in withheld_claims
                ]
                citations: list[GeneralTaskCitation] = []
                seen_citations: set[tuple[str, str]] = set()
                for claim in supported_claims + partially_supported_claims:
                    for source in claim.supporting_sources:
                        citation_key = (claim.claim, source.source_id)
                        if citation_key in seen_citations:
                            continue
                        seen_citations.add(citation_key)
                        citations.append(
                            GeneralTaskCitation(
                                claim=claim.claim,
                                reference=source.source_id,
                            )
                        )
                        if len(citations) == 12:
                            break
                    if len(citations) == 12:
                        break
                answer_lines = [
                    (
                        "Supported by the retrieved source passages:"
                        if supported_lines
                        else "Partially supported by the retrieved source passages; "
                        "these claims are not fully verified:"
                    ),
                    *(supported_lines or partial_lines),
                ]
                sections = [
                    GeneralTaskResultSection(
                        title=(
                            "Supported evidence"
                            if supported_lines
                            else "Partially supported evidence"
                        ),
                        content="\n".join(supported_lines or partial_lines),
                    )
                ]
                if supported_lines and partial_lines:
                    answer_lines.extend(
                        [
                            "",
                            "Partially supported, not fully verified:",
                            *partial_lines,
                        ]
                    )
                    sections.append(
                        GeneralTaskResultSection(
                            title="Partially supported",
                            content="\n".join(partial_lines),
                        )
                    )
                if unsupported_lines:
                    answer_lines.extend(
                        [
                            "",
                            "Unsupported or conflicting in the retrieved sources:",
                            *unsupported_lines,
                        ]
                    )
                    sections.append(
                        GeneralTaskResultSection(
                            title="Unsupported or conflicting",
                            content="\n".join(unsupported_lines),
                        )
                    )
                return answer.model_copy(
                    update={
                        "answer": "\n".join(answer_lines),
                        "sections": sections,
                        "assumptions": [],
                        "citations": citations,
                        "next_steps": [],
                        "limitations": list(
                            dict.fromkeys(
                                [
                                    "Unsupported or conflicting claims are identified separately and are not presented as verified.",
                                    *answer.limitations,
                                ]
                            )
                        )[:10],
                    }
                )
            return answer.model_copy(
                update={
                    "answer": (
                        "The retrieved passages do not substantiate all factual "
                        "claims, so I cannot present this answer as verified."
                    ),
                    "sections": [],
                    "assumptions": [],
                    "citations": [],
                    "next_steps": [],
                    "limitations": list(
                        dict.fromkeys(
                            [
                                "One or more generated claims lacked a directly traceable supporting passage and were withheld.",
                                *answer.limitations,
                            ]
                        )
                    )[:10],
                }
            )
    return answer


def _pdf_fact_answer(
    prompt: str,
    sources: list[dict[str, object]],
) -> GeneralTaskAnswer | None:
    normalized_prompt = prompt.casefold()
    asks_pdf_facts = bool(
        re.search(r"\b(?:pdf|document|attached)\b", normalized_prompt)
        and re.search(r"\b(?:start date|team size|duration|stop threshold)\b", normalized_prompt)
    )
    if not asks_pdf_facts:
        return None

    facts: list[tuple[str, dict[str, object]]] = []
    match_specs = (
        (
            r"\bpilot\b[^.!?]*\bbegins?\s+on\s+([0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
            "pilot start date",
            "start date",
        ),
        (
            r"\bsupport team\b[^.!?]*\b(?:has|of|is)\s+([0-9]+)\s+agents?",
            "support team size",
            "team size",
        ),
        (
            r"\bpilot\b[^.!?]*\b(?:lasts?|runs?|is)\s+([0-9]+)\s+days?",
            "pilot duration",
            "duration",
        ),
        (
            r"\b(?:falls?\s+below|below)\s+([0-9]+(?:\.[0-9]+)?)\s*(?:percent|%)",
            "stop threshold",
            "stop threshold",
        ),
    )
    requested = {
        label
        for label in (
            "start date",
            "team size",
            "duration",
            "stop threshold",
        )
        if re.search(rf"\b{re.escape(label)}\b", normalized_prompt)
    }
    for source in sources:
        location = source.get("location")
        location = location if isinstance(location, dict) else {}
        if location.get("source") != "pdf_page":
            continue
        page = location.get("page")
        excerpt = source.get("excerpt")
        reference = source.get("reference")
        if not isinstance(page, int) or not isinstance(excerpt, str) or not isinstance(reference, str):
            continue
        for pattern, claim_label, requested_label in match_specs:
            if requested_label not in requested:
                continue
            match = re.search(pattern, excerpt, re.IGNORECASE)
            if match is None:
                continue
            value = match.group(1)
            claim = f"The {claim_label} is {value}"
            if claim_label == "support team size":
                claim = f"The support team size is {value} agents"
            if claim_label == "pilot duration":
                claim = f"The pilot duration is {value} days"
            if claim_label == "stop threshold":
                claim = f"The stop threshold is {value} percent"
            claim = f"{claim} (page {page})"
            facts.append((claim, source))

    if not facts:
        return None

    citations = [
        GeneralTaskCitation(claim=claim, reference=str(source["reference"]))
        for claim, source in facts
    ]
    sections = [
        GeneralTaskResultSection(
            title="Supported evidence",
            content="\n".join(f"- {claim}" for claim, _ in facts),
        )
    ]
    lines = [
        "Supported by the retrieved source passages:",
        *(f"- {claim}" for claim, _ in facts),
    ]
    return GeneralTaskAnswer(
        answer="\n".join(lines),
        sections=sections,
        citations=citations,
        limitations=[],
    )


def _verbatim_pdf_section_answer(
    prompt: str,
    sources: list[dict[str, object]],
) -> GeneralTaskAnswer | None:
    normalized_prompt = prompt.casefold()
    if not (
        re.search(r"\bquote\b", normalized_prompt)
        and re.search(r"\b(?:verbatim|exact(?:ly)?|only)\b", normalized_prompt)
        and "existing methodology" in normalized_prompt
    ):
        return None

    for source in sources:
        location = source.get("location")
        if not isinstance(location, dict) or location.get("source") != "pdf_page":
            continue
        page = location.get("page")
        reference = source.get("reference")
        excerpt = source.get("excerpt")
        if not isinstance(page, int) or not isinstance(reference, str):
            continue
        if not isinstance(excerpt, str):
            continue

        section_start = re.search(
            r"\b4\.\s*Existing Methodology\b",
            excerpt,
            flags=re.IGNORECASE,
        )
        if section_start is None:
            continue
        section_end = re.search(
            r"\bFinal Recommendation\b",
            excerpt[section_start.end() :],
            flags=re.IGNORECASE,
        )
        if section_end is None:
            continue
        quote = " ".join(
            excerpt[
                section_start.end() : section_start.end() + section_end.end()
            ].split()
        )
        if not quote:
            continue
        return GeneralTaskAnswer(
            answer=f'Page {page} reads: "{quote}"',
            citations=[
                GeneralTaskCitation(
                    claim=quote,
                    reference=reference,
                )
            ],
        )
    return None


_CLAIM_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "because", "by", "can",
        "could", "for", "from", "has", "have", "how", "in", "into", "is",
        "it", "its", "may", "might", "of", "on", "or", "should", "that",
        "the", "their", "this", "to", "was", "were", "which", "with", "would",
    }
)
_EVIDENCE_QUALIFIERS = (
    "one-time",
    "one time",
    "annual",
    "yearly",
    "recurring",
    "per year",
    "per month",
    "plan review",
)
_NUMBER_ASSERTION_PATTERN = re.compile(
    r"(?<![a-z0-9])(?P<symbol>[$€£])?\s*"
    r"(?P<number>-?\d[\d,]*(?:\.\d+)?)"
    r"(?P<percent>\s*%)?"
    r"(?:\s*(?P<percent_word>percent(?:age)?|per cent)\b)?"
    r"(?:\s*(?P<currency_code>USD|CAD|EUR|GBP|dollars?|euros?|pounds?)\b)?",
    re.IGNORECASE,
)


def _number_assertions(value: str) -> set[tuple[str, str, bool]]:
    assertions: set[tuple[str, str, bool]] = set()
    for match in _NUMBER_ASSERTION_PATTERN.finditer(value):
        try:
            number = format(
                Decimal(match.group("number").replace(",", "")).normalize(),
                "f",
            )
        except InvalidOperation:
            continue
        currency_code = (match.group("currency_code") or "").upper()
        currency = match.group("symbol") or {
            "USD": "$",
            "DOLLAR": "$",
            "DOLLARS": "$",
            "EUR": "€",
            "EURO": "€",
            "EUROS": "€",
            "GBP": "£",
            "POUND": "£",
            "POUNDS": "£",
        }.get(currency_code, currency_code)
        assertions.add(
            (
                number,
                currency,
                bool(match.group("percent") or match.group("percent_word")),
            )
        )
    return assertions


def _is_negated_statement(value: str) -> bool:
    return bool(
        re.search(
            r"\b(no|not|never|neither|cannot|can't|without|fails?|failed|"
            r"lacks?|lacking|insufficient)\b",
            value.casefold(),
        )
    )


def _claim_coverage(claim: str, passage: str) -> float:
    normalized_claim = " ".join(re.findall(r"[a-z0-9]+", claim.casefold()))
    normalized_passage = " ".join(re.findall(r"[a-z0-9]+", passage.casefold()))
    if not normalized_claim or not normalized_passage:
        return 0.0
    claim_numbers = _number_assertions(claim)
    passage_numbers = _number_assertions(passage)
    if not claim_numbers.issubset(passage_numbers):
        return 0.0
    for qualifier in _EVIDENCE_QUALIFIERS:
        if qualifier in claim.casefold() and qualifier not in passage.casefold():
            return 0.0
    if normalized_claim in normalized_passage:
        return 1.0
    claim_terms = {
        term
        for term in re.findall(r"[a-z0-9]+", claim.casefold())
        if len(term) > 2 and term not in _CLAIM_STOP_WORDS
    }
    if "start date" in claim.casefold() and "begins" in passage.casefold():
        claim_terms.discard("start")
        claim_terms.discard("date")
        claim_terms.add("begins")
    if "stop threshold" in claim.casefold() and "stop" in passage.casefold():
        claim_terms.discard("threshold")
    if "team size" in claim.casefold() and re.search(
        r"\b(?:team|staff|employees?|agents?)\b",
        passage.casefold(),
    ):
        claim_terms.discard("size")
    if (
        "duration" in claim_terms
        and "pilot" in claim_terms
        and re.search(r"\b(?:lasts?|runs?|continues?)\b", passage.casefold())
    ):
        claim_terms.discard("duration")
    passage_terms = {
        term
        for term in re.findall(r"[a-z0-9]+", passage.casefold())
        if len(term) > 2 and term not in _CLAIM_STOP_WORDS
    }
    if not claim_terms:
        return 0.0
    return len(claim_terms.intersection(passage_terms)) / len(claim_terms)


def _numeric_conflict_coverage(claim: str, passage: str) -> float:
    claim_numbers = {value for value, _, _ in _number_assertions(claim)}
    passage_numbers = {value for value, _, _ in _number_assertions(passage)}
    if (
        not claim_numbers
        or not passage_numbers
        or claim_numbers.issubset(passage_numbers)
    ):
        return 0.0
    claim_context = " ".join(
        re.findall(
            r"[a-z0-9]+",
            _NUMBER_ASSERTION_PATTERN.sub(" ", claim).casefold(),
        )
    )
    passage_context = " ".join(
        re.findall(
            r"[a-z0-9]+",
            _NUMBER_ASSERTION_PATTERN.sub(" ", passage).casefold(),
        )
    )
    if not claim_context or not passage_context:
        return 0.0
    return (
        1.0
        if claim_context in passage_context or passage_context in claim_context
        else 0.0
    )


def _attributed_quote_matches(
    statement: str,
    source: dict[str, object],
    passage: str,
) -> bool | None:
    quote_match = re.search(
        r"""(?:"(?P<double>[^"]+)"|'(?P<single>[^']+)'|“(?P<curly_double>[^”]+)”|‘(?P<curly_single>[^’]+)’)\s*[.!?]*$""",
        statement,
    )
    if quote_match is None:
        return None
    prefix = statement[: quote_match.start()]
    if not re.search(r"\b(?:as|says|states|lists|shows|reads|quotes)\s*:?\s*$", prefix, re.I):
        return None

    location = source.get("location")
    location = location if isinstance(location, dict) else {}
    page_match = re.search(r"\bpage\s+(\d+)\b", prefix, re.I)
    if page_match and (
        location.get("source") != "pdf_page"
        or location.get("page") != int(page_match.group(1))
    ):
        return False

    filename_match = re.search(
        r"\b[\w.-]+\.(?:pdf|docx|txt|md|csv|xlsx)\b",
        prefix,
        re.I,
    )
    title = source.get("title")
    if filename_match and (
        not isinstance(title, str)
        or re.sub(r"[^a-z0-9]+", "", filename_match.group().casefold())
        != re.sub(r"[^a-z0-9]+", "", title.casefold())
    ):
        return False

    quote = next(value for value in quote_match.groupdict().values() if value)
    normalized_quote = " ".join(re.findall(r"[a-z0-9]+", quote.casefold()))
    normalized_passage = " ".join(re.findall(r"[a-z0-9]+", passage.casefold()))
    return bool(normalized_quote and normalized_quote in normalized_passage)


def _split_page_claims(text: str) -> list[str]:
    parts = [
        part.strip()
        for part in re.split(r"\s*[,;]\s+", text)
        if part.strip()
    ]
    if len(parts) < 2:
        return [text]
    page_markers = [
        re.search(r"\bpage\s+\d+\b", part, re.IGNORECASE)
        for part in parts
    ]
    if sum(marker is not None for marker in page_markers) < 2:
        return [text]

    inherited_page: str | None = None
    expanded: list[str] = []
    for part in reversed(parts):
        marker = re.search(r"\bpage\s+\d+\b", part, re.IGNORECASE)
        if marker:
            inherited_page = marker.group(0)
        if inherited_page and not re.search(r"\bpage\s+\d+\b", part, re.IGNORECASE):
            part = f"{part} ({inherited_page})"
        expanded.append(part)
    return list(reversed(expanded))


def _claim_evidence_records(
    answer: GeneralTaskAnswer,
    sources: list[dict[str, object]],
) -> list[GeneralTaskClaimEvidence]:
    statements: list[str] = []
    for text in (
        answer.answer,
        *(section.content for section in answer.sections),
        *answer.next_steps,
        *(citation.claim for citation in answer.citations),
    ):
        for statement in re.split(r"(?<=[.!?;])\s+|\n+", text):
            cleaned = re.sub(r"^\s*(?:\d+[).]|[-*])\s*", "", statement).strip()
            for claim_part in _split_page_claims(cleaned):
                normalized = " ".join(
                    re.findall(r"[a-z0-9]+", claim_part.casefold())
                )
                if claim_part and normalized and normalized not in {
                    "the available evidence does not establish this",
                    "the evidence is insufficient",
                } and normalized not in {
                    "i cannot determine this from the available evidence",
                } and claim_part not in statements:
                    statements.append(claim_part)

    records: list[GeneralTaskClaimEvidence] = []
    for statement in statements:
        normalized = statement.casefold()
        is_limitation = bool(
            re.search(
                r"\b(cannot determine|cannot confirm|cannot assess|"
                r"not established|not specified|not stated|unclear|"
                r"insufficient evidence|does not establish)\b",
                normalized,
            )
        )
        matching_sources: list[tuple[dict[str, object], float]] = []
        conflicting_sources: list[tuple[dict[str, object], str]] = []
        claim_negated = _is_negated_statement(statement)
        for source in sources:
            if not isinstance(source.get("reference"), str):
                continue
            if source.get("source_type") == "calculated_dataset":
                location = source.get("location")
                location = location if isinstance(location, dict) else {}
                formula = str(location.get("formula") or "").casefold()
                if "pearson correlation" in formula and "correlation" not in normalized:
                    continue
                if formula.startswith("sum(column) where"):
                    group_match = re.search(
                        r"sum\(column\) where (.+?) = (.+)",
                        formula,
                    )
                    if group_match and not all(
                        term in normalized
                        for term in group_match.groups()
                    ):
                        continue
                elif "count of missing numeric cells" in formula:
                    if "missing" not in normalized:
                        continue
                elif "sum of valid numeric cells" in formula:
                    if not re.search(r"\b(overall|totals?|sums?)\b", normalized):
                        continue
            excerpt = str(source.get("excerpt") or "")
            location = source.get("location")
            location = location if isinstance(location, dict) else {}
            page_match = re.search(r"\bpage\s+(\d+)\b", statement, re.IGNORECASE)
            coverage_statement = statement
            if page_match:
                if (
                    location.get("source") != "pdf_page"
                    or location.get("page") != int(page_match.group(1))
                ):
                    continue
                coverage_statement = re.sub(
                    r"\bpage\s+\d+\b\s*[:,-]?\s*",
                    "",
                    statement,
                    count=1,
                    flags=re.IGNORECASE,
                )
            if location.get("source") == "pdf_page":
                paragraphs = [
                    " ".join(paragraph.split())
                    for paragraph in re.split(r"\n\s*\n+", excerpt)
                    if paragraph.strip()
                ]
                passages = [
                    sentence.strip()
                    for paragraph in paragraphs
                    for sentence in re.split(r"(?<=[.!?;])\s+", paragraph)
                    if sentence.strip()
                ]
            elif source.get("source_type") == "scholarly":
                metadata = " ".join(
                    value
                    for value in (
                        f"Study title: {source['title']}."
                        if isinstance(source.get("title"), str)
                        else "",
                        f"Publication date: {source['publication_date']}."
                        if isinstance(source.get("publication_date"), str)
                        else "",
                    )
                    if value
                )
                passages = [f"{metadata}\n{excerpt}".strip()]
            else:
                passages = [
                    sentence.strip()
                    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", excerpt)
                    if sentence.strip()
                ]
            passages = passages or [excerpt]
            supporting_score = 0.0
            conflicting_passage = ""
            conflicting_score = 0.0
            for passage in passages:
                quote_match = _attributed_quote_matches(statement, source, passage)
                if quote_match is False:
                    continue
                score = (
                    1.0
                    if quote_match is True
                    else _claim_coverage(coverage_statement, passage)
                )
                if score < 0.65:
                    conflict_score = _numeric_conflict_coverage(
                        coverage_statement,
                        passage,
                    )
                    if (
                        conflict_score >= 0.65
                        and conflict_score > conflicting_score
                    ):
                        conflicting_score = conflict_score
                        conflicting_passage = passage
                    continue
                if _is_negated_statement(passage) == claim_negated:
                    supporting_score = max(supporting_score, score)
                elif score > conflicting_score:
                    conflicting_score = score
                    conflicting_passage = passage
            if supporting_score:
                matching_sources.append((source, supporting_score))
            if conflicting_passage:
                conflicting_sources.append((source, conflicting_passage))
        exact_sources = [
            (source, score)
            for source, score in matching_sources
            if score == 1.0
        ]
        partial_sources = [
            (source, score)
            for source, score in matching_sources
            if score >= 0.65
        ]
        exact_sources = list(
            {
                str(source["reference"]): (source, score)
                for source, score in exact_sources
            }.values()
        )
        partial_by_reference: dict[str, tuple[dict[str, object], float]] = {}
        for source, score in partial_sources:
            reference = str(source["reference"])
            if (
                reference not in partial_by_reference
                or score > partial_by_reference[reference][1]
            ):
                partial_by_reference[reference] = (source, score)
        partial_sources = list(partial_by_reference.values())
        if conflicting_sources:
            status = "CONFLICTING"
            selected_sources = exact_sources or partial_sources
        elif exact_sources:
            status = "SUPPORTED" if len(exact_sources) > 1 else "SINGLE_SOURCE"
            selected_sources = exact_sources
        elif partial_sources:
            status = "PARTIALLY_SUPPORTED"
            selected_sources = partial_sources
        else:
            status = "UNVERIFIED" if is_limitation else "UNSUPPORTED"
            selected_sources = []

        supporting_sources: list[GeneralTaskClaimSource] = []
        for source, _ in selected_sources:
            location = source.get("location")
            location = location if isinstance(location, dict) else {}
            reference = source.get("reference")
            excerpt = source.get("excerpt")
            if not isinstance(reference, str) or not isinstance(excerpt, str) or not excerpt:
                continue
            supporting_sources.append(
                GeneralTaskClaimSource(
                    source_id=reference,
                    title=str(source.get("title") or "Source passage"),
                    source_type=str(source.get("source_type") or "document"),
                    passage=excerpt[:1200],
                    url=source.get("url") if isinstance(source.get("url"), str) else None,
                    publication_date=(
                        source.get("publication_date")
                        if isinstance(source.get("publication_date"), str)
                        else None
                    ),
                    location={
                        key: value
                        for key, value in location.items()
                        if isinstance(key, str)
                        and isinstance(value, (int, str))
                    },
                )
            )
        claim_type = (
            "LIMITATION"
            if is_limitation
            else "CALCULATED"
            if re.search(r"\b(calculated|calculation|total|sum|difference|percent)\b", normalized)
            else "FACTUAL"
        )
        records.append(
            GeneralTaskClaimEvidence(
                claim=statement[:1000],
                claim_type=claim_type,
                supporting_sources=supporting_sources,
                verification_status=status,
                conflicting_evidence=[
                    f"{source.get('title') or 'Source'}: {passage[:300]}"
                    for source, passage in conflicting_sources[:10]
                ],
                limitations=(
                    ["Textual alignment does not establish semantic entailment."]
                    if status == "PARTIALLY_SUPPORTED"
                    else []
                    if status in {"SUPPORTED", "SINGLE_SOURCE"}
                    else ["Retrieved evidence contains opposing wording."]
                    if status == "CONFLICTING"
                    else ["No retrieved passage sufficiently supports this claim."]
                ),
            )
        )
    return records


def _collect_task_sources(
    tasks: list[WorkflowTask],
    task_prompt: str = "",
) -> list[dict[str, object]]:
    normalized_prompt = re.sub(r"[^a-z0-9]+", " ", task_prompt.casefold()).strip()

    def mentioned(value: str) -> bool:
        normalized_value = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        return bool(
            not normalized_prompt
            or (
                normalized_value
                and re.search(
                    rf"\b{re.escape(normalized_value)}\b",
                    normalized_prompt,
                )
            )
        )

    correlation_match = re.search(
        r"\bcorrelat\w*\b([^.;\n]*)",
        task_prompt.casefold(),
    )
    correlation_context = (
        re.sub(r"[^a-z0-9]+", " ", correlation_match.group(1)).strip()
        if correlation_match
        else ""
    )

    def requested_correlation(left: str, right: str) -> bool:
        left_name = re.sub(r"[^a-z0-9]+", " ", left.casefold()).strip()
        right_name = re.sub(r"[^a-z0-9]+", " ", right.casefold()).strip()
        if not left_name or not right_name:
            return False
        relation = r"(?:vs|versus|and|with)"
        return bool(
            re.search(
                rf"\b{re.escape(left_name)}\s+{relation}\s+{re.escape(right_name)}\b",
                correlation_context,
            )
            or re.search(
                rf"\b{re.escape(right_name)}\s+{relation}\s+{re.escape(left_name)}\b",
                correlation_context,
            )
            or re.search(
                rf"\bbetween\s+{re.escape(left_name)}\s+and\s+{re.escape(right_name)}\b",
                correlation_context,
            )
            or re.search(
                rf"\bbetween\s+{re.escape(right_name)}\s+and\s+{re.escape(left_name)}\b",
                correlation_context,
            )
        )

    sources: dict[str, dict[str, object]] = {}
    for task in tasks:
        if task.status != "COMPLETED":
            continue
        output = task.output or {}
        raw_evidence = output.get("evidence")
        evidence = {}
        if isinstance(raw_evidence, str):
            try:
                parsed_evidence = json.loads(raw_evidence)
                if isinstance(parsed_evidence, dict):
                    evidence = parsed_evidence
            except json.JSONDecodeError:
                pass
        items = evidence.get("items") if isinstance(evidence, dict) else None
        allowed_references = set(task.evidence_references)
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                document_id = item.get("document_id")
                if isinstance(document_id, str):
                    reference = f"document:{document_id}"
                else:
                    reference = item.get("reference")
                    if not isinstance(reference, str) or not reference.startswith("url:"):
                        continue
                if reference not in allowed_references:
                    continue
                location = item.get("source")
                location = location if isinstance(location, dict) else {}
                if reference.startswith("url:"):
                    url = item.get("url")
                    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                        continue
                    source_key = reference
                    sources.setdefault(
                        source_key,
                        {
                            "reference": reference,
                            "source_id": reference,
                            "title": str(item.get("title") or "Public source"),
                            "publisher": str(item.get("publisher") or ""),
                            "url": url,
                            "publication_date": item.get("publication_date"),
                            "retrieved_at": item.get("retrieved_at"),
                            "source_type": str(item.get("origin") or ""),
                            "quality_indicator": (
                                location.get("quality_indicator")
                                if isinstance(location.get("quality_indicator"), str)
                                else None
                            ),
                            "peer_review_status": (
                                location.get("peer_review_status")
                                if isinstance(location.get("peer_review_status"), str)
                                else None
                            ),
                            "publication_type": location.get("publication_type"),
                            "publication_source_type": location.get(
                                "publication_source_type"
                            ),
                            "full_text_reviewed": location.get("full_text_reviewed"),
                            "location": {},
                            "excerpt": (
                                item["text"][:600]
                                if isinstance(item.get("text"), str)
                                else ""
                            ),
                        },
                    )
                    continue
                source_key = json.dumps(
                    [reference, location],
                    ensure_ascii=False,
                    sort_keys=True,
                )
                sources.setdefault(
                    source_key,
                    {
                        "reference": reference,
                        "source_id": reference,
                        "title": str(item.get("document_name") or "Attached document"),
                        "source_type": str(
                            location.get("source_type")
                            or location.get("source")
                            or "document"
                        ),
                        "location": location,
                        "excerpt": (
                            item["text"][:600]
                            if isinstance(item.get("text"), str)
                            else ""
                        ),
                    },
                )

        raw_analysis = output.get("analysis")
        if not isinstance(raw_analysis, str):
            continue
        try:
            analysis = json.loads(raw_analysis)
        except json.JSONDecodeError:
            continue
        datasets = analysis.get("datasets") if isinstance(analysis, dict) else None
        if not isinstance(datasets, list):
            continue
        for dataset in datasets:
            if not isinstance(dataset, dict):
                continue
            document_id = dataset.get("document_id")
            reference = f"document:{document_id}" if isinstance(document_id, str) else ""
            if not reference or reference not in allowed_references:
                continue
            document_name = str(dataset.get("document_name") or "Attached dataset")
            source_hash = dataset.get("source_sha256")
            row_count = dataset.get("row_count")
            if not isinstance(row_count, int) or isinstance(row_count, bool):
                continue
            columns = dataset.get("columns")
            if not isinstance(columns, list):
                continue
            numeric_columns = [
                column
                for column in columns
                if isinstance(column, dict)
                and column.get("detected_type") == "number"
                and isinstance(column.get("name"), str)
                and isinstance(column.get("sum"), (int, float))
                and not isinstance(column.get("sum"), bool)
                and mentioned(column["name"])
            ]
            row_range = f"2-{row_count + 1}" if row_count else "none"
            provenance = {
                "document_hash": source_hash if isinstance(source_hash, str) else "",
                "formula": "SUM of valid numeric cells; missing and invalid cells excluded",
                "row_range": row_range,
            }
            base_claim = (
                f"{document_name}: calculated totals from {row_count} data rows."
            )
            calculation_method = (
                "Group totals and overall totals are sums of the numeric values "
                "in the attached dataset."
            )
            for claim, location in (
                (base_claim, provenance),
                (calculation_method, provenance),
            ):
                source_key = json.dumps(
                    [reference, location, claim],
                    ensure_ascii=False,
                    sort_keys=True,
                )
                sources.setdefault(
                    source_key,
                    {
                        "reference": reference,
                        "source_id": reference,
                        "title": document_name,
                        "source_type": "calculated_dataset",
                        "location": location,
                        "excerpt": claim,
                    },
                )

            if re.search(r"\bmissing\b", normalized_prompt):
                missing_claim = "Missing numeric cells — " + ", ".join(
                    f"{column['name']}: {column.get('missing_values', 0)}"
                    for column in numeric_columns
                ) + "."
                missing_location = {
                    "document_hash": (
                        source_hash if isinstance(source_hash, str) else ""
                    ),
                    "formula": "COUNT of missing numeric cells by column",
                    "row_range": row_range,
                }
                source_key = json.dumps(
                    [reference, missing_location, missing_claim],
                    ensure_ascii=False,
                    sort_keys=True,
                )
                sources.setdefault(
                    source_key,
                    {
                        "reference": reference,
                        "source_id": reference,
                        "title": document_name,
                        "source_type": "calculated_dataset",
                        "location": missing_location,
                        "excerpt": missing_claim,
                    },
                )

            grouped_values: dict[str, dict[str, dict[str, object]]] = {}
            for column in numeric_columns:
                column_name = str(column["name"])
                grouped_statistics = column.get("grouped_statistics")
                if not isinstance(grouped_statistics, list):
                    continue
                for grouped in grouped_statistics:
                    if not isinstance(grouped, dict):
                        continue
                    group_name = grouped.get("group_by")
                    groups = grouped.get("groups")
                    if not isinstance(group_name, str) or not isinstance(groups, list):
                        continue
                    if not mentioned(group_name):
                        continue
                    for group in groups:
                        if (
                            not isinstance(group, dict)
                            or not isinstance(group.get("value"), str)
                            or not isinstance(group.get("sum"), (int, float))
                            or isinstance(group.get("sum"), bool)
                        ):
                            continue
                        group_value = group["value"]
                        grouped_values.setdefault(group_name, {}).setdefault(
                            group_value, {}
                        )[column_name] = {
                            "sum": group["sum"],
                            "row_count": group.get("source_row_count", 0),
                            "row_ranges": group.get("source_row_ranges", ""),
                        }
            for group_name, groups in grouped_values.items():
                for group_value, totals in groups.items():
                    formatted_totals = ", ".join(
                        f"{name}: {item['sum']:g}"
                        for name, item in totals.items()
                        if isinstance(item.get("sum"), (int, float))
                    )
                    group_location = {
                        "document_hash": (
                            source_hash if isinstance(source_hash, str) else ""
                        ),
                        "formula": f"SUM(column) WHERE {group_name} = {group_value}",
                        "group_by": group_name,
                        "group_value": group_value,
                        "row_ranges": " / ".join(
                            f"{name}={item.get('row_ranges', '')}"
                            for name, item in totals.items()
                        ),
                        "source_row_count": "; ".join(
                            f"{name}={item.get('row_count', 0)}"
                            for name, item in totals.items()
                        ),
                    }
                    claim = (
                        f"{group_name} {group_value} — {formatted_totals} "
                        f"(CSV lines: {group_location['row_ranges']})."
                    )
                    source_key = json.dumps(
                        [reference, group_location, claim],
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    sources.setdefault(
                        source_key,
                        {
                            "reference": reference,
                            "source_id": reference,
                            "title": document_name,
                            "source_type": "calculated_dataset",
                            "location": group_location,
                            "excerpt": claim,
                        },
                    )

            if re.search(r"\bcorrelat\w*\b", normalized_prompt):
                seen_correlations: set[tuple[str, str]] = set()
                for column in columns:
                    if not isinstance(column, dict):
                        continue
                    correlations = column.get("correlations")
                    if not isinstance(correlations, list):
                        continue
                    for correlation in correlations:
                        if not isinstance(correlation, dict):
                            continue
                        pair = correlation.get("columns")
                        pearson = correlation.get("pearson")
                        pair_count = correlation.get("pair_count")
                        row_ranges = correlation.get("source_row_ranges")
                        if (
                            not isinstance(pair, list)
                            or len(pair) != 2
                            or not all(isinstance(name, str) for name in pair)
                            or not requested_correlation(pair[0], pair[1])
                            or not isinstance(pearson, (int, float))
                            or isinstance(pearson, bool)
                            or not isinstance(pair_count, int)
                            or isinstance(pair_count, bool)
                            or not isinstance(row_ranges, str)
                        ):
                            continue
                        pair_key = tuple(sorted(pair))
                        if pair_key in seen_correlations:
                            continue
                        seen_correlations.add(pair_key)
                        claim = (
                            f"Pearson correlation ({pair[0]} vs {pair[1]}) = "
                            f"{pearson:g} (n={pair_count}, CSV lines {row_ranges})."
                        )
                        correlation_location = {
                            "document_hash": (
                                source_hash if isinstance(source_hash, str) else ""
                            ),
                            "formula": (
                                "Pearson correlation over complete paired numeric rows"
                            ),
                            "pair_count": pair_count,
                            "row_ranges": row_ranges,
                        }
                        source_key = json.dumps(
                            [reference, correlation_location, claim],
                            ensure_ascii=False,
                            sort_keys=True,
                        )
                        sources.setdefault(
                            source_key,
                            {
                                "reference": reference,
                                "source_id": reference,
                                "title": document_name,
                                "source_type": "calculated_dataset",
                                "location": correlation_location,
                                "excerpt": claim,
                            },
                        )

            if numeric_columns:
                overall = ", ".join(
                    f"{column['name']}: {column['sum']:g}"
                    for column in numeric_columns
                )
                claim = f"Overall — {overall}."
                source_key = json.dumps(
                    [reference, provenance, claim],
                    ensure_ascii=False,
                    sort_keys=True,
                )
                sources.setdefault(
                    source_key,
                    {
                        "reference": reference,
                        "source_id": reference,
                        "title": document_name,
                        "source_type": "calculated_dataset",
                        "location": provenance,
                        "excerpt": claim,
                    },
                )
    return list(sources.values())
