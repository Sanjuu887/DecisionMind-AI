from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.decision_exceptions import DecisionNotFoundError, DecisionStateError
from app.db.session import get_db_session
from app.dependencies.request import get_current_user
from app.models.auth import User
from app.models.decision import Decision
from app.schemas.decisions import (
    DecisionCreate,
    DecisionListResponse,
    DecisionResponse,
    DecisionSummaryResponse,
    DecisionUpdate,
)

router = APIRouter(prefix="/decisions", tags=["decisions"])
SessionDependency = Annotated[Session, Depends(get_db_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]


def _owned_decision(session: Session, user: User, decision_id: UUID) -> Decision:
    decision = session.scalar(
        select(Decision).where(
            Decision.id == decision_id,
            Decision.user_id == user.id,
        )
    )
    if decision is None:
        raise DecisionNotFoundError("Decision not found")
    return decision


@router.get("/summary", response_model=DecisionSummaryResponse)
def get_decision_summary(
    session: SessionDependency,
    user: CurrentUserDependency,
) -> DecisionSummaryResponse:
    grouped_counts = session.execute(
        select(Decision.status, func.count())
        .where(Decision.user_id == user.id)
        .group_by(Decision.status)
    ).all()
    counts = {decision_status: count for decision_status, count in grouped_counts}
    recent = session.scalars(
        select(Decision)
        .where(Decision.user_id == user.id)
        .order_by(Decision.updated_at.desc(), Decision.id.desc())
        .limit(5)
    ).all()
    return DecisionSummaryResponse(
        total=sum(counts.values()),
        drafts=counts.get("DRAFT", 0),
        submitted=counts.get("SUBMITTED", 0),
        recent_decisions=recent,
    )


@router.get("", response_model=DecisionListResponse)
def list_decisions(
    session: SessionDependency,
    user: CurrentUserDependency,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str | None, Query(max_length=200)] = None,
    decision_status: Annotated[
        Literal["DRAFT", "SUBMITTED"] | None,
        Query(alias="status"),
    ] = None,
    sort_by: Annotated[
        Literal["created_at", "updated_at", "title"],
        Query(),
    ] = "updated_at",
    sort_order: Annotated[Literal["asc", "desc"], Query()] = "desc",
) -> DecisionListResponse:
    filters = [Decision.user_id == user.id]
    if decision_status is not None:
        filters.append(Decision.status == decision_status)
    if q and q.strip():
        term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{term}%"
        filters.append(
            or_(
                Decision.title.ilike(pattern, escape="\\"),
                Decision.problem_statement.ilike(pattern, escape="\\"),
                Decision.desired_outcome.ilike(pattern, escape="\\"),
            )
        )

    total = session.scalar(select(func.count()).select_from(Decision).where(*filters)) or 0
    sort_column = {
        "created_at": Decision.created_at,
        "updated_at": Decision.updated_at,
        "title": Decision.title,
    }[sort_by]
    order_column = sort_column.asc() if sort_order == "asc" else sort_column.desc()
    items = session.scalars(
        select(Decision)
        .where(*filters)
        .order_by(order_column, Decision.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DecisionListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=(total + page_size - 1) // page_size,
    )


@router.post("", response_model=DecisionResponse, status_code=status.HTTP_201_CREATED)
def create_decision(
    payload: DecisionCreate,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> Decision:
    decision = Decision(user_id=user.id, **payload.model_dump())
    session.add(decision)
    session.commit()
    session.refresh(decision)
    return decision


@router.get("/{decision_id}", response_model=DecisionResponse)
def get_decision(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> Decision:
    return _owned_decision(session, user, decision_id)


@router.patch("/{decision_id}", response_model=DecisionResponse)
def update_decision(
    decision_id: UUID,
    payload: DecisionUpdate,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> Decision:
    decision = _owned_decision(session, user, decision_id)
    if decision.status != "DRAFT":
        raise DecisionStateError("Submitted decisions are read-only")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(decision, field, value)
    decision.updated_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(decision)
    return decision


@router.post("/{decision_id}/submit", response_model=DecisionResponse)
def submit_decision(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> Decision:
    decision = _owned_decision(session, user, decision_id)
    if decision.status != "DRAFT":
        raise DecisionStateError("Only draft decisions can be submitted")
    decision.status = "SUBMITTED"
    decision.submitted_at = datetime.now(timezone.utc)
    decision.updated_at = decision.submitted_at
    session.commit()
    session.refresh(decision)
    return decision


@router.delete("/{decision_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_decision(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> Response:
    decision = _owned_decision(session, user, decision_id)
    if decision.status != "DRAFT":
        raise DecisionStateError("Submitted decisions cannot be deleted")
    session.delete(decision)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
