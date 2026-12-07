"""Support owner-scoped non-decision tasks and workflow runs.

Revision ID: 0009_general_task_workflows
Revises: 0008_result_approval_outcomes
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import UUID

revision: str = "0009_general_task_workflows"
down_revision: str | None = "0008_result_approval_outcomes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "general_tasks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("additional_context", sa.Text(), nullable=True),
        sa.Column("intent", sa.JSON(), nullable=False),
        sa.Column("document_ids", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("agent_team_specification", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default=sa.text("'READY'"), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index(
        "ix_general_tasks_owner_created",
        "general_tasks",
        ["owner_id", "created_at"],
    )
    op.create_index(
        "ix_general_tasks_owner_status",
        "general_tasks",
        ["owner_id", "status"],
    )
    op.drop_index("uq_workflow_runs_active_decision", table_name="workflow_runs")
    with op.batch_alter_table("workflow_runs") as batch_op:
        batch_op.alter_column("decision_id", existing_type=UUID(as_uuid=True), nullable=True)
        batch_op.add_column(sa.Column("general_task_id", UUID(as_uuid=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_workflow_runs_general_task_id_general_tasks",
            "general_tasks",
            ["general_task_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_check_constraint(
            "ck_workflow_runs_single_subject",
            "(decision_id IS NOT NULL AND general_task_id IS NULL) OR "
            "(decision_id IS NULL AND general_task_id IS NOT NULL)",
        )
    op.create_index(
        "ix_workflow_runs_general_task_created",
        "workflow_runs",
        ["general_task_id", "created_at"],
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
    op.create_index(
        "uq_workflow_runs_active_general_task",
        "workflow_runs",
        ["general_task_id"],
        unique=True,
        postgresql_where=active_status,
        sqlite_where=active_status,
    )


def downgrade() -> None:
    op.drop_index("uq_workflow_runs_active_general_task", table_name="workflow_runs")
    op.drop_index("uq_workflow_runs_active_decision", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_general_task_created", table_name="workflow_runs")
    with op.batch_alter_table("workflow_runs") as batch_op:
        batch_op.drop_constraint("ck_workflow_runs_single_subject", type_="check")
        batch_op.drop_constraint(
            "fk_workflow_runs_general_task_id_general_tasks",
            type_="foreignkey",
        )
        batch_op.drop_column("general_task_id")
        batch_op.alter_column("decision_id", existing_type=UUID(as_uuid=True), nullable=False)
    active_status = sa.text("status IN ('PENDING', 'RUNNING')")
    op.create_index(
        "uq_workflow_runs_active_decision",
        "workflow_runs",
        ["decision_id"],
        unique=True,
        postgresql_where=active_status,
        sqlite_where=active_status,
    )
    op.drop_index("ix_general_tasks_owner_status", table_name="general_tasks")
    op.drop_index("ix_general_tasks_owner_created", table_name="general_tasks")
    op.drop_table("general_tasks")
