from __future__ import annotations

import logging
from functools import lru_cache
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.routes.agent_factory import get_capability_registry
from app.api.v1.routes.documents import get_local_storage
from app.core.agent_exceptions import (
    CapabilityUnavailableError,
    UnknownCapabilityRequestError,
)
from app.core.config import get_settings
from app.core.exceptions import MetaAgentPlanningUnavailableError
from app.db.session import get_db_session, get_session_factory
from app.dependencies.request import get_current_user
from app.models.auth import User
from app.models.decision import Decision
from app.models.documents import KnowledgeDocument
from app.models.tasks import GeneralTask
from app.schemas.tasks import (
    GeneralTaskConversation,
    GeneralTaskCreateRequest,
    GeneralTaskDocumentUpdate,
    GeneralTaskListResponse,
    GeneralTaskMessageRequest,
    GeneralTaskPlanResponse,
    GeneralTaskResponse,
    TaskQuestionActionRequest,
    TaskQuestionAnswerRequest,
)
from app.services.agent_factory import AgentFactory
from app.services.analysis import analyze_uploaded_dataset
from app.services.capability_registry import (
    WORKFLOW_USER_PERMISSION_GRANTS,
    CapabilityRegistry,
)
from app.services.documents import read_processed_artifact
from app.services.intelligence import (
    InferenceService,
    InferenceUnavailableError,
    OllamaProvider,
)
from app.services.meta_agent import MetaAgentPlan, MetaAgentPlanner, PlannedAgent
from app.services.qdrant import get_qdrant_client
from app.services.rag import EvidenceRetrieval
from app.services.reranking import LocalCrossEncoderReranker
from app.services.research import (
    TavilyResearchProvider,
    configured_research_provider,
    retrieve_public_sources,
)
from app.services.research_usage import (
    ResearchCreditLimitReached,
    reserve_tavily_credit,
)
from app.services.task_conversation import (
    add_message,
    add_questions,
    mark_required_attachments_received,
    new_task_conversation,
    preserve_task_result,
)
from app.services.task_intent import TaskIntentClassifier
from app.storage.local import LocalFileStorage

router = APIRouter(prefix="/intelligence", tags=["intelligence"])
logger = logging.getLogger("decisionmind.intelligence")
SessionDependency = Annotated[Session, Depends(get_db_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]
CapabilityRegistryDependency = Annotated[
    CapabilityRegistry, Depends(get_capability_registry)
]


def _get_owned_general_task(
    session: Session,
    user: User,
    task_id: UUID,
    *,
    lock: bool = False,
) -> GeneralTask:
    statement = select(GeneralTask).where(
        GeneralTask.id == task_id,
        GeneralTask.owner_id == user.id,
    )
    if lock:
        statement = statement.with_for_update()
    task = session.scalar(statement)
    if task is None:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Task not found")
    return task


def _task_conversation(task: GeneralTask) -> GeneralTaskConversation:
    return GeneralTaskConversation.model_validate(task.conversation or {})


def _task_has_required_dataset(session: Session, task: GeneralTask) -> bool:
    if task.intent.get("attachment_need") != "REQUIRED" or not task.document_ids:
        return False
    document_ids = [UUID(document_id) for document_id in task.document_ids]
    return (
        session.scalar(
            select(KnowledgeDocument.id).where(
                KnowledgeDocument.id.in_(document_ids),
                KnowledgeDocument.owner_id == task.owner_id,
                KnowledgeDocument.category == "DATASET",
                KnowledgeDocument.processing_status == "READY",
            )
        )
        is not None
    )


def _check_conversation_revision(
    conversation: GeneralTaskConversation,
    expected_revision: int,
) -> None:
    if conversation.revision != expected_revision:
        raise HTTPException(
            status_code=409,
            detail="The conversation changed. Reload the task and try again.",
        )


def _ensure_task_accepts_clarification(task: GeneralTask) -> None:
    if task.status not in {"READY", "NEEDS_INPUT"}:
        raise HTTPException(
            status_code=409,
            detail="Clarifications can only be changed before task execution begins.",
        )


async def _reassess_general_task(
    session: Session,
    task: GeneralTask,
    conversation: GeneralTaskConversation,
    inference: InferenceService,
    registry: CapabilityRegistry,
    *,
    include_optional_questions: bool = True,
) -> None:
    intent = await TaskIntentClassifier(inference, registry).classify(
        task.prompt,
        task.additional_context,
        has_attached_documents=bool(task.document_ids),
    )
    if intent.task_type == "COMPARISON" and len(intent.alternatives) < 2:
        answered_options = next(
            (
                question.answer
                for question in conversation.questions
                if question.status == "ANSWERED"
                and question.information_gap == "the two options you want compared"
                and question.answer
            ),
            None,
        )
        if answered_options:
            alternatives = TaskIntentClassifier.extract_alternatives(
                f"Compare {answered_options}"
            )
            if len(alternatives) == 2:
                intent = intent.model_copy(update={"alternatives": alternatives})
    task.intent = intent.model_dump(mode="json")
    add_questions(
        conversation,
        task.id,
        intent,
        has_required_dataset=_task_has_required_dataset(session, task),
        has_attached_documents=bool(task.document_ids),
        include_optional=include_optional_questions,
    )
    if intent.attachment_need == "REQUIRED" and not _task_has_required_dataset(
        session, task
    ):
        task.status = "NEEDS_INPUT"
    elif task.status == "NEEDS_INPUT":
        task.status = "READY"


@lru_cache(maxsize=1)
def get_inference_service() -> InferenceService:
    settings = get_settings()
    return InferenceService(OllamaProvider(settings), settings)


@router.get("/status")
async def intelligence_status(
    _: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
) -> dict[str, object]:
    return await inference.status()


class MetaAgentPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_capabilities: list[str] | None = Field(default=None, max_length=30)

    @field_validator("requested_capabilities")
    @classmethod
    def require_unique_capabilities(cls, values: list[str] | None) -> list[str] | None:
        if values is not None and len(values) != len(set(values)):
            raise ValueError("Requested capabilities must be unique")
        return values


class ResearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=5, ge=1, le=10)


class RetrievalRequest(BaseModel):
    decision_id: UUID
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=8, ge=1, le=20)


@router.post("/retrieval")
async def retrieve_evidence(
    payload: RetrievalRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
) -> dict[str, object]:
    decision = session.get(Decision, payload.decision_id)
    if decision is None or decision.user_id != user.id:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Decision not found")
    from app.models.documents import DecisionDocument

    attached_ids = session.scalars(
        select(DecisionDocument.knowledge_document_id).where(
            DecisionDocument.decision_id == decision.id,
            DecisionDocument.owner_id == user.id,
        )
    ).all()
    settings = get_settings()
    rag = EvidenceRetrieval(
        get_qdrant_client(),
        inference,
        reranker=LocalCrossEncoderReranker(
            settings.reranker_model,
            settings.reranker_enabled,
        ),
        reranker_top_k=settings.reranker_top_k,
        reranker_final_limit=settings.reranker_final_limit,
    )
    evidence = await rag.retrieve(
        user.id,
        decision.id,
        attached_ids,
        payload.query,
        payload.limit,
    )
    limitations = list(rag.limitations)
    if not evidence:
        limitations.append("No relevant indexed evidence was found.")
    return {
        "items": [item.model_payload() for item in evidence],
        "limitations": list(dict.fromkeys(limitations)),
    }


@router.post("/documents/{document_id}/index")
async def index_document(
    document_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
    inference: Annotated[InferenceService, Depends(get_inference_service)],
) -> dict[str, object]:
    document = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.owner_id == user.id,
            KnowledgeDocument.category == "DOCUMENT",
        )
    )
    if document is None:
        from app.core.decision_exceptions import KnowledgeDocumentNotFoundError

        raise KnowledgeDocumentNotFoundError("Document not found")
    if document.processing_status != "READY" or not document.artifact_key:
        from app.core.decision_exceptions import KnowledgeDocumentProcessingError

        raise KnowledgeDocumentProcessingError("The document is not ready")
    try:
        status = await inference.status()
    except InferenceUnavailableError:
        document.vector_index_status = "NOT_CONFIGURED"
        session.commit()
        return {
            "status": "NOT_CONFIGURED",
            "indexed_chunks": 0,
            "reason": "Ollama is unavailable; the document remains stored but unindexed.",
        }
    if not status.get("embedding_model_available"):
        document.vector_index_status = "NOT_CONFIGURED"
        session.commit()
        return {
            "status": "NOT_CONFIGURED",
            "indexed_chunks": 0,
            "reason": "The configured BGE-M3 embedding model is unavailable in Ollama.",
        }
    artifact = read_processed_artifact(storage, document.artifact_key)
    chunks = artifact.get("chunks")
    if not isinstance(chunks, list):
        raise ValueError("The processed document has no text chunks")
    rag = EvidenceRetrieval(get_qdrant_client(), inference)
    document.vector_index_status = "PENDING"
    session.commit()
    try:
        count = await rag.index_document(
            user.id,
            document.id,
            document.original_filename,
            document.sha256,
            chunks,
        )
        if count <= 0:
            document.vector_index_status = "FAILED"
            session.commit()
            return {
                "status": "FAILED",
                "indexed_chunks": 0,
                "reason": "No indexable text chunks were produced.",
            }
        document.vector_index_status = "INDEXED"
        session.commit()
        return {"status": "INDEXED", "indexed_chunks": count}
    except Exception as exc:
        logger.exception(
            "Document vector indexing failed",
            extra={
                "document_id": str(document.id),
                "error_type": type(exc).__name__,
            },
        )
        document.vector_index_status = "FAILED"
        session.commit()
        return {
            "status": "FAILED",
            "indexed_chunks": 0,
            "reason": "Vector indexing failed.",
        }


@router.post("/research")
async def research(
    payload: ResearchRequest,
    _: CurrentUserDependency,
) -> dict[str, object]:
    settings = get_settings()
    provider = configured_research_provider(
        enabled=settings.research_enabled,
        endpoint_url=(
            str(settings.research_provider_url)
            if settings.research_provider_url is not None
            else None
        ),
        tavily_api_key=(
            settings.tavily_api_key.get_secret_value()
            if settings.tavily_api_key is not None
            else None
        ),
        timeout_seconds=settings.ollama_timeout_seconds,
    )
    if provider is None:
        limitation = (
            "Public web research is disabled by server configuration."
            if not settings.research_enabled
            else "Tavily is the configured general web provider, but its API key is missing."
        )
        return {
            "provider": "unavailable",
            "sources": [],
            "limitations": [limitation],
        }
    if isinstance(provider, TavilyResearchProvider):
        try:
            reserve_tavily_credit(
                get_session_factory(),
                settings.tavily_monthly_credit_limit,
            )
        except ResearchCreditLimitReached as exc:
            return {
                "provider": type(provider).__name__,
                "sources": [],
                "limitations": [str(exc)],
            }
    sources, limitations = await retrieve_public_sources(
        provider,
        payload.query,
        limit=payload.limit,
    )
    return {
        "provider": type(provider).__name__,
        "sources": [source.model_payload() for source in sources],
        "limitations": limitations,
    }


@router.get("/tasks", response_model=GeneralTaskListResponse)
def list_general_tasks(
    session: SessionDependency,
    user: CurrentUserDependency,
) -> GeneralTaskListResponse:
    tasks = session.scalars(
        select(GeneralTask)
        .where(GeneralTask.owner_id == user.id)
        .order_by(GeneralTask.created_at.desc(), GeneralTask.id.desc())
    ).all()
    items = [GeneralTaskResponse.model_validate(task) for task in tasks]
    return GeneralTaskListResponse(items=items, total=len(items))


@router.post("/tasks", response_model=GeneralTaskResponse, status_code=201)
async def create_general_task(
    payload: GeneralTaskCreateRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskResponse:
    documents = []
    if payload.document_ids:
        documents = session.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id.in_(payload.document_ids),
                KnowledgeDocument.owner_id == user.id,
                KnowledgeDocument.processing_status == "READY",
            )
        ).all()
        if len(documents) != len(payload.document_ids):
            from app.core.decision_exceptions import KnowledgeDocumentNotFoundError

            raise KnowledgeDocumentNotFoundError(
                "One or more available documents could not be found"
            )
    intent = await TaskIntentClassifier(inference, registry).classify(
        payload.prompt,
        payload.additional_context,
        has_attached_documents=bool(documents),
    )
    required_dataset_missing = intent.attachment_need == "REQUIRED" and not any(
        document.category == "DATASET" for document in documents
    )
    status_value = "NEEDS_INPUT" if required_dataset_missing else "READY"
    task_id = uuid4()
    task = GeneralTask(
        id=task_id,
        owner_id=user.id,
        prompt=payload.prompt,
        additional_context=payload.additional_context,
        intent=intent.model_dump(mode="json"),
        conversation=new_task_conversation(
            task_id,
            payload.prompt,
            intent,
            has_required_dataset=any(
                document.category == "DATASET" for document in documents
            ),
            has_attached_documents=bool(documents),
        ).model_dump(mode="json"),
        document_ids=[str(document.id) for document in documents],
        status=status_value,
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.get("/tasks/{task_id}", response_model=GeneralTaskResponse)
def get_general_task(
    task_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> GeneralTaskResponse:
    task = session.scalar(
        select(GeneralTask).where(
            GeneralTask.id == task_id,
            GeneralTask.owner_id == user.id,
        )
    )
    if task is None:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Task not found")
    return GeneralTaskResponse.model_validate(task)


@router.put(
    "/tasks/{task_id}/documents",
    response_model=GeneralTaskResponse,
)
def update_general_task_documents(
    task_id: UUID,
    payload: GeneralTaskDocumentUpdate,
    session: SessionDependency,
    user: CurrentUserDependency,
) -> GeneralTaskResponse:
    task = session.scalar(
        select(GeneralTask)
        .where(GeneralTask.id == task_id, GeneralTask.owner_id == user.id)
        .with_for_update()
    )
    if task is None:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Task not found")
    documents = session.scalars(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id.in_(payload.document_ids),
            KnowledgeDocument.owner_id == user.id,
            KnowledgeDocument.processing_status == "READY",
        )
    ).all()
    if len(documents) != len(payload.document_ids):
        from app.core.decision_exceptions import KnowledgeDocumentNotFoundError

        raise KnowledgeDocumentNotFoundError(
            "One or more available documents could not be found"
        )
    task.document_ids = [str(document.id) for document in documents]
    required_dataset_missing = task.intent.get(
        "attachment_need"
    ) == "REQUIRED" and not any(
        document.category == "DATASET" for document in documents
    )
    task.status = (
        "NEEDS_INPUT"
        if required_dataset_missing
        else "PLANNED"
        if task.agent_team_specification is not None
        else "READY"
    )
    conversation = _task_conversation(task)
    if mark_required_attachments_received(
        conversation,
        [
            document.original_filename
            for document in documents
            if document.category == "DATASET"
        ],
    ):
        conversation.revision += 1
        task.conversation = conversation.model_dump(mode="json")
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.post(
    "/tasks/{task_id}/plan",
    response_model=GeneralTaskPlanResponse,
)
async def plan_general_task(
    task_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskPlanResponse:
    task = session.scalar(
        select(GeneralTask)
        .where(GeneralTask.id == task_id, GeneralTask.owner_id == user.id)
        .with_for_update()
    )
    if task is None:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Task not found")
    if task.status == "NEEDS_INPUT":
        raise HTTPException(
            status_code=409,
            detail="Add the required documents before planning this task.",
        )
    conversation = _task_conversation(task)
    if any(
        question.required and question.status == "PENDING"
        for question in conversation.questions
    ):
        raise HTTPException(
            status_code=409,
            detail="Resolve the required task question before planning.",
        )
    skipped_optional_questions = []
    for question in conversation.questions:
        if question.status == "PENDING" and not question.required:
            question.status = "SKIPPED"
            skipped_optional_questions.append(question)
    if skipped_optional_questions:
        for question in skipped_optional_questions:
            add_message(
                conversation,
                "ASSISTANT",
                "STATUS",
                f"I’ll proceed without this optional detail: {question.information_gap}.",
                question_id=question.id,
            )
        conversation.revision += 1
        task.conversation = conversation.model_dump(mode="json")
    intent = task.intent
    requested = intent.get("required_capabilities", [])
    if not isinstance(requested, list) or not requested:
        raise CapabilityUnavailableError(
            "No implemented capabilities were selected for this task"
        )
    context = {
        "task_id": str(task.id),
        "task_type": intent.get("task_type"),
        "complexity": intent.get("complexity"),
        "domains": intent.get("domains", []),
        "task_title": intent.get("title"),
        "problem_statement": task.prompt,
        "additional_context": task.additional_context,
        "task_intent": intent,
        "document_ids": task.document_ids,
    }
    try:
        if intent.get("output_type") == "Direct answer":
            plan = MetaAgentPlan(
                team_name="Direct answer",
                agents=[
                    PlannedAgent(
                        agent_id="result-synthesizer",
                        display_name="Direct Answer",
                        role="Knowledge Assistant",
                        responsibility=(
                            "Answer the user's factual question directly and clearly."
                        ),
                        objective=(
                            "Provide an accurate explanation without restating the request."
                        ),
                        task_scope=[
                            "Use general knowledge for stable facts and disclose uncertainty."
                        ],
                        required_capabilities=["local_llm_reasoning"],
                        execution_priority=100,
                    )
                ],
            )
        else:
            plan = await MetaAgentPlanner(inference).plan(context, requested)
            if intent.get("task_type") == "DATA_ANALYSIS":
                for agent in plan.agents:
                    if (
                        "dataset_analysis" in agent.required_capabilities
                        and "local_llm_reasoning" in agent.required_capabilities
                    ):
                        agent.required_capabilities = [
                            capability
                            for capability in agent.required_capabilities
                            if capability != "local_llm_reasoning"
                        ]
            if len(plan.agents) >= 20:
                raise RuntimeError(
                    "The specialist plan has no room for a final result synthesizer."
                )
            agent_ids = {agent.agent_id for agent in plan.agents}
            synthesizer_id = "result-synthesizer"
            while synthesizer_id in agent_ids:
                synthesizer_id += "-final"
            plan.agents.append(
                PlannedAgent(
                    agent_id=synthesizer_id,
                    display_name="Result Synthesizer",
                    role="DecisionMind Result Analyst",
                    responsibility=(
                        "Synthesize completed specialist findings into the user-facing result."
                    ),
                    objective=(
                        "Answer the original task directly, preserve disagreements, and state "
                        "evidence limits without inventing facts or sources."
                    ),
                    task_scope=[
                        "Use the original request and persisted prerequisite outputs.",
                        "Include next steps only when they help complete the requested task.",
                        "Cite only exact reference identifiers present in retrieved evidence items.",
                        "Do not present a source reference as proof that its content supports a claim.",
                    ],
                    required_capabilities=["local_llm_reasoning"],
                    dependencies=[agent.agent_id for agent in plan.agents],
                    execution_priority=100,
                )
            )
    except RuntimeError as exc:
        raise MetaAgentPlanningUnavailableError(
            "Automatic team planning is unavailable. Check that the local inference service is running, then try again."
        ) from exc
    try:
        team = plan.to_team_specification(registry)
        AgentFactory(registry).validate_specification(
            team,
            WORKFLOW_USER_PERMISSION_GRANTS,
        )
    except (ValueError, ValidationError) as exc:
        raise MetaAgentPlanningUnavailableError(
            "Automatic team planning returned an invalid execution plan."
        ) from exc
    task.agent_team_specification = team.model_dump(mode="json")
    task.status = "PLANNED"
    session.commit()
    session.refresh(task)
    return GeneralTaskPlanResponse(
        task=GeneralTaskResponse.model_validate(task),
        team=team.model_dump(mode="json"),
    )


@router.post(
    "/tasks/{task_id}/questions/{question_id}/answer",
    response_model=GeneralTaskResponse,
)
async def answer_general_task_question(
    task_id: UUID,
    question_id: UUID,
    payload: TaskQuestionAnswerRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskResponse:
    task = _get_owned_general_task(session, user, task_id, lock=True)
    _ensure_task_accepts_clarification(task)
    conversation = _task_conversation(task)
    _check_conversation_revision(conversation, payload.expected_revision)
    question = next(
        (item for item in conversation.questions if item.id == question_id),
        None,
    )
    if question is None:
        from app.core.decision_exceptions import UnderstandingNotFoundError

        raise UnderstandingNotFoundError("Task question not found")
    if question.answer_kind == "FILE":
        raise HTTPException(
            status_code=409,
            detail="Upload the required task file to satisfy this question.",
        )
    question.status = "ANSWERED"
    question.answer = payload.answer
    context_prefix = f"Clarification for {question.context_key}:"
    flat_answer = " ".join(payload.answer.splitlines())
    context_entry = f"{context_prefix} {question.information_gap}: {flat_answer}"
    existing_context = task.additional_context or ""
    retained_context = "\n".join(
        line
        for line in existing_context.splitlines()
        if not line.startswith(context_prefix)
    )
    updated_context = (
        f"{retained_context.rstrip()}\n{context_entry}".strip()
        if retained_context.strip()
        else context_entry
    )
    if len(updated_context) > 8000:
        raise HTTPException(
            status_code=422,
            detail="The task context is full. Start a new task to add more detail.",
        )
    task.additional_context = updated_context
    prior_answers = [
        message
        for message in conversation.messages
        if message.question_id == question.id
        and message.role == "USER"
        and message.kind == "CLARIFICATION"
    ]
    if prior_answers:
        prior_answers[-1].content = payload.answer
        conversation.messages = [
            message
            for message in conversation.messages
            if message not in prior_answers[:-1]
        ]
    else:
        add_message(
            conversation,
            "USER",
            "CLARIFICATION",
            payload.answer,
            question_id=question.id,
        )
    await _reassess_general_task(session, task, conversation, inference, registry)
    add_message(
        conversation,
        "ASSISTANT",
        "STATUS",
        "Your clarification has been added and the remaining questions were reassessed.",
    )
    conversation.revision += 1
    task.conversation = conversation.model_dump(mode="json")
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.post(
    "/tasks/{task_id}/questions/{question_id}/skip",
    response_model=GeneralTaskResponse,
)
async def skip_general_task_question(
    task_id: UUID,
    question_id: UUID,
    payload: TaskQuestionActionRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskResponse:
    task = _get_owned_general_task(session, user, task_id, lock=True)
    _ensure_task_accepts_clarification(task)
    conversation = _task_conversation(task)
    _check_conversation_revision(conversation, payload.expected_revision)
    question = next(
        (item for item in conversation.questions if item.id == question_id),
        None,
    )
    if question is None:
        from app.core.decision_exceptions import UnderstandingNotFoundError

        raise UnderstandingNotFoundError("Task question not found")
    if question.required:
        raise HTTPException(
            status_code=409,
            detail="This required question cannot be skipped.",
        )
    if question.status != "PENDING":
        raise HTTPException(
            status_code=409,
            detail="This question is no longer pending.",
        )

    question.status = "SKIPPED"
    add_message(
        conversation,
        "ASSISTANT",
        "STATUS",
        f"I’ll continue without this optional detail: {question.information_gap}.",
        question_id=question.id,
    )
    await _reassess_general_task(
        session,
        task,
        conversation,
        inference,
        registry,
        include_optional_questions=False,
    )
    conversation.revision += 1
    task.conversation = conversation.model_dump(mode="json")
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.post(
    "/tasks/{task_id}/questions/skip-optional",
    response_model=GeneralTaskResponse,
)
async def skip_optional_general_task_questions(
    task_id: UUID,
    payload: TaskQuestionActionRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskResponse:
    task = _get_owned_general_task(session, user, task_id, lock=True)
    _ensure_task_accepts_clarification(task)
    conversation = _task_conversation(task)
    _check_conversation_revision(conversation, payload.expected_revision)
    pending = [
        question
        for question in conversation.questions
        if question.status == "PENDING" and not question.required
    ]
    if not pending:
        raise HTTPException(
            status_code=409, detail="There are no optional questions to skip."
        )
    for question in pending:
        question.status = "SKIPPED"
        add_message(
            conversation,
            "ASSISTANT",
            "STATUS",
            f"I’ll proceed without this optional detail: {question.information_gap}.",
            question_id=question.id,
        )
    await _reassess_general_task(
        session,
        task,
        conversation,
        inference,
        registry,
        include_optional_questions=False,
    )
    conversation.revision += 1
    task.conversation = conversation.model_dump(mode="json")
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.post(
    "/tasks/{task_id}/reassess",
    response_model=GeneralTaskResponse,
)
async def reassess_general_task(
    task_id: UUID,
    payload: TaskQuestionActionRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskResponse:
    task = _get_owned_general_task(session, user, task_id, lock=True)
    _ensure_task_accepts_clarification(task)
    conversation = _task_conversation(task)
    _check_conversation_revision(conversation, payload.expected_revision)
    await _reassess_general_task(session, task, conversation, inference, registry)
    add_message(
        conversation,
        "ASSISTANT",
        "STATUS",
        "I reassessed the task using the information currently available.",
    )
    conversation.revision += 1
    task.conversation = conversation.model_dump(mode="json")
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.post(
    "/tasks/{task_id}/messages",
    response_model=GeneralTaskResponse,
)
async def continue_general_task_conversation(
    task_id: UUID,
    payload: GeneralTaskMessageRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> GeneralTaskResponse:
    task = _get_owned_general_task(session, user, task_id, lock=True)
    if task.status in {"PENDING", "RUNNING"}:
        raise HTTPException(
            status_code=409,
            detail="Wait for the current task execution to finish before continuing.",
        )
    conversation = _task_conversation(task)
    _check_conversation_revision(conversation, payload.expected_revision)
    existing_context = task.additional_context or ""
    context_entry = f"Follow-up request: {payload.content}"
    updated_context = (
        f"{existing_context.rstrip()}\n{context_entry}".strip()
        if existing_context
        else context_entry
    )
    if len(updated_context) > 8000:
        raise HTTPException(
            status_code=422,
            detail="The task context is full. Start a new task to add more detail.",
        )
    if task.result is not None:
        try:
            preserve_task_result(
                conversation,
                str(task.intent.get("task_type", "PROBLEM_SOLVING")),
                str(task.intent.get("title", "Previous result")),
                task.result,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    task.additional_context = updated_context
    task.result = None
    task.agent_team_specification = None
    task.status = "READY"
    add_message(conversation, "USER", "FOLLOW_UP", payload.content)
    await _reassess_general_task(session, task, conversation, inference, registry)
    add_message(
        conversation,
        "ASSISTANT",
        "STATUS",
        "Your follow-up has been added. Review any new questions, then run the updated task.",
    )
    conversation.revision += 1
    task.conversation = conversation.model_dump(mode="json")
    session.commit()
    session.refresh(task)
    return GeneralTaskResponse.model_validate(task)


@router.post("/documents/{document_id}/analysis")
def analyze_document(
    document_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> dict[str, object]:
    document = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.owner_id == user.id,
            KnowledgeDocument.category == "DATASET",
        )
    )
    if document is None:
        from app.core.decision_exceptions import KnowledgeDocumentNotFoundError

        raise KnowledgeDocumentNotFoundError("Dataset not found")
    if document.processing_status != "READY":
        from app.core.decision_exceptions import KnowledgeDocumentProcessingError

        raise KnowledgeDocumentProcessingError("The dataset is not ready")
    try:
        content = storage.retrieve(document.storage_key)
        result = analyze_uploaded_dataset(document.original_filename, content)
    except (OSError, ValueError) as exc:
        from app.core.decision_exceptions import KnowledgeDocumentProcessingError

        raise KnowledgeDocumentProcessingError(str(exc)) from exc
    return result.model_payload()


@router.post("/decisions/{decision_id}/plan")
async def plan_specialist_team(
    decision_id: UUID,
    payload: MetaAgentPlanRequest,
    session: SessionDependency,
    user: CurrentUserDependency,
    inference: Annotated[InferenceService, Depends(get_inference_service)],
    registry: CapabilityRegistryDependency,
) -> dict[str, object]:
    decision = session.get(Decision, decision_id)
    if decision is None or decision.user_id != user.id:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Decision not found")
    context = {
        "decision_id": str(decision.id),
        "title": decision.title,
        "problem_statement": decision.problem_statement,
        "desired_outcome": decision.desired_outcome,
        "context": decision.context,
        "alternatives": decision.alternatives,
        "constraints": decision.constraints,
        "resources": decision.resources,
        "assumptions": decision.assumptions,
        "known_evidence": decision.known_evidence,
        "domain_override": decision.domain_override,
        "domains": [decision.domain_override] if decision.domain_override else [],
        "complexity": (
            "COMPLEX"
            if len(decision.alternatives) > 1 or len(decision.constraints) > 2
            else "MODERATE"
        ),
    }
    registered = {
        capability.capability_id: capability for capability in registry.list()
    }
    eligible = {
        capability_id
        for capability_id, capability in registered.items()
        if capability.availability_status == "available"
        and capability.execution_status == "implemented"
    }
    requested = payload.requested_capabilities
    if requested is None:
        capability_ids = sorted(eligible)
    else:
        unknown = set(requested) - set(registered)
        if unknown:
            raise UnknownCapabilityRequestError(
                "The planner request contains an unknown capability"
            )
        if set(requested) - eligible:
            raise CapabilityUnavailableError(
                "The planner can only use enabled capabilities with implemented handlers"
            )
        capability_ids = requested
    if not capability_ids:
        raise CapabilityUnavailableError(
            "No enabled capabilities with implemented handlers are available"
        )

    try:
        plan = await MetaAgentPlanner(inference).plan(context, capability_ids)
    except RuntimeError as exc:
        raise MetaAgentPlanningUnavailableError(
            "Automatic team planning is unavailable. Check that the local inference service is running, then try again."
        ) from exc

    team = plan.to_team_specification(registry)
    AgentFactory(registry).validate_specification(
        team,
        WORKFLOW_USER_PERMISSION_GRANTS,
    )
    return {
        **plan.model_dump(mode="json"),
        "team": team.model_dump(mode="json"),
    }
