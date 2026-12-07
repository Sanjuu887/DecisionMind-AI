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
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class DecisionUnderstanding(Base):
    __tablename__ = "decision_understandings"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    decision_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decisions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    readiness_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NEEDS_INFORMATION"
    )
    structured_data: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    user_overrides: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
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
        CheckConstraint(
            "readiness_status IN "
            "('NEEDS_INFORMATION', 'READY_FOR_REVIEW', 'CONFIRMED', 'BLOCKED')",
            name="ck_decision_understandings_readiness",
        ),
        Index("ix_decision_understandings_readiness", "readiness_status"),
    )


class UnderstandingRevision(Base):
    __tablename__ = "understanding_revisions"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    understanding_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decision_understandings.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    changed_by_user_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("timezone('utc', now())"),
    )

    __table_args__ = (
        UniqueConstraint(
            "understanding_id", "version", name="uq_understanding_revision_version"
        ),
        Index("ix_understanding_revisions_understanding_id", "understanding_id"),
    )


class InformationGap(Base):
    __tablename__ = "information_gaps"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    understanding_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decision_understandings.id", ondelete="CASCADE"),
        nullable=False,
    )
    gap_key: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    why_it_matters: Mapped[str] = mapped_column(Text, nullable=False)
    blocks_readiness: Mapped[bool] = mapped_column(Boolean, nullable=False)
    recommended_resolution: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="OPEN", server_default=text("'OPEN'")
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
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "understanding_id", "gap_key", name="uq_information_gap_key"
        ),
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_information_gaps_severity",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'RESOLVED', 'DEFERRED')",
            name="ck_information_gaps_status",
        ),
        Index("ix_information_gaps_understanding_status", "understanding_id", "status"),
    )


class FollowUpQuestion(Base):
    __tablename__ = "follow_up_questions"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    understanding_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decision_understandings.id", ondelete="CASCADE"),
        nullable=False,
    )
    gap_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("information_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_key: Mapped[str] = mapped_column(String(100), nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    target_field: Mapped[str] = mapped_column(String(40), nullable=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    expected_response_type: Mapped[str] = mapped_column(String(24), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    available_options: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="PENDING", server_default=text("'PENDING'")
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
            "understanding_id", "question_key", name="uq_follow_up_question_key"
        ),
        CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_follow_up_questions_priority",
        ),
        CheckConstraint(
            "expected_response_type IN "
            "('SHORT_TEXT', 'LONG_TEXT', 'NUMBER', 'DATE', 'SINGLE_CHOICE', "
            "'MULTIPLE_CHOICE', 'BOOLEAN')",
            name="ck_follow_up_questions_response_type",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'ANSWERED', 'SKIPPED')",
            name="ck_follow_up_questions_status",
        ),
        Index("ix_follow_up_questions_understanding_status", "understanding_id", "status"),
    )


class FollowUpAnswer(Base):
    __tablename__ = "follow_up_answers"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    question_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("follow_up_questions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    answered_by_user_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    answer_value: Mapped[object] = mapped_column(JSON, nullable=False)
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
