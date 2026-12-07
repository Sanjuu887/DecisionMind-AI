"""Add persistent decision understanding, gaps, questions, and revision history."""

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import UUID

revision: str = "0004_problem_understanding"
down_revision: str | None = "0003_decisions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "decisions",
        sa.Column("constraints", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "decisions",
        sa.Column("resources", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "decisions",
        sa.Column("assumptions", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "decisions",
        sa.Column(
            "assumptions_acknowledged",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "decisions",
        sa.Column("known_evidence", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "decisions",
        sa.Column("domain_override", sa.String(length=100), nullable=True),
    )

    op.create_table(
        "decision_understandings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "decision_id",
            UUID(as_uuid=True),
            sa.ForeignKey("decisions.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("readiness_status", sa.String(length=32), nullable=False),
        sa.Column("structured_data", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("user_overrides", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint(
            "readiness_status IN ('NEEDS_INFORMATION', 'READY_FOR_REVIEW', 'CONFIRMED', 'BLOCKED')",
            name="ck_decision_understandings_readiness",
        ),
    )
    op.create_index(
        "ix_decision_understandings_readiness",
        "decision_understandings",
        ["readiness_status"],
    )

    op.create_table(
        "understanding_revisions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "understanding_id",
            UUID(as_uuid=True),
            sa.ForeignKey("decision_understandings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "changed_by_user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.UniqueConstraint("understanding_id", "version", name="uq_understanding_revision_version"),
    )
    op.create_index(
        "ix_understanding_revisions_understanding_id",
        "understanding_revisions",
        ["understanding_id"],
    )

    op.create_table(
        "information_gaps",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "understanding_id",
            UUID(as_uuid=True),
            sa.ForeignKey("decision_understandings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("gap_key", sa.String(length=100), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("why_it_matters", sa.Text(), nullable=False),
        sa.Column("blocks_readiness", sa.Boolean(), nullable=False),
        sa.Column("recommended_resolution", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'OPEN'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("understanding_id", "gap_key", name="uq_information_gap_key"),
        sa.CheckConstraint("severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')", name="ck_information_gaps_severity"),
        sa.CheckConstraint("status IN ('OPEN', 'RESOLVED', 'DEFERRED')", name="ck_information_gaps_status"),
    )
    op.create_index(
        "ix_information_gaps_understanding_status",
        "information_gaps",
        ["understanding_id", "status"],
    )

    op.create_table(
        "follow_up_questions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "understanding_id",
            UUID(as_uuid=True),
            sa.ForeignKey("decision_understandings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "gap_id",
            UUID(as_uuid=True),
            sa.ForeignKey("information_gaps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("question_key", sa.String(length=100), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("target_field", sa.String(length=40), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("expected_response_type", sa.String(length=24), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("available_options", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.UniqueConstraint("understanding_id", "question_key", name="uq_follow_up_question_key"),
        sa.CheckConstraint("priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')", name="ck_follow_up_questions_priority"),
        sa.CheckConstraint(
            "expected_response_type IN ('SHORT_TEXT', 'LONG_TEXT', 'NUMBER', 'DATE', 'SINGLE_CHOICE', 'MULTIPLE_CHOICE', 'BOOLEAN')",
            name="ck_follow_up_questions_response_type",
        ),
        sa.CheckConstraint("status IN ('PENDING', 'ANSWERED', 'SKIPPED')", name="ck_follow_up_questions_status"),
    )
    op.create_index(
        "ix_follow_up_questions_understanding_status",
        "follow_up_questions",
        ["understanding_id", "status"],
    )

    op.create_table(
        "follow_up_answers",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "question_id",
            UUID(as_uuid=True),
            sa.ForeignKey("follow_up_questions.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "answered_by_user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("answer_value", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("follow_up_answers")
    op.drop_index("ix_follow_up_questions_understanding_status", table_name="follow_up_questions")
    op.drop_table("follow_up_questions")
    op.drop_index("ix_information_gaps_understanding_status", table_name="information_gaps")
    op.drop_table("information_gaps")
    op.drop_index("ix_understanding_revisions_understanding_id", table_name="understanding_revisions")
    op.drop_table("understanding_revisions")
    op.drop_index("ix_decision_understandings_readiness", table_name="decision_understandings")
    op.drop_table("decision_understandings")
    op.drop_column("decisions", "domain_override")
    op.drop_column("decisions", "known_evidence")
    op.drop_column("decisions", "assumptions_acknowledged")
    op.drop_column("decisions", "assumptions")
    op.drop_column("decisions", "resources")
    op.drop_column("decisions", "constraints")
