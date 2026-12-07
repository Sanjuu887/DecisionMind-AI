import hashlib
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import PureWindowsPath
from typing import Annotated, Iterator
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.decision_exceptions import (
    DecisionNotFoundError,
    DecisionStateError,
    KnowledgeDocumentConflictError,
    KnowledgeDocumentNotFoundError,
    KnowledgeDocumentProcessingError,
    KnowledgeDocumentStorageError,
    UploadTooLargeError,
)
from app.db.session import get_db_session
from app.dependencies.request import get_current_user
from app.models.auth import User
from app.models.decision import Decision
from app.models.documents import DecisionDocument, KnowledgeDocument
from app.schemas.documents import (
    AttachDocumentRequest,
    KnowledgeDocumentListResponse,
    KnowledgeDocumentResponse,
    ImportPublicUrlRequest,
    ProcessedDocumentResponse,
)
from app.services.documents import (
    DocumentProcessingError,
    get_document_kind,
    process_document,
    read_processed_artifact,
    validate_upload,
)
from app.storage.local import (
    LocalFileStorage,
    StorageArea,
    StorageError,
    StorageFileTooLargeError,
    StorageFileNotFoundError,
)
from app.services.qdrant import get_qdrant_client
from qdrant_client.http import models as qdrant_models
from app.services.web_sources import SafeWebClient, WebSourceError, parse_public_page
from app.services.source_import import import_special_public_source

router = APIRouter(tags=["knowledge-base"])
SessionDependency = Annotated[Session, Depends(get_db_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]
YOUTUBE_WATCH_MAX_RESPONSE_BYTES = 3_000_000


@lru_cache(maxsize=1)
def get_local_storage() -> LocalFileStorage:
    settings = get_settings()
    return LocalFileStorage(
        settings.file_storage_root,
        settings.max_upload_file_size_bytes,
    )


def _owned_document(session: Session, user: User, document_id: UUID) -> KnowledgeDocument:
    document = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.owner_id == user.id,
        )
    )
    if document is None:
        raise KnowledgeDocumentNotFoundError("Document not found")
    return document


def _safe_filename(filename: str | None) -> str:
    if not filename:
        raise DocumentProcessingError("A filename is required")
    basename = PureWindowsPath(filename).name
    if (
        not basename
        or basename in {".", ".."}
        or len(basename) > 255
        or any(ord(character) < 32 or ord(character) == 127 for character in basename)
    ):
        raise DocumentProcessingError("The filename is invalid")
    return basename


def _run_processing(
    session: Session,
    document: KnowledgeDocument,
    storage: LocalFileStorage,
) -> KnowledgeDocument:
    prior_artifact_key = document.artifact_key
    source_metadata = document.processing_metadata.get("source")
    source_metadata = source_metadata if isinstance(source_metadata, dict) else None
    document.processing_status = "PROCESSING"
    document.processing_error = None
    document.processing_attempts += 1
    session.commit()
    try:
        processed = process_document(
            storage,
            document.storage_key,
            document.file_extension,
            document.category,
            source_metadata=source_metadata,
        )
    except DocumentProcessingError as exc:
        document.processing_status = "FAILED"
        document.processing_error = str(exc)
        document.processed_at = None
        session.commit()
        return document

    document.artifact_key = processed.artifact_key
    document.processing_metadata = {
        **processed.metadata,
        **({"source": source_metadata} if source_metadata else {}),
    }
    document.processing_status = "READY"
    document.processing_error = None
    document.vector_index_status = "NOT_CONFIGURED"
    document.processed_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(document)
    if prior_artifact_key:
        try:
            storage.delete(prior_artifact_key, StorageArea.PROCESSED_ARTIFACTS)
        except StorageFileNotFoundError:
            pass
    return document


@router.post(
    "/knowledge-documents",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_knowledge_document(
    user: CurrentUserDependency,
    session: SessionDependency,
    file: Annotated[UploadFile, File(...)],
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> KnowledgeDocument:
    try:
        filename = _safe_filename(file.filename)
        extension, category, expected_mime_type = get_document_kind(filename)
        validate_upload(file.file, extension, file.content_type, expected_mime_type)
    except DocumentProcessingError as exc:
        raise KnowledgeDocumentProcessingError(str(exc)) from exc

    storage_key = f"{uuid4()}{extension}"
    try:
        _, file_size, sha256 = storage.save_stream(storage_key, file.file)
    except StorageFileTooLargeError as exc:
        raise UploadTooLargeError(
            "The uploaded file exceeds the configured size limit"
        ) from exc
    except StorageError as exc:
        raise KnowledgeDocumentStorageError("The upload could not be stored") from exc
    finally:
        file.file.close()
    if file_size == 0:
        storage.delete(storage_key)
        raise KnowledgeDocumentProcessingError("Empty files cannot be processed")

    document = KnowledgeDocument(
        owner_id=user.id,
        original_filename=filename,
        storage_key=storage_key,
        file_extension=extension,
        mime_type=expected_mime_type,
        file_size_bytes=file_size,
        sha256=sha256,
        category=category,
        processing_status="UPLOADED",
    )
    session.add(document)
    try:
        session.commit()
        session.refresh(document)
    except SQLAlchemyError as exc:
        session.rollback()
        storage.delete(storage_key)
        raise KnowledgeDocumentStorageError("The uploaded file could not be registered") from exc
    return _run_processing(session, document, storage)


@router.post(
    "/knowledge-documents/from-url",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_public_url(
    payload: ImportPublicUrlRequest,
    user: CurrentUserDependency,
    session: SessionDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> KnowledgeDocument:
    try:
        hostname = (urlsplit(str(payload.url)).hostname or "").lower()
        is_youtube = (
            hostname == "youtu.be"
            or hostname == "youtube.com"
            or hostname.endswith(".youtube.com")
        )
        web_client = SafeWebClient(
            max_response_bytes=min(
                storage.max_file_size_bytes,
                YOUTUBE_WATCH_MAX_RESPONSE_BYTES if is_youtube else 1_000_000,
            )
        )
        imported_source = await import_special_public_source(
            str(payload.url),
            web_client,
        )
        if imported_source is None:
            response = await web_client.get(str(payload.url))
            page = parse_public_page(response)
            title = page.title
            source_metadata = page.model_payload()
            content = (
                f"# {page.title}\n\n"
                f"Source: {page.url}\n"
                f"Publisher: {page.publisher}\n"
                f"Retrieved: {page.retrieved_at}\n\n"
                f"{page.content}"
            )
        else:
            title = imported_source.title
            source_metadata = imported_source.metadata
            content = imported_source.content
    except WebSourceError as exc:
        raise KnowledgeDocumentProcessingError(
            f"The public source could not be imported: {exc}"
        ) from exc

    content = content.encode("utf-8")
    if len(content) > storage.max_file_size_bytes:
        raise UploadTooLargeError(
            "The extracted public source exceeds the configured storage limit"
        )
    filename_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip("-.")[:180]
    filename = f"{filename_slug or 'public-web-source'}.md"
    storage_key = f"{uuid4()}.md"
    try:
        storage.save(storage_key, content)
    except StorageError as exc:
        raise KnowledgeDocumentStorageError(
            "The public page could not be stored"
        ) from exc

    document = KnowledgeDocument(
        owner_id=user.id,
        original_filename=filename,
        storage_key=storage_key,
        file_extension=".md",
        mime_type="text/markdown",
        file_size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        category="DOCUMENT",
        processing_status="UPLOADED",
        processing_metadata={"source": source_metadata},
    )
    session.add(document)
    try:
        session.commit()
        session.refresh(document)
    except SQLAlchemyError as exc:
        session.rollback()
        storage.delete(storage_key)
        raise KnowledgeDocumentStorageError(
            "The public page could not be registered"
        ) from exc
    return _run_processing(session, document, storage)


@router.get(
    "/knowledge-documents",
    response_model=KnowledgeDocumentListResponse,
)
def list_knowledge_documents(
    user: CurrentUserDependency,
    session: SessionDependency,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    category: Annotated[str | None, Query(pattern="^(DOCUMENT|DATASET)$")] = None,
) -> KnowledgeDocumentListResponse:
    query = select(KnowledgeDocument).where(KnowledgeDocument.owner_id == user.id)
    if category:
        query = query.where(KnowledgeDocument.category == category)
    items = session.scalars(
        query.order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return KnowledgeDocumentListResponse(items=items)


@router.get(
    "/knowledge-documents/{document_id}",
    response_model=KnowledgeDocumentResponse,
)
def get_knowledge_document(
    document_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
) -> KnowledgeDocument:
    return _owned_document(session, user, document_id)


@router.get("/knowledge-documents/{document_id}/download")
def download_knowledge_document(
    document_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> StreamingResponse:
    document = _owned_document(session, user, document_id)
    if not storage.exists(document.storage_key):
        raise KnowledgeDocumentStorageError("The original file is unavailable")

    def stream() -> Iterator[bytes]:
        try:
            with storage.open_read(document.storage_key) as source:
                while block := source.read(1024 * 1024):
                    yield block
        except StorageFileNotFoundError as exc:
            raise KnowledgeDocumentStorageError("The original file is unavailable") from exc
        except StorageError as exc:
            raise KnowledgeDocumentStorageError("The original file could not be read") from exc

    return StreamingResponse(
        stream(),
        media_type=document.mime_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{quote(document.original_filename)}"
            )
        },
    )


@router.get(
    "/knowledge-documents/{document_id}/processed",
    response_model=ProcessedDocumentResponse,
)
def get_processed_document(
    document_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> ProcessedDocumentResponse:
    document = _owned_document(session, user, document_id)
    if document.processing_status != "READY" or not document.artifact_key:
        raise KnowledgeDocumentConflictError("Processed content is not available")
    try:
        return ProcessedDocumentResponse(**read_processed_artifact(storage, document.artifact_key))
    except DocumentProcessingError as exc:
        raise KnowledgeDocumentStorageError(str(exc)) from exc


@router.post(
    "/knowledge-documents/{document_id}/retry",
    response_model=KnowledgeDocumentResponse,
)
def retry_knowledge_document(
    document_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> KnowledgeDocument:
    document = _owned_document(session, user, document_id)
    if document.processing_status not in {"FAILED", "UPLOADED"}:
        raise KnowledgeDocumentConflictError("Only failed documents can be retried")
    return _run_processing(session, document, storage)


@router.delete(
    "/knowledge-documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_knowledge_document(
    document_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
    storage: Annotated[LocalFileStorage, Depends(get_local_storage)],
) -> Response:
    document = _owned_document(session, user, document_id)
    attached = session.scalar(
        select(DecisionDocument.id)
        .where(
            DecisionDocument.knowledge_document_id == document.id,
            DecisionDocument.owner_id == user.id,
        )
    )
    if attached is not None:
        raise KnowledgeDocumentConflictError(
            "Detach this document from decisions before deleting it"
        )
    artifact_key = document.artifact_key
    if document.vector_index_status != "NOT_CONFIGURED":
        try:
            qdrant = get_qdrant_client()
            collection_names = {
                item.name for item in qdrant.get_collections().collections
            }
            if "decisionmind_evidence" in collection_names:
                qdrant.delete(
                    collection_name="decisionmind_evidence",
                    points_selector=qdrant_models.FilterSelector(
                        filter=qdrant_models.Filter(
                            must=[
                                qdrant_models.FieldCondition(
                                    key="document_id",
                                    match=qdrant_models.MatchValue(
                                        value=str(document.id),
                                    ),
                                ),
                            ]
                        )
                    ),
                    wait=True,
                )
        except Exception as exc:
            raise KnowledgeDocumentStorageError(
                "Indexed evidence could not be synchronized"
            ) from exc
    session.delete(document)
    session.commit()
    try:
        storage.delete(document.storage_key)
    except StorageFileNotFoundError:
        pass
    except StorageError as exc:
        raise KnowledgeDocumentStorageError("The original file could not be deleted") from exc
    if artifact_key:
        try:
            storage.delete(artifact_key, StorageArea.PROCESSED_ARTIFACTS)
        except StorageFileNotFoundError:
            pass
        except StorageError as exc:
            raise KnowledgeDocumentStorageError("Processed content could not be deleted") from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/decisions/{decision_id}/documents",
    response_model=KnowledgeDocumentListResponse,
)
def list_decision_documents(
    decision_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
) -> KnowledgeDocumentListResponse:
    _owned_decision(session, user, decision_id)
    items = session.scalars(
        select(KnowledgeDocument)
        .join(
            DecisionDocument,
            DecisionDocument.knowledge_document_id == KnowledgeDocument.id,
        )
        .where(
            DecisionDocument.owner_id == user.id,
            DecisionDocument.decision_id == decision_id,
            KnowledgeDocument.owner_id == user.id,
        )
        .order_by(KnowledgeDocument.original_filename.asc())
    ).all()
    return KnowledgeDocumentListResponse(items=items)


@router.post(
    "/decisions/{decision_id}/documents",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def attach_decision_document(
    decision_id: UUID,
    payload: AttachDocumentRequest,
    user: CurrentUserDependency,
    session: SessionDependency,
) -> KnowledgeDocument:
    decision = _owned_decision(session, user, decision_id)
    if decision.status != "DRAFT":
        raise DecisionStateError("Submitted decisions cannot be modified")
    document = _owned_document(session, user, payload.document_id)
    if document.processing_status != "READY":
        raise KnowledgeDocumentConflictError("Only processed documents can be attached")
    association = DecisionDocument(
        decision_id=decision.id,
        knowledge_document_id=document.id,
        owner_id=user.id,
    )
    session.add(association)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise KnowledgeDocumentConflictError(
            "This document is already attached to the decision"
        ) from exc
    return document


@router.delete(
    "/decisions/{decision_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def detach_decision_document(
    decision_id: UUID,
    document_id: UUID,
    user: CurrentUserDependency,
    session: SessionDependency,
) -> Response:
    decision = _owned_decision(session, user, decision_id)
    if decision.status != "DRAFT":
        raise DecisionStateError("Submitted decisions cannot be modified")
    association = session.scalar(
        select(DecisionDocument).where(
            DecisionDocument.decision_id == decision_id,
            DecisionDocument.knowledge_document_id == document_id,
            DecisionDocument.owner_id == user.id,
        )
    )
    if association is None:
        raise KnowledgeDocumentNotFoundError("Document association not found")
    session.delete(association)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _owned_decision(session: Session, user: User, decision_id: UUID) -> Decision:
    decision = session.scalar(
        select(Decision).where(
            Decision.id == decision_id,
            Decision.user_id == user.id,
        )
    )
    if decision is None:
        raise DecisionNotFoundError("Decision not found")
    return decision
