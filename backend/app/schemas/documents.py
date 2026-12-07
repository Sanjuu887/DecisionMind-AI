from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field


class KnowledgeDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    original_filename: str
    file_extension: str
    mime_type: str
    file_size_bytes: int
    sha256: str
    category: Literal["DOCUMENT", "DATASET"]
    processing_status: Literal["UPLOADED", "VALIDATING", "PROCESSING", "READY", "FAILED"]
    processing_error: str | None
    processing_metadata: dict[str, object]
    vector_index_status: Literal["NOT_CONFIGURED", "PENDING", "INDEXED", "FAILED"]
    processing_attempts: int
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None


class KnowledgeDocumentListResponse(BaseModel):
    items: list[KnowledgeDocumentResponse]


class AttachDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID


class ImportPublicUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: AnyHttpUrl


class ProcessedDocumentResponse(BaseModel):
    kind: Literal["document_chunks", "dataset_summary"]
    chunks: list[dict[str, object]] = Field(default_factory=list)
    metadata: dict[str, object] = Field(default_factory=dict)
