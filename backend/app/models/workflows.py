from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy import UUID as SQL_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import UTCDateTime
from app.models.auth import User
from app.models.decision import Decision
from app.models.tasks import GeneralTask


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    decision_id: Mapped[UUID | None] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decisions.id", ondelete="CASCADE"),
        nullable=True,
    )
    general_task_id: Mapped[UUID | None] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("general_tasks.id", ondelete="CASCADE"),
        nullable=True,
    )
    owner_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    idempotency_key: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PENDING", server_default=text("'PENDING'")
    )
    decision_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    agent_team_specification: Mapped[dict] = mapped_column(JSON, nullable=False)
    execution_metadata: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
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

    owner: Mapped[User] = relationship(back_populates="workflow_runs")
    decision: Mapped[Decision] = relationship(back_populates="workflow_runs")
    general_task: Mapped[GeneralTask | None] = relationship(
        back_populates="workflow_runs"
    )
    tasks: Mapped[list["WorkflowTask"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="WorkflowTask.execution_priority, WorkflowTask.agent_id",
    )
    events: Mapped[list["WorkflowEvent"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="WorkflowEvent.created_at, WorkflowEvent.id",
    )

    __table_args__ = (
        UniqueConstraint(
            "owner_id",
            "idempotency_key",
            name="uq_workflow_runs_owner_idempotency",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'PARTIAL', "
            "'FAILED', 'NOT_CONFIGURED', 'INTERRUPTED')",
            name="ck_workflow_runs_status",
        ),
        CheckConstraint(
            "(decision_id IS NOT NULL AND general_task_id IS NULL) OR "
            "(decision_id IS NULL AND general_task_id IS NOT NULL)",
            name="ck_workflow_runs_single_subject",
        ),
        Index("ix_workflow_runs_owner_created", "owner_id", "created_at"),
        Index("ix_workflow_runs_decision_created", "decision_id", "created_at"),
        Index("ix_workflow_runs_general_task_created", "general_task_id", "created_at"),
        Index(
            "uq_workflow_runs_active_decision",
            "decision_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
            sqlite_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
        Index(
            "uq_workflow_runs_active_general_task",
            "general_task_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
            sqlite_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
    )


class WorkflowTask(Base):
    __tablename__ = "workflow_tasks"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    workflow_run_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    professional_role: Mapped[str] = mapped_column(String(120), nullable=False)
    execution_priority: Mapped[int] = mapped_column(Integer, nullable=False)
    dependencies: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    agent_definition: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PENDING", server_default=text("'PENDING'")
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    retryable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    evidence_references: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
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

    run: Mapped[WorkflowRun] = relationship(back_populates="tasks")
    events: Mapped[list["WorkflowEvent"]] = relationship(back_populates="task")

    __table_args__ = (
        UniqueConstraint(
            "workflow_run_id",
            "agent_id",
            name="uq_workflow_tasks_run_agent",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', "
            "'NOT_CONFIGURED', 'BLOCKED', 'INTERRUPTED')",
            name="ck_workflow_tasks_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND retry_count >= 0",
            name="ck_workflow_tasks_attempt_counts",
        ),
        Index("ix_workflow_tasks_run_status", "workflow_run_id", "status"),
        Index(
            "ix_workflow_tasks_run_priority",
            "workflow_run_id",
            "execution_priority",
            "agent_id",
        ),
    )


class WorkflowEvent(Base):
    __tablename__ = "workflow_events"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    workflow_run_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    workflow_task_id: Mapped[UUID | None] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("workflow_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
    )

    run: Mapped[WorkflowRun] = relationship(back_populates="events")
    task: Mapped[WorkflowTask | None] = relationship(back_populates="events")

    __table_args__ = (
        Index("ix_workflow_events_run_created", "workflow_run_id", "created_at"),
    )
