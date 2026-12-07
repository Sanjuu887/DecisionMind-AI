"""Add user-owned knowledge documents and decision associations."""

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import UUID

revision: str = "0005_knowledge_documents"
down_revision: str | None = "0004_problem_understanding"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("artifact_key", sa.String(length=255), nullable=True),
        sa.Column("file_extension", sa.String(length=16), nullable=False),
        sa.Column("mime_type", sa.String(length=127), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column(
            "processing_status",
            sa.String(length=16),
            server_default=sa.text("'UPLOADED'"),
            nullable=False,
        ),
        sa.Column("processing_error", sa.Text(), nullable=True),
        sa.Column("processing_metadata", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "vector_index_status",
            sa.String(length=24),
            server_default=sa.text("'NOT_CONFIGURED'"),
            nullable=False,
        ),
        sa.Column("processing_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('DOCUMENT', 'DATASET')",
            name="ck_knowledge_documents_category",
        ),
        sa.CheckConstraint(
            "processing_status IN ('UPLOADED', 'VALIDATING', 'PROCESSING', 'READY', 'FAILED')",
            name="ck_knowledge_documents_status",
        ),
        sa.CheckConstraint(
            "vector_index_status IN ('NOT_CONFIGURED', 'PENDING', 'INDEXED', 'FAILED')",
            name="ck_knowledge_documents_vector_status",
        ),
        sa.CheckConstraint("file_size_bytes > 0", name="ck_knowledge_documents_file_size"),
    )
    op.create_index(
        "ix_knowledge_documents_owner_created",
        "knowledge_documents",
        ["owner_id", "created_at"],
    )
    op.create_index(
        "ix_knowledge_documents_owner_status",
        "knowledge_documents",
        ["owner_id", "processing_status"],
    )
    op.create_table(
        "decision_documents",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "decision_id",
            UUID(as_uuid=True),
            sa.ForeignKey("decisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "knowledge_document_id",
            UUID(as_uuid=True),
            sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attached_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.UniqueConstraint(
            "decision_id",
            "knowledge_document_id",
            name="uq_decision_documents_pair",
        ),
    )
    op.create_index(
        "ix_decision_documents_owner_decision",
        "decision_documents",
        ["owner_id", "decision_id"],
    )
    op.create_index(
        "ix_decision_documents_document_id",
        "decision_documents",
        ["knowledge_document_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_decision_documents_document_id", table_name="decision_documents")
    op.drop_index("ix_decision_documents_owner_decision", table_name="decision_documents")
    op.drop_table("decision_documents")
    op.drop_index("ix_knowledge_documents_owner_status", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_owner_created", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")
