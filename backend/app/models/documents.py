from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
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


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    owner_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    artifact_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(127), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="UPLOADED", server_default=text("'UPLOADED'")
    )
    processing_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    processing_metadata: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    vector_index_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="NOT_CONFIGURED",
        server_default=text("'NOT_CONFIGURED'"),
    )
    processing_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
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
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "category IN ('DOCUMENT', 'DATASET')", name="ck_knowledge_documents_category"
        ),
        CheckConstraint(
            "processing_status IN "
            "('UPLOADED', 'VALIDATING', 'PROCESSING', 'READY', 'FAILED')",
            name="ck_knowledge_documents_status",
        ),
        CheckConstraint(
            "vector_index_status IN "
            "('NOT_CONFIGURED', 'PENDING', 'INDEXED', 'FAILED')",
            name="ck_knowledge_documents_vector_status",
        ),
        CheckConstraint("file_size_bytes > 0", name="ck_knowledge_documents_file_size"),
        Index("ix_knowledge_documents_owner_created", "owner_id", "created_at"),
        Index("ix_knowledge_documents_owner_status", "owner_id", "processing_status"),
    )


class DecisionDocument(Base):
    __tablename__ = "decision_documents"

    id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    decision_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("decisions.id", ondelete="CASCADE"),
        nullable=False,
    )
    knowledge_document_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[UUID] = mapped_column(
        SQL_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    attached_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("timezone('utc', now())"),
    )

    __table_args__ = (
        UniqueConstraint(
            "decision_id",
            "knowledge_document_id",
            name="uq_decision_documents_pair",
        ),
        Index("ix_decision_documents_owner_decision", "owner_id", "decision_id"),
        Index("ix_decision_documents_document_id", "knowledge_document_id"),
    )
