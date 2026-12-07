from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, JSON, String, Text, text
from sqlalchemy import UUID as SQL_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import UTCDateTime
from app.models.auth import User


class GeneralTask(Base):
    __tablename__ = "general_tasks"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    owner_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    additional_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    intent: Mapped[dict] = mapped_column(JSON, nullable=False)
    conversation: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    document_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    agent_team_specification: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="READY", server_default=text("'READY'")
    )
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
    )

    owner: Mapped[User] = relationship(back_populates="general_tasks")
    workflow_runs: Mapped[list["WorkflowRun"]] = relationship(
        back_populates="general_task",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_general_tasks_owner_created", "owner_id", "created_at"),
        Index("ix_general_tasks_owner_status", "owner_id", "status"),
    )
