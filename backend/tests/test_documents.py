import json
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.api.v1.routes import documents as documents_route
from app.main import app
from app.models.auth import User
from app.models.documents import DecisionDocument, KnowledgeDocument
from app.storage.local import LocalFileStorage
from app.api.v1.routes.documents import get_local_storage
from app.services.web_sources import WebResponse


def register(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Knowledge Base Tester",
            "email": email,
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def test_document_upload_processing_ownership_and_decision_associations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'documents.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )
    storage = LocalFileStorage(tmp_path / "storage", max_file_size_bytes=1024 * 1024)

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_local_storage] = lambda: storage

    def reject_unconfigured_qdrant_access() -> None:
        raise AssertionError("Unindexed documents must not access Qdrant")

    monkeypatch.setattr(
        documents_route,
        "get_qdrant_client",
        reject_unconfigured_qdrant_access,
    )
    try:
        with TestClient(app) as client:
            owner_token = register(client, "knowledge-owner@example.com")
            other_token = register(client, "knowledge-other@example.com")
            owner_headers = {"Authorization": f"Bearer {owner_token}"}
            other_headers = {"Authorization": f"Bearer {other_token}"}

            uploaded = client.post(
                "/api/v1/knowledge-documents",
                headers=owner_headers,
                files={"file": ("market-notes.txt", b"Useful market evidence.", "text/plain")},
            )
            assert uploaded.status_code == 201
            document = uploaded.json()
            assert document["processing_status"] == "READY"
            assert document["category"] == "DOCUMENT"
            assert document["processing_metadata"]["chunk_count"] == 1
            assert "storage_key" not in document
            assert "owner_id" not in document

            processed = client.get(
                f"/api/v1/knowledge-documents/{document['id']}/processed",
                headers=owner_headers,
            )
            assert processed.status_code == 200
            assert processed.json()["chunks"][0]["text"] == "Useful market evidence."
            assert processed.json()["chunks"][0]["source"] == {"source": "text_file"}

            download = client.get(
                f"/api/v1/knowledge-documents/{document['id']}/download",
                headers=owner_headers,
            )
            assert download.status_code == 200
            assert download.content == b"Useful market evidence."
            assert client.get(
                f"/api/v1/knowledge-documents/{document['id']}",
                headers=other_headers,
            ).status_code == 404

            dataset = client.post(
                "/api/v1/knowledge-documents",
                headers=owner_headers,
                files={
                    "file": (
                        "budget.csv",
                        b"category,amount\nstaff,10\ntravel,20\n",
                        "text/csv",
                    )
                },
            )
            assert dataset.status_code == 201
            dataset_info = client.get(
                f"/api/v1/knowledge-documents/{dataset.json()['id']}/processed",
                headers=owner_headers,
            )
            assert dataset_info.status_code == 200
            assert dataset_info.json()["metadata"]["row_count"] == 2
            assert dataset_info.json()["metadata"]["column_count"] == 2

            malformed_pdf = client.post(
                "/api/v1/knowledge-documents",
                headers=owner_headers,
                files={
                    "file": (
                        "broken.pdf",
                        b"%PDF-not-a-valid-document",
                        "application/pdf",
                    )
                },
            )
            assert malformed_pdf.status_code == 201
            assert malformed_pdf.json()["processing_status"] == "FAILED"
            assert malformed_pdf.json()["processing_error"] == "The file could not be processed"
            retried = client.post(
                f"/api/v1/knowledge-documents/{malformed_pdf.json()['id']}/retry",
                headers=owner_headers,
            )
            assert retried.status_code == 200
            assert retried.json()["processing_attempts"] == 2

            decision = client.post(
                "/api/v1/decisions",
                headers=owner_headers,
                json={
                    "title": "Select a launch market",
                    "problem_statement": "Which market should be selected?",
                    "alternatives": ["North", "South"],
                },
            )
            assert decision.status_code == 201
            decision_id = decision.json()["id"]
            attached = client.post(
                f"/api/v1/decisions/{decision_id}/documents",
                headers=owner_headers,
                json={"document_id": document["id"]},
            )
            assert attached.status_code == 201
            assert client.get(
                f"/api/v1/decisions/{decision_id}/documents",
                headers=owner_headers,
            ).json()["items"][0]["id"] == document["id"]
            assert client.post(
                f"/api/v1/decisions/{decision_id}/documents",
                headers=other_headers,
                json={"document_id": document["id"]},
            ).status_code == 404
            assert client.delete(
                f"/api/v1/knowledge-documents/{document['id']}",
                headers=owner_headers,
            ).status_code == 409
            assert client.delete(
                f"/api/v1/decisions/{decision_id}/documents/{document['id']}",
                headers=owner_headers,
            ).status_code == 204
            assert client.delete(
                f"/api/v1/knowledge-documents/{document['id']}",
                headers=owner_headers,
            ).status_code == 204
            assert client.delete(
                f"/api/v1/knowledge-documents/{dataset.json()['id']}",
                headers=owner_headers,
            ).status_code == 204
            assert client.delete(
                f"/api/v1/knowledge-documents/{malformed_pdf.json()['id']}",
                headers=owner_headers,
            ).status_code == 204
            assert list((storage.root / "original_uploads").iterdir()) == []
            assert list((storage.root / "processed_artifacts").iterdir()) == []
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_document_upload_rejects_unsupported_and_mismatched_files(
    tmp_path: Path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'documents-validation.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )
    storage = LocalFileStorage(tmp_path / "storage", max_file_size_bytes=8)

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_local_storage] = lambda: storage
    try:
        with TestClient(app) as client:
            token = register(client, "knowledge-validation@example.com")
            headers = {"Authorization": f"Bearer {token}"}
            unsupported = client.post(
                "/api/v1/knowledge-documents",
                headers=headers,
                files={"file": ("payload.exe", b"binary", "application/octet-stream")},
            )
            assert unsupported.status_code == 422
            mismatch = client.post(
                "/api/v1/knowledge-documents",
                headers=headers,
                files={"file": ("notes.txt", b"valid", "application/pdf")},
            )
            assert mismatch.status_code == 422
            too_large = client.post(
                "/api/v1/knowledge-documents",
                headers=headers,
                files={"file": ("notes.txt", b"this is too large", "text/plain")},
            )
            assert too_large.status_code == 413
            assert client.get(
                "/api/v1/knowledge-documents",
                headers=headers,
            ).json()["items"] == []
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_public_url_import_preserves_provenance_and_owner_scope(
    tmp_path: Path,
    monkeypatch,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'url-import.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )
    storage = LocalFileStorage(tmp_path / "url-storage", 1024 * 1024)

    class FakeSafeWebClient:
        def __init__(self, **kwargs):
            pass

        async def get(self, url, *, allowed_content_types=None):
            return WebResponse(
                url="https://example.org/research",
                content_type="text/html; charset=utf-8",
                body=(
                    b"<html><head><title>Research report</title>"
                    b'<meta property="og:site_name" content="Example Research">'
                    b"</head><body><article>"
                    b"<p>Multi-agent systems improve organizational decision quality.</p>"
                    b"<p>Evidence and human oversight remain important limitations.</p>"
                    b"</article></body></html>"
                ),
            )

    monkeypatch.setattr(
        "app.api.v1.routes.documents.SafeWebClient",
        FakeSafeWebClient,
    )

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_local_storage] = lambda: storage
    try:
        with TestClient(app) as client:
            owner_token = register(client, "url-owner@example.com")
            other_token = register(client, "url-other@example.com")
            owner_headers = {"Authorization": f"Bearer {owner_token}"}
            other_headers = {"Authorization": f"Bearer {other_token}"}
            imported = client.post(
                "/api/v1/knowledge-documents/from-url",
                headers=owner_headers,
                json={"url": "https://example.org/research"},
            )
            assert imported.status_code == 201, imported.text
            document = imported.json()
            assert document["processing_status"] == "READY"
            assert document["processing_metadata"]["source"]["url"] == (
                "https://example.org/research"
            )

            processed = client.get(
                f"/api/v1/knowledge-documents/{document['id']}/processed",
                headers=owner_headers,
            )
            assert processed.status_code == 200
            source = processed.json()["chunks"][0]["source"]
            assert source["url"] == "https://example.org/research"
            assert source["publisher"] == "Example Research"
            assert client.get(
                f"/api/v1/knowledge-documents/{document['id']}",
                headers=other_headers,
            ).status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_youtube_url_import_persists_transcript_provenance(tmp_path: Path, monkeypatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'youtube-import.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="test-secret-at-least-32-characters",
    )
    storage = LocalFileStorage(tmp_path / "youtube-storage", 5_000_000)
    response_limits: list[int] = []
    video_id = "abcdefghijk"
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    caption_url = "https://www.youtube.com/api/timedtext"
    player = {
        "videoDetails": {"title": "Public decision talk", "author": "Example Channel"},
        "captions": {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {
                        "baseUrl": caption_url,
                        "languageCode": "en",
                        "kind": "asr",
                    }
                ]
            }
        },
    }

    class FakeSafeWebClient:
        def __init__(self, **kwargs):
            response_limits.append(kwargs["max_response_bytes"])

        async def get(self, url, *, allowed_content_types=None):
            if "timedtext" in url:
                body = json.dumps(
                    {
                        "events": [
                            {
                                "tStartMs": 2500,
                                "segs": [{"utf8": "A transcript passage."}],
                            }
                        ]
                    }
                ).encode()
                return WebResponse(
                    url=caption_url,
                    content_type="application/json",
                    body=body,
                )
            return WebResponse(
                url=watch_url,
                content_type="text/html; charset=utf-8",
                body=f"ytInitialPlayerResponse = {json.dumps(player)};".encode(),
            )

    monkeypatch.setattr(
        "app.api.v1.routes.documents.SafeWebClient",
        FakeSafeWebClient,
    )

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_local_storage] = lambda: storage
    try:
        with TestClient(app) as client:
            token = register(client, "youtube-owner@example.com")
            headers = {"Authorization": f"Bearer {token}"}
            response = client.post(
                "/api/v1/knowledge-documents/from-url",
                headers=headers,
                json={"url": f"https://youtu.be/{video_id}"},
            )
            assert response.status_code == 201, response.text
            assert response_limits == [3_000_000]
            document = response.json()
            assert document["processing_status"] == "READY"
            assert document["processing_metadata"]["source"]["source_type"] == (
                "youtube_transcript"
            )

            processed = client.get(
                f"/api/v1/knowledge-documents/{document['id']}/processed",
                headers=headers,
            )
            assert processed.status_code == 200
            chunk = processed.json()["chunks"][0]
            assert "[00:02] A transcript passage." in chunk["text"]
            assert chunk["source"]["source"] == "youtube_transcript"
            assert chunk["source"]["video_id"] == video_id
            assert chunk["source"]["language"] == "en"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL is not configured",
)
def test_knowledge_documents_persist_and_remain_owner_scoped_in_postgres(
    tmp_path: Path,
) -> None:
    database_url = os.environ["TEST_DATABASE_URL"]
    engine = create_engine(database_url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url=database_url,
        jwt_secret="live-knowledge-base-integration-secret",
    )
    storage = LocalFileStorage(tmp_path / "live-document-storage", 1024 * 1024)
    previous_overrides = app.dependency_overrides.copy()
    created_user_ids: set[UUID] = set()
    marker = uuid4().hex

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_local_storage] = lambda: storage
    try:
        with TestClient(app) as client:
            owner_token = register(
                client,
                f"kb-live-{marker}-owner@example.invalid",
            )
            other_token = register(
                client,
                f"kb-live-{marker}-other@example.invalid",
            )
            with factory() as session:
                owner_id = session.scalar(
                    select(User.id).where(
                        User.email == f"kb-live-{marker}-owner@example.invalid"
                    )
                )
                other_id = session.scalar(
                    select(User.id).where(
                        User.email == f"kb-live-{marker}-other@example.invalid"
                    )
                )
                assert owner_id is not None
                assert other_id is not None
                created_user_ids.update({owner_id, other_id})

            owner_headers = {"Authorization": f"Bearer {owner_token}"}
            other_headers = {"Authorization": f"Bearer {other_token}"}
            uploaded = client.post(
                "/api/v1/knowledge-documents",
                headers=owner_headers,
                files={
                    "file": (
                        "live-source.txt",
                        f"Live PostgreSQL document {marker}".encode(),
                        "text/plain",
                    )
                },
            )
            assert uploaded.status_code == 201
            document_id = UUID(uploaded.json()["id"])
            assert uploaded.json()["processing_status"] == "READY"
            with factory() as session:
                document = session.get(KnowledgeDocument, document_id)
                assert document is not None
                assert document.owner_id == owner_id
                assert document.processing_status == "READY"
                assert document.sha256
                assert document.artifact_key

            decision = client.post(
                "/api/v1/decisions",
                headers=owner_headers,
                json={
                    "title": f"Live document decision {marker}",
                    "problem_statement": "Verify a persisted owner-scoped attachment.",
                },
            )
            assert decision.status_code == 201
            decision_id = UUID(decision.json()["id"])
            attached = client.post(
                f"/api/v1/decisions/{decision_id}/documents",
                headers=owner_headers,
                json={"document_id": str(document_id)},
            )
            assert attached.status_code == 201
            with factory() as session:
                association = session.scalar(
                    select(DecisionDocument).where(
                        DecisionDocument.decision_id == decision_id,
                        DecisionDocument.knowledge_document_id == document_id,
                    )
                )
                assert association is not None
                assert association.owner_id == owner_id
                assert client.get(
                    f"/api/v1/knowledge-documents/{document_id}",
                    headers=other_headers,
                ).status_code == 404
                assert client.get(
                    f"/api/v1/decisions/{decision_id}/documents",
                    headers=other_headers,
                ).status_code == 404

            assert client.delete(
                f"/api/v1/decisions/{decision_id}/documents/{document_id}",
                headers=owner_headers,
            ).status_code == 204
            assert client.delete(
                f"/api/v1/knowledge-documents/{document_id}",
                headers=owner_headers,
            ).status_code == 204
            with factory() as session:
                assert session.get(KnowledgeDocument, document_id) is None
                assert session.scalar(
                    select(DecisionDocument.id).where(
                        DecisionDocument.knowledge_document_id == document_id
                    )
                ) is None
            assert list((storage.root / "original_uploads").iterdir()) == []
            assert list((storage.root / "processed_artifacts").iterdir()) == []
    finally:
        try:
            with factory() as cleanup:
                for user_id in created_user_ids:
                    user = cleanup.get(User, user_id)
                    if user is not None:
                        cleanup.delete(user)
                cleanup.commit()
                assert not cleanup.scalars(
                    select(User.id).where(User.id.in_(created_user_ids))
                ).all()
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous_overrides)
            engine.dispose()
