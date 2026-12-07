import asyncio
import base64
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app.services import source_import
from app.services.documents import process_document, read_processed_artifact
from app.services.source_import import import_special_public_source
from app.services.web_sources import WebResponse, WebSourceError
from app.storage.local import LocalFileStorage


class FakeSourceClient:
    def __init__(self, responses: dict[str, WebResponse]) -> None:
        self.responses = responses
        self.requested_urls: list[str] = []
        self.requested_accept_headers: list[str | None] = []

    async def get(
        self,
        url: str,
        *,
        allowed_content_types=None,
        accept_header: str | None = None,
    ) -> WebResponse:
        self.requested_urls.append(url)
        self.requested_accept_headers.append(accept_header)
        parsed = urlsplit(url)
        key = f"{parsed.hostname}{parsed.path}"
        if key not in self.responses:
            raise AssertionError(f"Unexpected source request: {key}")
        return self.responses[key]


def _json_response(url: str, payload: dict[str, object]) -> WebResponse:
    return WebResponse(
        url=url,
        content_type="application/json",
        body=json.dumps(payload).encode(),
    )


def test_youtube_import_preserves_transcript_timestamp_and_source_metadata() -> None:
    video_id = "abcdefghijk"
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    caption_url = "https://www.youtube.com/api/timedtext"
    player = {
        "videoDetails": {"title": "Decision research", "author": "Example Channel"},
        "microformat": {
            "playerMicroformatRenderer": {"publishDate": "2026-01-02"}
        },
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
    client = FakeSourceClient(
        {
            "www.youtube.com/watch": WebResponse(
                url=watch_url,
                content_type="text/html; charset=utf-8",
                body=(
                    "ytInitialPlayerResponse = "
                    f"{json.dumps(player)};"
                ).encode(),
            ),
            "www.youtube.com/api/timedtext": _json_response(
                caption_url,
                {
                    "events": [
                        {
                            "tStartMs": 1500,
                            "segs": [{"utf8": "Evidence matters."}],
                        }
                    ]
                },
            ),
        }
    )

    imported = asyncio.run(
        import_special_public_source(
            f"https://youtu.be/{video_id}",
            client,
        )
    )

    assert imported is not None
    assert imported.metadata["source_type"] == "youtube_transcript"
    assert imported.metadata["video_id"] == video_id
    assert imported.metadata["language"] == "en"
    assert imported.metadata["transcript_kind"] == "automatic"
    assert imported.metadata["publisher"] == "Example Channel"
    assert "[00:01] Evidence matters." in imported.content
    assert any("fmt=json3" in url for url in client.requested_urls)


def test_youtube_import_reports_missing_transcript() -> None:
    video_id = "abcdefghijk"
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    player = {
        "videoDetails": {"title": "No captions"},
        "captions": {"playerCaptionsTracklistRenderer": {"captionTracks": []}},
    }
    client = FakeSourceClient(
        {
            "www.youtube.com/watch": WebResponse(
                url=watch_url,
                content_type="text/html",
                body=f"ytInitialPlayerResponse = {json.dumps(player)};".encode(),
            )
        }
    )

    with pytest.raises(WebSourceError, match="does not expose a transcript"):
        asyncio.run(
            import_special_public_source(watch_url, client)
        )


def test_youtube_import_prefers_manual_caption_track() -> None:
    automatic = {
        "baseUrl": "https://www.youtube.com/api/timedtext?lang=en&kind=asr",
        "languageCode": "en",
        "kind": "asr",
    }
    manual = {
        "baseUrl": "https://www.youtube.com/api/timedtext?lang=en",
        "languageCode": "en",
    }

    assert source_import._preferred_caption_track([automatic, manual]) == manual


def test_youtube_import_reports_html_caption_response_as_unavailable() -> None:
    video_id = "abcdefghijk"
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    caption_url = "https://www.youtube.com/api/timedtext"
    player = {
        "videoDetails": {"title": "Caption access test"},
        "captions": {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {"baseUrl": caption_url, "languageCode": "en"}
                ]
            }
        },
    }
    client = FakeSourceClient(
        {
            "www.youtube.com/watch": WebResponse(
                url=watch_url,
                content_type="text/html",
                body=f"ytInitialPlayerResponse = {json.dumps(player)};".encode(),
            ),
            "www.youtube.com/api/timedtext": WebResponse(
                url=caption_url,
                content_type="text/html; charset=utf-8",
                body=b"",
            ),
        }
    )

    with pytest.raises(WebSourceError) as error:
        asyncio.run(import_special_public_source(watch_url, client))

    assert error.value.code == "youtube_transcript_unavailable"


def test_github_import_is_bounded_and_keeps_file_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(source_import, "MAX_GITHUB_FILES", 2)
    repository_api = "https://api.github.com/repos/acme/decision"
    commit_sha = "a" * 40
    tree_url = f"{repository_api}/git/trees/{commit_sha}?recursive=1"
    tree = {
        "truncated": False,
        "tree": [
            {"path": "README.md", "type": "blob", "size": 20},
            {"path": "src/main.py", "type": "blob", "size": 20},
            {"path": "docs/guide.md", "type": "blob", "size": 20},
            {"path": ".env", "type": "blob", "size": 20},
            {
                "path": "node_modules/example/index.py",
                "type": "blob",
                "size": 20,
            },
        ],
    }
    readme_url = f"{repository_api}/contents/README.md?ref={commit_sha}"
    guide_url = f"{repository_api}/contents/docs/guide.md?ref={commit_sha}"

    def encoded_file(url: str, text: str) -> WebResponse:
        return _json_response(
            url,
            {
                "encoding": "base64",
                "content": base64.b64encode(text.encode()).decode(),
            },
        )

    client = FakeSourceClient(
        {
            "api.github.com/repos/acme/decision": _json_response(
                repository_api,
                {"full_name": "acme/decision", "default_branch": "main"},
            ),
            "api.github.com/repos/acme/decision/commits/main": _json_response(
                f"{repository_api}/commits/main",
                {"sha": commit_sha},
            ),
            f"api.github.com/repos/acme/decision/git/trees/{commit_sha}": _json_response(
                tree_url,
                tree,
            ),
            "api.github.com/repos/acme/decision/contents/README.md": encoded_file(
                readme_url,
                "DecisionMind supports grounded decisions.",
            ),
            "api.github.com/repos/acme/decision/contents/docs/guide.md": encoded_file(
                guide_url,
                "Evidence references include exact source paths.",
            ),
        }
    )

    imported = asyncio.run(
        import_special_public_source(
            "https://github.com/acme/decision",
            client,
        )
    )

    assert imported is not None
    assert imported.metadata["source_type"] == "github_repository"
    assert imported.metadata["commit_sha"] == commit_sha
    assert imported.metadata["partial"] is True
    assert imported.metadata["candidate_file_count"] == 3
    assert imported.metadata["selected_file_count"] == 2
    assert not any(".env" in url for url in client.requested_urls)
    assert all(
        accept_header == "application/vnd.github+json"
        for accept_header in client.requested_accept_headers
    )
    assert all(f"ref={commit_sha}" in url for url in client.requested_urls if "/contents/" in url)

    storage = LocalFileStorage(tmp_path / "source-storage", 1_000_000)
    storage.save("repository.md", imported.content.encode())
    processed = process_document(
        storage,
        "repository.md",
        ".md",
        "DOCUMENT",
        source_metadata=imported.metadata,
    )
    artifact = read_processed_artifact(storage, processed.artifact_key)
    sources = [chunk["source"] for chunk in artifact["chunks"]]

    assert {source["path"] for source in sources} == {
        "README.md",
        "docs/guide.md",
    }
    assert all(source["source"] == "github_file" for source in sources)
    assert all(source["repository"] == "acme/decision" for source in sources)
    assert all(source["commit_sha"] == commit_sha for source in sources)
    assert all(source["partial"] is True for source in sources)
    assert all("_file_sections" not in source for source in sources)
