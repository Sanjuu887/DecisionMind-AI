from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.agents import StrictModel

TaskType = Literal[
    "DECISION",
    "RESEARCH",
    "COMPARISON",
    "DATA_ANALYSIS",
    "PLANNING",
    "PROBLEM_SOLVING",
]
TaskComplexity = Literal["SIMPLE", "MODERATE", "COMPLEX"]
TaskDomain = Literal[
    "AGRICULTURE",
    "BUSINESS",
    "CAREER",
    "EDUCATION",
    "FINANCE",
    "GENERAL",
    "GENERAL_DECISION",
    "HEALTHCARE",
    "MARKETING",
    "OPERATIONS",
    "RESEARCH",
    "TECHNOLOGY",
]
DocumentId = Annotated[UUID, Field(strict=False)]


class TaskInformationState(StrictModel):
    topic: str = Field(min_length=2, max_length=120)
    status: Literal["UNKNOWN", "NOT_DECIDED", "CANNOT_PROVIDE"]
    necessity: Literal["REQUIRED", "OPTIONAL"] = "OPTIONAL"
    detail: str | None = Field(default=None, max_length=300)

    @field_validator("topic")
    @classmethod
    def trim_topic(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Information state topic must not be blank")
        return cleaned

    @field_validator("detail")
    @classmethod
    def trim_detail(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CriticReanalysisRequest(StrictModel):
    target_agent_id: str = Field(min_length=2, max_length=64)
    issue: str = Field(min_length=1, max_length=1000)


class CriticReview(StrictModel):
    quality_status: Literal["ACCEPTED", "NEEDS_REVISION"]
    summary: str = Field(min_length=1, max_length=1000)
    material_issues: list[str] = Field(default_factory=list, max_length=8)
    reanalysis_requests: list[CriticReanalysisRequest] = Field(
        default_factory=list,
        max_length=3,
    )

    @model_validator(mode="after")
    def require_revision_for_reanalysis(self) -> "CriticReview":
        if self.reanalysis_requests and self.quality_status != "NEEDS_REVISION":
            raise ValueError("A Critic re-analysis request requires NEEDS_REVISION")
        return self


class TaskIntent(StrictModel):
    task_type: TaskType
    complexity: TaskComplexity = "MODERATE"
    domains: list[TaskDomain] = Field(default_factory=list, max_length=6)
    title: str = Field(min_length=2, max_length=200)
    goal: str = Field(min_length=1, max_length=2000)
    entities: list[str] = Field(default_factory=list, max_length=30)
    required_capabilities: list[str] = Field(default_factory=list, max_length=20)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    alternatives: list[str] = Field(default_factory=list, max_length=20)
    attachment_need: Literal["NONE", "OPTIONAL", "REQUIRED"] = "NONE"
    missing_information: list[str] = Field(default_factory=list, max_length=20)
    information_states: list[TaskInformationState] = Field(
        default_factory=list,
        max_length=20,
    )
    output_type: str = Field(min_length=2, max_length=80)

    @field_validator(
        "title",
        "goal",
        "output_type",
    )
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Task intent text must not be blank")
        return cleaned

    @field_validator(
        "entities",
        "required_capabilities",
        "constraints",
        "alternatives",
        "missing_information",
    )
    @classmethod
    def trim_list_values(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 500 for value in cleaned):
            raise ValueError("Task intent list items must contain 1 to 500 characters")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Task intent list items must be unique")
        return cleaned

    @field_validator("domains")
    @classmethod
    def require_unique_domains(cls, values: list[TaskDomain]) -> list[TaskDomain]:
        if len(values) != len(set(values)):
            raise ValueError("Task domains must be unique")
        return values

    @field_validator("missing_information")
    @classmethod
    def drop_missing_information_sentinels(cls, values: list[str]) -> list[str]:
        no_gap_markers = {"none", "null", "n/a", "na", "not applicable"}
        return [
            value
            for value in values
            if value.casefold().rstrip(".!?") not in no_gap_markers
        ]


class GeneralTaskCreateRequest(StrictModel):
    prompt: str = Field(min_length=2, max_length=8000)
    additional_context: str | None = Field(default=None, max_length=8000)
    document_ids: list[DocumentId] = Field(default_factory=list, max_length=30)

    @field_validator("prompt", "additional_context")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Task text must not be blank")
        return cleaned

    @field_validator("document_ids")
    @classmethod
    def require_unique_documents(cls, values: list[UUID]) -> list[UUID]:
        if len(values) != len(set(values)):
            raise ValueError("Document identifiers must be unique")
        return values


class GeneralTaskDocumentUpdate(StrictModel):
    document_ids: list[DocumentId] = Field(min_length=1, max_length=30)

    @field_validator("document_ids")
    @classmethod
    def require_unique_documents(cls, values: list[UUID]) -> list[UUID]:
        if len(values) != len(set(values)):
            raise ValueError("Document identifiers must be unique")
        return values


class TaskConversationMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    question_id: UUID | None = None
    role: Literal["USER", "ASSISTANT"]
    kind: Literal[
        "PROMPT",
        "FOLLOW_UP",
        "CLARIFICATION",
        "UNDERSTANDING",
        "STATUS",
    ]
    content: str = Field(min_length=1, max_length=8000)
    created_at: datetime


class GeneralTaskQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    context_key: str = Field(min_length=1, max_length=80)
    information_gap: str = Field(min_length=1, max_length=500)
    question_text: str = Field(min_length=8, max_length=800)
    required: bool
    answer_kind: Literal["TEXT", "FILE"] = "TEXT"
    status: Literal["PENDING", "ANSWERED", "SKIPPED"]
    answer: str | None = Field(default=None, max_length=8000)


class GeneralTaskResultSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str = Field(min_length=1, max_length=200)
    task_type: TaskType
    result: dict[str, Any]
    created_at: datetime


class GeneralTaskResultSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=4000)


class GeneralTaskCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(min_length=1, max_length=1000)
    reference: str = Field(min_length=1, max_length=500)


class GeneralTaskClaimSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=300)
    source_type: str = Field(min_length=1, max_length=40)
    passage: str = Field(min_length=1, max_length=1200)
    url: str | None = None
    publication_date: str | None = None
    location: dict[str, int | str] = Field(default_factory=dict)


class GeneralTaskClaimEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(min_length=1, max_length=1000)
    claim_type: Literal[
        "FACTUAL",
        "INTERPRETATION",
        "USER_PROVIDED",
        "CALCULATED",
        "LIMITATION",
    ]
    supporting_sources: list[GeneralTaskClaimSource] = Field(default_factory=list)
    verification_status: Literal[
        "SUPPORTED",
        "PARTIALLY_SUPPORTED",
        "SINGLE_SOURCE",
        "CONFLICTING",
        "UNSUPPORTED",
        "UNVERIFIED",
    ]
    conflicting_evidence: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class GeneralTaskAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=6000)
    sections: list[GeneralTaskResultSection] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    limitations: list[str] = Field(default_factory=list, max_length=10)
    next_steps: list[str] = Field(default_factory=list, max_length=8)
    citations: list[GeneralTaskCitation] = Field(default_factory=list, max_length=12)

    @field_validator("answer")
    @classmethod
    def trim_answer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A task result must include a direct answer")
        return cleaned


class GeneralTaskConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(default=1, ge=1)
    messages: list[TaskConversationMessage] = Field(
        default_factory=list, max_length=100
    )
    questions: list[GeneralTaskQuestion] = Field(default_factory=list, max_length=40)
    previous_results: list[GeneralTaskResultSnapshot] = Field(
        default_factory=list,
        max_length=20,
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_empty_conversation(cls, value: Any) -> Any:
        return value or {}


class TaskQuestionActionRequest(StrictModel):
    expected_revision: int = Field(ge=1)


class TaskQuestionAnswerRequest(TaskQuestionActionRequest):
    answer: str = Field(min_length=1, max_length=8000)

    @field_validator("answer")
    @classmethod
    def trim_answer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Answer must not be blank")
        return cleaned


class GeneralTaskMessageRequest(TaskQuestionActionRequest):
    content: str = Field(min_length=2, max_length=8000)

    @field_validator("content")
    @classmethod
    def trim_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A follow-up message must not be blank")
        return cleaned


class GeneralTaskResponse(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    prompt: str
    intent: TaskIntent
    conversation: GeneralTaskConversation = Field(
        default_factory=GeneralTaskConversation
    )
    document_ids: list[str]
    status: str
    result: dict[str, Any] | None
    created_at: datetime


class GeneralTaskPlanResponse(StrictModel):
    task: GeneralTaskResponse
    team: dict[str, Any]


class GeneralTaskListResponse(StrictModel):
    items: list[GeneralTaskResponse]
    total: int
