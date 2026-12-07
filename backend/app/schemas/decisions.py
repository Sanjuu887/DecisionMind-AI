from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    problem_statement: str = Field(min_length=1, max_length=10000)
    desired_outcome: str | None = Field(default=None, max_length=5000)
    context: str | None = Field(default=None, max_length=20000)
    alternatives: list[str] = Field(default_factory=list, max_length=20)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    resources: list[str] = Field(default_factory=list, max_length=30)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    assumptions_acknowledged: bool = False
    known_evidence: list[str] = Field(default_factory=list, max_length=30)
    domain_override: str | None = Field(default=None, max_length=100)

    @field_validator("title", "problem_statement", mode="before")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("desired_outcome", "context", mode="before")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("alternatives", "constraints", "resources", "assumptions", "known_evidence")
    @classmethod
    def clean_list_values(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("List values cannot be empty")
        if any(len(value) > 2000 for value in cleaned):
            raise ValueError("List values must be 2000 characters or fewer")
        return cleaned

    @field_validator("domain_override", mode="before")
    @classmethod
    def trim_domain_override(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_acknowledged_assumptions(self) -> "DecisionInput":
        if self.assumptions and not self.assumptions_acknowledged:
            raise ValueError("Assumptions must be explicitly acknowledged")
        return self


class DecisionCreate(DecisionInput):
    pass


class DecisionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    problem_statement: str | None = Field(default=None, min_length=1, max_length=10000)
    desired_outcome: str | None = Field(default=None, max_length=5000)
    context: str | None = Field(default=None, max_length=20000)
    alternatives: list[str] | None = Field(default=None, max_length=20)
    constraints: list[str] | None = Field(default=None, max_length=30)
    resources: list[str] | None = Field(default=None, max_length=30)
    assumptions: list[str] | None = Field(default=None, max_length=30)
    assumptions_acknowledged: bool | None = None
    known_evidence: list[str] | None = Field(default=None, max_length=30)
    domain_override: str | None = Field(default=None, max_length=100)

    @field_validator("title", "problem_statement", mode="before")
    @classmethod
    def trim_required_text(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("This field cannot be null")
        return value.strip()

    @field_validator("desired_outcome", "context", mode="before")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("alternatives", "constraints", "resources", "assumptions", "known_evidence")
    @classmethod
    def clean_list_values(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("List values cannot be empty")
        if any(len(value) > 2000 for value in cleaned):
            raise ValueError("List values must be 2000 characters or fewer")
        return cleaned

    @field_validator("domain_override", mode="before")
    @classmethod
    def trim_domain_override(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_changes(self) -> "DecisionUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        if self.assumptions and not self.assumptions_acknowledged:
            raise ValueError("Assumptions must be explicitly acknowledged")
        return self


class DecisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    problem_statement: str
    desired_outcome: str | None
    context: str | None
    alternatives: list[str]
    constraints: list[str]
    resources: list[str]
    assumptions: list[str]
    assumptions_acknowledged: bool
    known_evidence: list[str]
    domain_override: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None


class DecisionListResponse(BaseModel):
    items: list[DecisionResponse]
    total: int
    page: int
    page_size: int
    pages: int


class DecisionSummaryResponse(BaseModel):
    total: int
    drafts: int
    submitted: int
    recent_decisions: list[DecisionResponse]
