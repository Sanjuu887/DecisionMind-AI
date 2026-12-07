"""Track Tavily monthly credit usage.

Revision ID: 0011_tavily_monthly_usage
Revises: 0010_general_task_conversations
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_tavily_monthly_usage"
down_revision: str | None = "0010_general_task_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "research_usage_months",
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("usage_month", sa.Date(), nullable=False),
        sa.Column("credits_used", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "credits_used >= 0",
            name="ck_research_usage_credits_nonnegative",
        ),
        sa.PrimaryKeyConstraint("provider", "usage_month"),
    )


def downgrade() -> None:
    op.drop_table("research_usage_months")
