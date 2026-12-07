"""Add decision result and action plan persistence

Revision ID: 0007_decision_results
Revises: 0006_langgraph_workflows
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import UUID as SQL_UUID

revision = "0007_decision_results"
down_revision = "0006_langgraph_workflows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "decision_results",
        sa.Column("id", SQL_UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("decision_id", SQL_UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", SQL_UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_run_id", SQL_UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="READY"),
        sa.Column("result_payload", sa.JSON(), nullable=False),
        sa.Column("action_plan", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("timezone('utc', now())")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("timezone('utc', now())")),
        sa.ForeignKeyConstraint(["decision_id"], ["decisions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workflow_run_id"], ["workflow_runs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("decision_id", "workflow_run_id", "version", name="uq_decision_results_decision_run_version"),
    )
    op.create_index("ix_decision_results_owner_decision", "decision_results", ["owner_id", "decision_id"])
    op.create_index("ix_decision_results_decision_created", "decision_results", ["decision_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_decision_results_decision_created", table_name="decision_results")
    op.drop_index("ix_decision_results_owner_decision", table_name="decision_results")
    op.drop_table("decision_results")
