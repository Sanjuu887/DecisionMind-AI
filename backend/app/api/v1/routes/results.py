from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db_session
from app.dependencies.request import get_current_user
from app.models.auth import User
from app.models.decision import Decision
from app.models.results import DecisionResult
from app.models.understanding import DecisionUnderstanding
from app.models.workflows import WorkflowRun
from app.schemas.results import (
    ActionPlanUpdate,
    DecisionResultResponse,
    ApprovalUpdate,
    OutcomeUpdate,
    WhatIfRequest,
)
from app.services.decision_synthesis import synthesize_decision

router = APIRouter(prefix="/decisions", tags=["decision-results"])
SessionDependency = Annotated[Session, Depends(get_db_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]


def _owned_run(session: Session, user: User, decision_id: UUID, run_id: UUID) -> WorkflowRun:
    run = session.scalar(
        select(WorkflowRun)
        .options(selectinload(WorkflowRun.tasks))
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.decision_id == decision_id,
            WorkflowRun.owner_id == user.id,
        )
    )
    if run is None:
        from app.core.workflow_exceptions import WorkflowNotFoundError
        raise WorkflowNotFoundError("Workflow not found")
    return run


@router.post("/{decision_id}/results", response_model=DecisionResultResponse)
def generate_decision_result(
    decision_id: UUID,
    workflow_run_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    decision = session.scalar(
        select(Decision).where(Decision.id == decision_id, Decision.user_id == user.id)
    )
    if decision is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision not found")
    understanding = session.scalar(
        select(DecisionUnderstanding).where(
            DecisionUnderstanding.decision_id == decision.id
        )
    )
    if understanding is None or understanding.readiness_status != "CONFIRMED":
        from app.core.workflow_exceptions import WorkflowEligibilityError
        raise WorkflowEligibilityError(
            "The decision understanding must be explicitly confirmed before synthesis"
        )
    run = _owned_run(session, user, decision.id, workflow_run_id)
    if run.status not in {"COMPLETED", "PARTIAL"}:
        from app.core.workflow_exceptions import WorkflowConflictError
        raise WorkflowConflictError(
            "The workflow must reach COMPLETED or PARTIAL before synthesis"
        )
    payload, actions = synthesize_decision(
        decision,
        understanding,
        run,
        run.tasks,
    )
    next_version = session.scalar(
        select(func.max(DecisionResult.version)).where(
            DecisionResult.decision_id == decision.id,
            DecisionResult.workflow_run_id == run.id,
        )
    )
    next_version = int(next_version or 0) + 1
    record = DecisionResult(
        decision_id=decision.id,
        owner_id=user.id,
        workflow_run_id=run.id,
        version=next_version,
        status=payload.status,
        result_payload=payload.model_dump(mode="json"),
        action_plan=[action.model_dump(mode="json") for action in actions],
        memory_snapshot={
            "decision_id": str(decision.id),
            "workflow_run_id": str(run.id),
            "decision_question": decision.problem_statement,
            "objective": decision.desired_outcome,
            "alternatives": decision.alternatives,
            "constraints": decision.constraints,
            "assumptions": decision.assumptions,
            "result_status": payload.status,
            "recommended_alternative": payload.recommended_alternative,
        },
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return _response(record)


@router.get("/{decision_id}/results/latest", response_model=DecisionResultResponse)
def latest_decision_result(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    record = session.scalar(
        select(DecisionResult)
        .where(
            DecisionResult.decision_id == decision_id,
            DecisionResult.owner_id == user.id,
        )
        .order_by(DecisionResult.version.desc(), DecisionResult.created_at.desc())
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    return _response(record)


@router.get("/{decision_id}/results", response_model=list[DecisionResultResponse])
def list_decision_results(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> list[DecisionResultResponse]:
    records = session.scalars(
        select(DecisionResult)
        .where(
            DecisionResult.decision_id == decision_id,
            DecisionResult.owner_id == user.id,
        )
        .order_by(DecisionResult.version.desc())
    ).all()
    return [_response(record) for record in records]


@router.get("/results/{result_id}", response_model=DecisionResultResponse)
def get_decision_result(
    result_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    record = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    return _response(record)


@router.patch("/results/{result_id}/action-plan", response_model=DecisionResultResponse)
def update_action_plan(
    result_id: UUID,
    payload: ActionPlanUpdate,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    record = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    record.action_plan = [action.model_dump(mode="json") for action in payload.actions]
    session.commit()
    session.refresh(record)
    return _response(record)


@router.get("/results/{result_id}/evidence")
def result_evidence(
    result_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> dict:
    record = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    payload = record.result_payload
    return {
        "items": payload.get("evidence_and_sources", []),
        "limitations": payload.get("limitations", []),
    }


@router.patch("/results/{result_id}/approval", response_model=DecisionResultResponse)
def update_result_approval(
    result_id: UUID,
    payload: ApprovalUpdate,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    record = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    if record.status not in {"READY", "PARTIAL"}:
        from app.core.workflow_exceptions import WorkflowConflictError
        raise WorkflowConflictError("Only generated ready or partial results can be reviewed")
    record.approved = payload.approved
    record.approved_at = datetime.now(timezone.utc) if payload.approved else None
    record.memory_snapshot = {
        **record.memory_snapshot,
        "approval_status": "APPROVED" if payload.approved else "NOT_APPROVED",
    }
    session.commit()
    session.refresh(record)
    return _response(record)


@router.patch("/results/{result_id}/outcome", response_model=DecisionResultResponse)
def update_result_outcome(
    result_id: UUID,
    payload: OutcomeUpdate,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    record = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    record.outcome_status = payload.status
    record.outcome_notes = payload.notes
    record.memory_snapshot = {
        **record.memory_snapshot,
        "outcome_status": payload.status,
    }
    session.commit()
    session.refresh(record)
    return _response(record)


@router.post("/results/{result_id}/what-if")
def what_if_analysis(
    result_id: UUID,
    payload: WhatIfRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> dict:
    record = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if record is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    current = record.memory_snapshot
    alternatives = payload.changed_alternatives or current.get("alternatives", [])
    constraints = payload.changed_constraints or current.get("constraints", [])
    objective = payload.changed_objective or current.get("objective")
    result = {
        "baseline": {
            "recommended_alternative": current.get("recommended_alternative"),
            "objective": current.get("objective"),
            "constraints": current.get("constraints", []),
        },
        "scenario": {
            "alternatives": alternatives,
            "objective": objective,
            "constraints": constraints,
        },
        "limitations": [
            "This is a deterministic comparison of supplied values, not a new evidence-backed recommendation.",
        ],
    }
    return result


@router.post("/results/{result_id}/regenerate", response_model=DecisionResultResponse)
def regenerate_decision_result(
    result_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionResultResponse:
    previous = session.scalar(
        select(DecisionResult).where(
            DecisionResult.id == result_id,
            DecisionResult.owner_id == user.id,
        )
    )
    if previous is None:
        from app.core.decision_exceptions import DecisionNotFoundError
        raise DecisionNotFoundError("Decision result not found")
    return generate_decision_result(
        previous.decision_id,
        previous.workflow_run_id,
        session,
        user,
    )


def _response(record: DecisionResult) -> DecisionResultResponse:
    from app.schemas.results import DecisionResultPayload, ActionItem

    return DecisionResultResponse(
        id=record.id,
        decision_id=record.decision_id,
        workflow_run_id=record.workflow_run_id,
        version=record.version,
        status=record.status,
        result=DecisionResultPayload.model_validate(record.result_payload),
        action_plan=[
            ActionItem.model_validate(action) for action in record.action_plan
        ],
        created_at=record.created_at,
        updated_at=record.updated_at,
        approved=record.approved,
        approved_at=record.approved_at,
        outcome_status=record.outcome_status,
        outcome_notes=record.outcome_notes,
        memory_snapshot=record.memory_snapshot,
    )
