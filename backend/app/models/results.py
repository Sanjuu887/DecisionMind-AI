from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import Boolean, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, text
from sqlalchemy import UUID as SQL_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class DecisionResult(Base):
    __tablename__ = "decision_results"

    id: Mapped[UUID] = mapped_column(SQL_UUID(as_uuid=True), primary_key=True, default=uuid4)
    decision_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decisions.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    workflow_run_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="READY",
        server_default=text("'READY'"),
    )
    result_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    action_plan: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    approved: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    outcome_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="NOT_REPORTED",
        server_default=text("'NOT_REPORTED'"),
    )
    outcome_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    memory_snapshot: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("timezone('utc', now())"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        server_default=text("timezone('utc', now())"),
    )

    __table_args__ = (
        UniqueConstraint(
            "decision_id",
            "workflow_run_id",
            "version",
            name="uq_decision_results_decision_run_version",
        ),
        Index("ix_decision_results_owner_decision", "owner_id", "decision_id"),
        Index("ix_decision_results_decision_created", "decision_id", "created_at"),
    )
