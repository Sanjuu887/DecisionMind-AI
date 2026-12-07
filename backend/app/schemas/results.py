from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SourceReference(BaseModel):
    document_id: str | None = None
    document_name: str | None = None
    chunk_id: str | None = None
    source: dict[str, object] = Field(default_factory=dict)
    excerpt: str | None = None


class AlternativeComparison(BaseModel):
    alternative: str
    advantages: list[str] = Field(default_factory=list)
    disadvantages: list[str] = Field(default_factory=list)
    costs_or_resources: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    supporting_evidence: list[SourceReference] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class ActionItem(BaseModel):
    action_id: str
    title: str
    description: str
    reason: str
    priority: Literal["LOW", "MEDIUM", "HIGH"]
    suggested_owner: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    required_resources: list[str] = Field(default_factory=list)
    suggested_timeframe: str
    expected_deliverable: str
    related_risk_or_evidence: str | None = None


class ActionPlanUpdate(BaseModel):
    actions: list[ActionItem] = Field(max_length=50)


class ApprovalUpdate(BaseModel):
    approved: bool


class OutcomeUpdate(BaseModel):
    status: Literal["NOT_REPORTED", "IN_PROGRESS", "SUCCEEDED", "PARTIAL", "FAILED"]
    notes: str | None = Field(default=None, max_length=5000)


class WhatIfRequest(BaseModel):
    changed_alternatives: list[str] = Field(default_factory=list, max_length=20)
    changed_constraints: list[str] = Field(default_factory=list, max_length=30)
    changed_objective: str | None = Field(default=None, max_length=5000)


class DecisionResultPayload(BaseModel):
    decision_question: str
    recommended_alternative: str | None
    executive_summary: str
    main_supporting_reasons: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    alternative_comparison: list[AlternativeComparison] = Field(default_factory=list)
    evidence_and_sources: list[SourceReference] = Field(default_factory=list)
    dataset_findings: list[dict[str, object]] = Field(default_factory=list)
    risks_and_limitations: list[dict[str, object]] = Field(default_factory=list)
    assumptions: list[dict[str, object]] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    final_rationale: str
    status: Literal["READY", "PARTIAL", "BLOCKED", "FAILED"]
    trust_assessment: dict[str, object] = Field(default_factory=dict)


class DecisionResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    decision_id: UUID
    workflow_run_id: UUID
    version: int
    status: Literal["READY", "PARTIAL", "BLOCKED", "FAILED"]
    result: DecisionResultPayload
    action_plan: list[ActionItem]
    created_at: datetime
    updated_at: datetime
    approved: bool = False
    approved_at: datetime | None = None
    outcome_status: Literal[
        "NOT_REPORTED",
        "IN_PROGRESS",
        "SUCCEEDED",
        "PARTIAL",
        "FAILED",
    ] = "NOT_REPORTED"
    outcome_notes: str | None = None
    memory_snapshot: dict[str, object] = Field(default_factory=dict)
