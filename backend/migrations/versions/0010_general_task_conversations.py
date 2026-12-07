"""Persist general-task conversation and clarification state.

Revision ID: 0010_general_task_conversations
Revises: 0009_general_task_workflows
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_general_task_conversations"
down_revision: str | None = "0009_general_task_workflows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "general_tasks",
        sa.Column(
            "conversation",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("general_tasks", "conversation")
