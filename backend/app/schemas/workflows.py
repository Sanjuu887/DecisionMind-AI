from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.schemas.agents import AgentTeamSpecification, StrictModel

WorkflowRunStatus = Literal[
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "PARTIAL",
    "FAILED",
    "NOT_CONFIGURED",
    "INTERRUPTED",
]
WorkflowTaskStatus = Literal[
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "FAILED",
    "NOT_CONFIGURED",
    "BLOCKED",
    "INTERRUPTED",
]


class WorkflowStartRequest(StrictModel):
    idempotency_key: UUID = Field(strict=False)
    team: AgentTeamSpecification
    max_retries: int = Field(default=1, ge=0, le=2)
    max_concurrency: int = Field(default=2, ge=1, le=4)


class GeneralTaskWorkflowStartRequest(StrictModel):
    idempotency_key: UUID = Field(strict=False)
    team: AgentTeamSpecification | None = None
    max_retries: int = Field(default=1, ge=0, le=2)
    max_concurrency: int = Field(default=2, ge=1, le=4)


class WorkflowTaskResponse(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_id: str
    display_name: str
    professional_role: str
    description: str
    responsibility: str
    objective: str
    task_scope: list[str]
    required_capabilities: list[str]
    status: WorkflowTaskStatus
    attempt_count: int
    retry_count: int
    retryable: bool
    dependencies: list[str]
    output: dict[str, Any] | None
    evidence_references: list[str]
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None


class WorkflowSummaryResponse(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    decision_id: UUID | None
    general_task_id: UUID | None = None
    status: WorkflowRunStatus
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class WorkflowResponse(WorkflowSummaryResponse):
    max_retries: int
    max_concurrency: int
    critic_reanalysis: dict[str, Any] | None = None
    tasks: list[WorkflowTaskResponse]


class WorkflowListResponse(StrictModel):
    items: list[WorkflowSummaryResponse]


class WorkflowEventResponse(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_task_id: UUID | None
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class WorkflowWebSocketAuthMessage(StrictModel):
    type: Literal["authenticate"]
    access_token: str = Field(min_length=1, max_length=4096)
