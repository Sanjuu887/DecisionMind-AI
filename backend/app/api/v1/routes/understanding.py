from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.routes.intelligence import get_inference_service
from app.core.decision_exceptions import (
    DecisionNotFoundError,
    DecisionStateError,
    UnderstandingNotFoundError,
)
from app.db.session import get_db_session
from app.dependencies.request import get_current_user
from app.models.auth import User
from app.models.decision import Decision
from app.models.documents import DecisionDocument, KnowledgeDocument
from app.models.understanding import (
    DecisionUnderstanding,
    FollowUpAnswer,
    FollowUpQuestion,
)
from app.schemas.understanding import (
    AnswerRequest,
    ConfirmRequest,
    ContextUpdateRequest,
    GapResponse,
    QuestionResponse,
    ReadinessResponse,
    UnderstandingResponse,
    VersionRequest,
)
from app.services.intelligence import InferenceService
from app.services.semantic_understanding import (
    SemanticReview,
    generate_semantic_followups,
)
from app.services.understanding import (
    answer_question,
    confirm_understanding,
    get_readiness,
    get_understanding,
    reassess_understanding,
    skip_question,
    start_understanding,
    update_context,
)

router = APIRouter(
    prefix="/decisions/{decision_id}/understanding",
    tags=["problem-understanding"],
)
SessionDependency = Annotated[Session, Depends(get_db_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]
InferenceDependency = Annotated[InferenceService, Depends(get_inference_service)]


def _decision_context(
    session: Session,
    user: User,
    decision_id: UUID,
    changes: dict[str, object] | None = None,
) -> dict[str, object]:
    decision = session.scalar(
        select(Decision).where(
            Decision.id == decision_id,
            Decision.user_id == user.id,
        )
    )
    if decision is None:
        raise DecisionNotFoundError("Decision not found")
    if decision.status != "DRAFT":
        raise DecisionStateError("Understanding is available only for draft decisions")
    context: dict[str, object] = {
        "title": decision.title,
        "problem_statement": decision.problem_statement,
        "actual_decision": None,
        "desired_outcome": decision.desired_outcome,
        "context": decision.context,
        "alternatives": decision.alternatives,
        "constraints": decision.constraints,
        "resources": decision.resources,
        "assumptions": decision.assumptions,
        "assumptions_acknowledged": decision.assumptions_acknowledged,
        "known_evidence": decision.known_evidence,
        "domain_override": decision.domain_override,
    }
    context["attached_files"] = [
        {"filename": filename, "kind": category}
        for filename, category in session.execute(
            select(
                KnowledgeDocument.original_filename,
                KnowledgeDocument.category,
            )
            .join(
                DecisionDocument,
                DecisionDocument.knowledge_document_id == KnowledgeDocument.id,
            )
            .where(
                DecisionDocument.decision_id == decision_id,
                DecisionDocument.owner_id == user.id,
                KnowledgeDocument.owner_id == user.id,
            )
        ).all()
    ]
    understanding = session.scalar(
        select(DecisionUnderstanding).where(
            DecisionUnderstanding.decision_id == decision_id
        )
    )
    actual_override = (
        (understanding.user_overrides or {}).get("actual_decision")
        if understanding is not None
        else None
    )
    if actual_override:
        context["actual_decision"] = actual_override
    elif len(decision.alternatives) >= 2:
        context["actual_decision"] = f"Choose between {', '.join(decision.alternatives)}"
    if changes:
        context.update(changes)
    return context


def _question_history(
    session: Session, decision_id: UUID
) -> list[dict[str, object]]:
    understanding = session.scalar(
        select(DecisionUnderstanding).where(
            DecisionUnderstanding.decision_id == decision_id
        )
    )
    if understanding is None:
        return []
    questions = session.scalars(
        select(FollowUpQuestion)
        .where(FollowUpQuestion.understanding_id == understanding.id)
        .order_by(FollowUpQuestion.created_at, FollowUpQuestion.id)
    ).all()
    answer_by_question = {
        answer.question_id: answer.answer_value
        for answer in session.scalars(
            select(FollowUpAnswer).where(
                FollowUpAnswer.question_id.in_(
                    [question.id for question in questions] or [UUID(int=0)]
                )
            )
        ).all()
    }
    return [
        {
            "question_text": question.question_text,
            "status": question.status,
            "answer": answer_by_question.get(question.id),
        }
        for question in questions[-30:]
    ]


async def _semantic_review(
    session: Session,
    user: User,
    decision_id: UUID,
    inference: InferenceService,
    *,
    changes: dict[str, object] | None = None,
    latest_response: dict[str, object] | None = None,
) -> SemanticReview:
    context = _decision_context(session, user, decision_id, changes)
    history = _question_history(session, decision_id)
    if latest_response:
        history.append(latest_response)
    return await generate_semantic_followups(inference, context, history)


@router.post("", response_model=UnderstandingResponse)
async def start_or_get_understanding(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: InferenceDependency,
) -> UnderstandingResponse:
    exists = session.scalar(
        select(DecisionUnderstanding.id).where(
            DecisionUnderstanding.decision_id == decision_id
        )
    )
    if exists is not None:
        return start_understanding(session, user, decision_id)
    review = await _semantic_review(session, user, decision_id, inference)
    return start_understanding(
        session,
        user,
        decision_id,
        semantic_questions=review.questions,
        semantic_review_available=review.available,
        attachment_guidance=review.attachments,
        suggested_fields=review.suggested_fields,
    )


@router.get("", response_model=UnderstandingResponse)
def read_understanding(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> UnderstandingResponse:
    return get_understanding(session, user, decision_id)


@router.get("/gaps", response_model=list[GapResponse])
def list_unresolved_gaps(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> list[GapResponse]:
    result = get_understanding(session, user, decision_id)
    return [gap for gap in result.gaps if gap.status != "RESOLVED"]


@router.get("/questions", response_model=list[QuestionResponse])
def list_pending_questions(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> list[QuestionResponse]:
    result = get_understanding(session, user, decision_id)
    pending_gap_ids = {
        gap.id for gap in result.gaps if gap.status == "OPEN"
    }
    return [
        question
        for question in result.questions
        if question.status == "PENDING" and question.gap_id in pending_gap_ids
    ]


@router.get("/readiness", response_model=ReadinessResponse)
def read_readiness(
    decision_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> ReadinessResponse:
    return get_readiness(session, user, decision_id)


@router.patch("/context", response_model=UnderstandingResponse)
async def edit_context(
    decision_id: UUID,
    payload: ContextUpdateRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: InferenceDependency,
) -> UnderstandingResponse:
    changes = payload.model_dump(
        exclude={"expected_version", "actual_decision"},
        exclude_unset=True,
    )
    if "actual_decision" in payload.model_fields_set:
        changes["actual_decision"] = payload.actual_decision
    review = await _semantic_review(
        session,
        user,
        decision_id,
        inference,
        changes=changes,
    )
    return update_context(
        session,
        user,
        decision_id,
        payload,
        semantic_questions=review.questions,
        semantic_review_available=review.available,
        attachment_guidance=review.attachments,
        suggested_fields=review.suggested_fields,
    )


@router.post("/reassess", response_model=UnderstandingResponse)
async def reassess(
    decision_id: UUID,
    payload: VersionRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: InferenceDependency,
) -> UnderstandingResponse:
    review = await _semantic_review(session, user, decision_id, inference)
    return reassess_understanding(
        session,
        user,
        decision_id,
        payload.expected_version,
        semantic_questions=review.questions,
        semantic_review_available=review.available,
        attachment_guidance=review.attachments,
        suggested_fields=review.suggested_fields,
    )


@router.post("/confirm", response_model=UnderstandingResponse)
def confirm(
    decision_id: UUID,
    payload: ConfirmRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> UnderstandingResponse:
    return confirm_understanding(
        session, user, decision_id, payload.expected_version
    )


@router.post("/questions/{question_id}/answer", response_model=UnderstandingResponse)
async def submit_answer(
    decision_id: UUID,
    question_id: UUID,
    payload: AnswerRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: InferenceDependency,
) -> UnderstandingResponse:
    context = _decision_context(session, user, decision_id)
    question = session.scalar(
        select(FollowUpQuestion)
        .join(
            DecisionUnderstanding,
            FollowUpQuestion.understanding_id == DecisionUnderstanding.id,
        )
        .where(
            DecisionUnderstanding.decision_id == decision_id,
            FollowUpQuestion.id == question_id,
        )
    )
    if question is None:
        raise UnderstandingNotFoundError("Question not found")
    context["latest_answer"] = {
        "question": question.question_text,
        "answer": payload.value,
    }
    review = await generate_semantic_followups(
        inference,
        context,
        _question_history(session, decision_id),
    )
    return answer_question(
        session,
        user,
        decision_id,
        question_id,
        payload.expected_version,
        payload.value,
        semantic_questions=review.questions,
        semantic_review_available=review.available,
        attachment_guidance=review.attachments,
    )


@router.post("/questions/{question_id}/skip", response_model=UnderstandingResponse)
async def skip_optional_question(
    decision_id: UUID,
    question_id: UUID,
    payload: VersionRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: InferenceDependency,
) -> UnderstandingResponse:
    context = _decision_context(session, user, decision_id)
    question = session.scalar(
        select(FollowUpQuestion)
        .join(
            DecisionUnderstanding,
            FollowUpQuestion.understanding_id == DecisionUnderstanding.id,
        )
        .where(
            DecisionUnderstanding.decision_id == decision_id,
            FollowUpQuestion.id == question_id,
        )
    )
    if question is None:
        raise UnderstandingNotFoundError("Question not found")
    review = await generate_semantic_followups(
        inference,
        context,
        [
            *_question_history(session, decision_id),
            {
                "question_text": question.question_text,
                "status": "SKIPPED",
                "answer": None,
            },
        ],
    )
    return skip_question(
        session,
        user,
        decision_id,
        question_id,
        payload.expected_version,
        semantic_questions=review.questions,
        semantic_review_available=review.available,
        attachment_guidance=review.attachments,
    )
