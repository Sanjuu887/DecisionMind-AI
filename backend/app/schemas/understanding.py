from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Provenance(StrEnum):
    USER_PROVIDED = "USER_PROVIDED"
    DERIVED = "DERIVED"
    SYSTEM_DETECTED = "SYSTEM_DETECTED"
    USER_ACKNOWLEDGED_ASSUMPTION = "USER_ACKNOWLEDGED_ASSUMPTION"


class ReadinessStatus(StrEnum):
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    CONFIRMED = "CONFIRMED"
    BLOCKED = "BLOCKED"


class UnderstandingField(BaseModel):
    value: str | list[str] | None
    provenance: Provenance
    source_detail: str | None = None


class UnderstandingFields(BaseModel):
    original_problem: UnderstandingField
    actual_decision: UnderstandingField
    objective: UnderstandingField
    detected_domain: UnderstandingField
    domain_override: UnderstandingField
    relevant_context: UnderstandingField
    constraints: UnderstandingField
    available_resources: UnderstandingField
    available_alternatives: UnderstandingField
    assumptions: UnderstandingField
    known_evidence: UnderstandingField
    missing_information: UnderstandingField
    ambiguous_information: UnderstandingField
    contradictory_information: UnderstandingField


class GapResponse(BaseModel):
    id: UUID
    gap_key: str
    category: str
    severity: str
    description: str
    why_it_matters: str
    blocks_readiness: bool
    recommended_resolution: str
    status: str


class QuestionResponse(BaseModel):
    id: UUID
    gap_id: UUID
    question_key: str
    question_text: str
    purpose: str
    priority: str
    expected_response_type: str
    required: bool
    available_options: list[str]
    status: str
    answer: Any | None = None


class AttachmentGuidance(BaseModel):
    kind: Literal["DOCUMENT", "DATASET"]
    necessity: Literal["OPTIONAL", "ESSENTIAL"]
    reason: str = Field(min_length=8, max_length=500)


class UnderstandingResponse(BaseModel):
    decision_id: UUID
    version: int
    fields: UnderstandingFields
    gaps: list[GapResponse]
    questions: list[QuestionResponse]
    attachment_guidance: list[AttachmentGuidance] = Field(default_factory=list)
    readiness_status: ReadinessStatus
    readiness_explanation: str
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ReadinessResponse(BaseModel):
    status: ReadinessStatus
    explanation: str
    unresolved_blocking_gaps: list[str]


class StartUnderstandingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ContextUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    problem_statement: str | None = Field(default=None, min_length=1, max_length=10000)
    actual_decision: str | None = Field(default=None, max_length=5000)
    desired_outcome: str | None = Field(default=None, max_length=5000)
    context: str | None = Field(default=None, max_length=20000)
    alternatives: list[str] | None = Field(default=None, max_length=20)
    constraints: list[str] | None = Field(default=None, max_length=30)
    resources: list[str] | None = Field(default=None, max_length=30)
    assumptions: list[str] | None = Field(default=None, max_length=30)
    assumptions_acknowledged: bool | None = None
    known_evidence: list[str] | None = Field(default=None, max_length=30)
    domain_override: str | None = Field(default=None, max_length=100)

    @field_validator(
        "problem_statement",
        "actual_decision",
        "desired_outcome",
        "context",
        "domain_override",
        mode="before",
    )
    @classmethod
    def trim_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator(
        "alternatives", "constraints", "resources", "assumptions", "known_evidence"
    )
    @classmethod
    def clean_lists(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = [item.strip() for item in values]
        if any(not item for item in cleaned):
            raise ValueError("List values cannot be empty")
        if any(len(item) > 2000 for item in cleaned):
            raise ValueError("List values must be 2000 characters or fewer")
        return cleaned

    @model_validator(mode="after")
    def require_context_changes(self) -> "ContextUpdateRequest":
        if self.model_fields_set == {"expected_version"}:
            raise ValueError("At least one context field must be provided")
        if self.assumptions and not self.assumptions_acknowledged:
            raise ValueError("Assumptions must be explicitly acknowledged")
        return self


class VersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)


class AnswerRequest(VersionRequest):
    value: Any


class ConfirmRequest(VersionRequest):
    confirm: bool

    @model_validator(mode="after")
    def require_explicit_confirmation(self) -> "ConfirmRequest":
        if not self.confirm:
            raise ValueError("Confirmation must be explicit")
        return self
