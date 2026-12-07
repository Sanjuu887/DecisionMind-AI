"""Persist LangGraph workflow runs, tasks, and events."""

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import UUID

revision: str = "0006_langgraph_workflows"
down_revision: str | None = "0005_knowledge_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "decision_id",
            UUID(as_uuid=True),
            sa.ForeignKey("decisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column("decision_snapshot", sa.JSON(), nullable=False),
        sa.Column("agent_team_specification", sa.JSON(), nullable=False),
        sa.Column("execution_metadata", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.UniqueConstraint(
            "owner_id",
            "idempotency_key",
            name="uq_workflow_runs_owner_idempotency",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'PARTIAL', "
            "'FAILED', 'NOT_CONFIGURED', 'INTERRUPTED')",
            name="ck_workflow_runs_status",
        ),
    )
    op.create_index(
        "ix_workflow_runs_owner_created",
        "workflow_runs",
        ["owner_id", "created_at"],
    )
    op.create_index(
        "ix_workflow_runs_decision_created",
        "workflow_runs",
        ["decision_id", "created_at"],
    )
    active_status = sa.text("status IN ('PENDING', 'RUNNING')")
    op.create_index(
        "uq_workflow_runs_active_decision",
        "workflow_runs",
        ["decision_id"],
        unique=True,
        postgresql_where=active_status,
        sqlite_where=active_status,
    )
    op.create_table(
        "workflow_tasks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workflow_run_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("professional_role", sa.String(length=120), nullable=False),
        sa.Column("execution_priority", sa.Integer(), nullable=False),
        sa.Column("dependencies", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("agent_definition", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("retryable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("evidence_references", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.UniqueConstraint(
            "workflow_run_id",
            "agent_id",
            name="uq_workflow_tasks_run_agent",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', "
            "'NOT_CONFIGURED', 'BLOCKED', 'INTERRUPTED')",
            name="ck_workflow_tasks_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND retry_count >= 0",
            name="ck_workflow_tasks_attempt_counts",
        ),
    )
    op.create_index(
        "ix_workflow_tasks_run_status",
        "workflow_tasks",
        ["workflow_run_id", "status"],
    )
    op.create_index(
        "ix_workflow_tasks_run_priority",
        "workflow_tasks",
        ["workflow_run_id", "execution_priority", "agent_id"],
    )
    op.create_table(
        "workflow_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workflow_run_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_task_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workflow_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("payload", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index(
        "ix_workflow_events_run_created",
        "workflow_events",
        ["workflow_run_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_events_run_created", table_name="workflow_events")
    op.drop_table("workflow_events")
    op.drop_index("ix_workflow_tasks_run_priority", table_name="workflow_tasks")
    op.drop_index("ix_workflow_tasks_run_status", table_name="workflow_tasks")
    op.drop_table("workflow_tasks")
    op.drop_index("uq_workflow_runs_active_decision", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_decision_created", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_owner_created", table_name="workflow_runs")
    op.drop_table("workflow_runs")
