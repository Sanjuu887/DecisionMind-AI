"""Add result approval, outcome and memory fields

Revision ID: 0008_result_approval_outcomes
Revises: 0007_decision_results
"""

from alembic import op
import sqlalchemy as sa

revision = "0008_result_approval_outcomes"
down_revision = "0007_decision_results"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("decision_results", sa.Column("approved", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("decision_results", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("decision_results", sa.Column("outcome_status", sa.String(length=24), nullable=False, server_default="NOT_REPORTED"))
    op.add_column("decision_results", sa.Column("outcome_notes", sa.Text(), nullable=True))
    op.add_column("decision_results", sa.Column("memory_snapshot", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("decision_results", "memory_snapshot")
    op.drop_column("decision_results", "outcome_notes")
    op.drop_column("decision_results", "outcome_status")
    op.drop_column("decision_results", "approved_at")
    op.drop_column("decision_results", "approved")
