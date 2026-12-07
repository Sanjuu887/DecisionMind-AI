from __future__ import annotations

import base64
import json
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from app.services.web_sources import (
    SafeWebClient,
    WebSourceError,
    canonical_public_url,
)

MAX_GITHUB_FILES = 20
MAX_GITHUB_FILE_BYTES = 64_000
MAX_GITHUB_TOTAL_CHARACTERS = 250_000
MAX_YOUTUBE_TRANSCRIPT_CHARACTERS = 250_000

_GITHUB_TEXT_EXTENSIONS = {
    ".css",
    ".cs",
    ".go",
    ".html",
    ".java",
    ".js",
    ".json",
    ".markdown",
    ".md",
    ".py",
    ".rs",
    ".rst",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
_GITHUB_IGNORED_DIRECTORIES = {
    ".git",
    ".idea",
    ".venv",
    ".vscode",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "site-packages",
    "target",
    "venv",
    "vendor",
}
_GITHUB_SENSITIVE_NAMES = {
    ".env",
    "credentials",
    "id_rsa",
    "private_key",
    "secrets",
}


@dataclass(frozen=True)
class ImportedSource:
    title: str
    content: str
    metadata: dict[str, object]


async def import_special_public_source(
    url: str,
    client: SafeWebClient,
) -> ImportedSource | None:
    canonical = canonical_public_url(url)
    parsed = urlsplit(canonical)
    hostname = (parsed.hostname or "").lower()
    if hostname == "github.com" or hostname == "www.github.com":
        if parsed.scheme != "https":
            raise WebSourceError(
                "insecure_source_url",
                "GitHub repositories must be imported using HTTPS.",
            )
        return await _import_github_repository(canonical, client)
    if (
        hostname == "youtube.com"
        or hostname.endswith(".youtube.com")
        or hostname == "youtu.be"
    ):
        if parsed.scheme != "https":
            raise WebSourceError(
                "insecure_source_url",
                "YouTube transcripts must be imported using HTTPS.",
            )
        return await _import_youtube_transcript(canonical, client)
    return None


async def _import_youtube_transcript(
    source_url: str,
    client: SafeWebClient,
) -> ImportedSource:
    parsed_url = urlsplit(source_url)
    video_id = _youtube_video_id(parsed_url)
    if video_id is None:
        raise WebSourceError(
            "invalid_youtube_url",
            "Provide a YouTube video URL with a valid video identifier.",
        )

    watch_url = f"https://www.youtube.com/watch?v={quote(video_id, safe='')}"
    page = await client.get(
        watch_url,
        allowed_content_types=frozenset({"text/html", "application/xhtml+xml"}),
    )
    player = _youtube_player_response(page.body.decode("utf-8", errors="replace"))
    if player is None:
        raise WebSourceError(
            "youtube_metadata_unavailable",
            "YouTube did not provide readable video metadata.",
        )

    captions = player.get("captions")
    renderer = (
        captions.get("playerCaptionsTracklistRenderer")
        if isinstance(captions, dict)
        else None
    )
    tracks = renderer.get("captionTracks") if isinstance(renderer, dict) else None
    if not isinstance(tracks, list) or not tracks:
        raise WebSourceError(
            "youtube_transcript_unavailable",
            "This YouTube video does not expose a transcript.",
        )
    track = _preferred_caption_track(tracks)
    base_url = track.get("baseUrl")
    language = track.get("languageCode")
    if not isinstance(base_url, str) or not isinstance(language, str):
        raise WebSourceError(
            "youtube_transcript_unavailable",
            "YouTube did not provide a usable transcript track.",
        )
    caption_url = canonical_public_url(base_url)
    caption_parts = urlsplit(caption_url)
    caption_host = (caption_parts.hostname or "").lower()
    if (
        caption_parts.scheme != "https"
        or (
            caption_host != "youtube.com"
            and not caption_host.endswith(".youtube.com")
        )
    ):
        raise WebSourceError(
            "invalid_youtube_transcript_url",
            "YouTube provided a transcript URL outside its trusted domain.",
        )
    parts = urlsplit(caption_url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "fmt"]
    query.append(("fmt", "json3"))
    caption_url = urlunsplit(parts._replace(query=urlencode(query)))
    transcript_response = await client.get(
        caption_url,
        allowed_content_types=frozenset(
            {
                "application/json",
                "text/plain",
                "text/xml",
                "application/xml",
                "text/html",
            }
        ),
    )
    transcript_host = (urlsplit(transcript_response.url).hostname or "").lower()
    if transcript_host != "youtube.com" and not transcript_host.endswith(
        ".youtube.com"
    ):
        raise WebSourceError(
            "invalid_youtube_transcript_redirect",
            "The YouTube transcript redirected outside its trusted domain.",
        )
    content_type = transcript_response.content_type.split(";", 1)[0].strip().lower()
    if content_type == "text/html":
        raise WebSourceError(
            "youtube_transcript_unavailable",
            "YouTube returned a web page instead of public caption data.",
        )
    if not transcript_response.body:
        raise WebSourceError(
            "youtube_transcript_empty",
            "YouTube returned an empty transcript.",
        )
    transcript, segment_count = _parse_transcript(transcript_response.body)
    if not transcript:
        raise WebSourceError(
            "youtube_transcript_empty",
            "The YouTube transcript did not contain readable text.",
        )
    if len(transcript) > MAX_YOUTUBE_TRANSCRIPT_CHARACTERS:
        raise WebSourceError(
            "youtube_transcript_too_large",
            "The YouTube transcript exceeds the safe import limit.",
        )

    video_details = player.get("videoDetails")
    video_details = video_details if isinstance(video_details, dict) else {}
    microformat = player.get("microformat")
    microformat = (
        microformat.get("playerMicroformatRenderer")
        if isinstance(microformat, dict)
        else None
    )
    microformat = microformat if isinstance(microformat, dict) else {}
    title = str(video_details.get("title") or f"YouTube video {video_id}")[:300]
    channel = str(video_details.get("author") or "YouTube")[:200]
    published_at = microformat.get("publishDate")
    content = f"# {title}\n\n{transcript}"
    return ImportedSource(
        title=title,
        content=content,
        metadata={
            "source_type": "youtube_transcript",
            "url": source_url,
            "title": title,
            "publisher": channel,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "published_at": published_at if isinstance(published_at, str) else None,
            "video_id": video_id,
            "language": language,
            "transcript_kind": (
                "automatic" if track.get("kind") == "asr" else "provided"
            ),
            "transcript_segments": segment_count,
        },
    )


def _youtube_video_id(parsed_url) -> str | None:
    hostname = (parsed_url.hostname or "").lower()
    path_segments = [segment for segment in parsed_url.path.split("/") if segment]
    if hostname == "youtu.be":
        candidate = path_segments[0] if path_segments else ""
    elif path_segments and path_segments[0] == "watch":
        from urllib.parse import parse_qs

        candidate = parse_qs(parsed_url.query).get("v", [""])[0]
    elif len(path_segments) > 1 and path_segments[0] in {
        "embed",
        "live",
        "shorts",
    }:
        candidate = path_segments[1]
    else:
        candidate = ""
    return candidate if re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate) else None


def _youtube_player_response(html: str) -> dict[str, object] | None:
    decoder = json.JSONDecoder()
    for match in re.finditer(r"ytInitialPlayerResponse\s*=\s*", html):
        try:
            value, _ = decoder.raw_decode(html[match.end() :])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _preferred_caption_track(tracks: list[object]) -> dict[str, object]:
    candidates = [
        track
        for track in tracks
        if isinstance(track, dict)
        and isinstance(track.get("languageCode"), str)
        and isinstance(track.get("baseUrl"), str)
    ]
    for automatic in (False, True):
        matching_tracks = [
            track for track in candidates if (track.get("kind") == "asr") is automatic
        ]
        english_track = next(
            (
                track
                for track in matching_tracks
                if track["languageCode"].casefold().startswith("en")
            ),
            None,
        )
        if english_track is not None:
            return english_track
        if matching_tracks:
            return matching_tracks[0]
    return {}


def _parse_transcript(content: bytes) -> tuple[str, int]:
    try:
        payload = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise WebSourceError(
                "youtube_transcript_invalid",
                "YouTube returned an unreadable transcript.",
            ) from exc
        lines: list[str] = []
        for node in root.findall(".//text"):
            text = "".join(node.itertext()).strip()
            if not text:
                continue
            try:
                start = float(node.attrib.get("start", "0"))
            except ValueError:
                start = 0
            lines.append(f"[{_format_transcript_time(start)}] {text}")
        return "\n".join(lines), len(lines)

    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        raise WebSourceError(
            "youtube_transcript_invalid",
            "YouTube returned an unreadable transcript.",
        )
    lines = []
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get("segs"), list):
            continue
        text = "".join(
            segment.get("utf8", "")
            for segment in event["segs"]
            if isinstance(segment, dict) and isinstance(segment.get("utf8"), str)
        ).strip()
        if not text:
            continue
        start_ms = event.get("tStartMs", 0)
        start_seconds = start_ms / 1000 if isinstance(start_ms, int) else 0
        lines.append(f"[{_format_transcript_time(start_seconds)}] {text}")
    return "\n".join(lines), len(lines)


def _format_transcript_time(seconds: float) -> str:
    if not math.isfinite(seconds):
        seconds = 0
    whole_seconds = max(0, int(seconds))
    hours, remainder = divmod(whole_seconds, 3600)
    minutes, seconds_part = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds_part:02d}"
    return f"{minutes:02d}:{seconds_part:02d}"


async def _import_github_repository(
    source_url: str,
    client: SafeWebClient,
) -> ImportedSource:
    parsed_url = urlsplit(source_url)
    path_segments = [segment for segment in parsed_url.path.split("/") if segment]
    if len(path_segments) != 2:
        raise WebSourceError(
            "invalid_github_repository_url",
            "Provide a public GitHub repository URL in the form github.com/owner/repository.",
        )
    owner, repository = path_segments
    if repository.endswith(".git"):
        repository = repository[:-4]
    if not all(
        re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value)
        for value in (owner, repository)
    ):
        raise WebSourceError(
            "invalid_github_repository_url",
            "The GitHub repository URL contains an invalid owner or repository name.",
        )

    repository_api = (
        f"https://api.github.com/repos/{quote(owner, safe='')}/"
        f"{quote(repository, safe='')}"
    )
    repository_data = await _get_json(client, repository_api)
    default_branch = repository_data.get("default_branch")
    full_name = repository_data.get("full_name")
    if not isinstance(default_branch, str) or not isinstance(full_name, str):
        raise WebSourceError(
            "github_repository_unavailable",
            "GitHub did not provide repository metadata.",
        )
    commit_data = await _get_json(
        client,
        f"{repository_api}/commits/{quote(default_branch, safe='')}",
    )
    commit_sha = commit_data.get("sha")
    if not isinstance(commit_sha, str) or not re.fullmatch(
        r"[0-9a-fA-F]{40,64}", commit_sha
    ):
        raise WebSourceError(
            "github_repository_unavailable",
            "GitHub did not provide a valid commit identifier.",
        )
    commit_sha = commit_sha.lower()
    tree_url = (
        f"{repository_api}/git/trees/{quote(commit_sha, safe='')}?"
        "recursive=1"
    )
    tree_data = await _get_json(client, tree_url)
    if tree_data.get("truncated") is True:
        raise WebSourceError(
            "github_repository_too_large",
            "The repository tree is too large to import safely; use a smaller public repository.",
        )
    raw_tree = tree_data.get("tree")
    if not isinstance(raw_tree, list):
        raise WebSourceError(
            "github_repository_unavailable",
            "GitHub did not provide a readable repository tree.",
        )

    candidates = [
        item
        for item in raw_tree
        if isinstance(item, dict) and _is_importable_github_file(item)
    ]
    candidates.sort(key=_github_file_priority)
    selected = candidates[:MAX_GITHUB_FILES]
    imported_files: list[tuple[str, str]] = []
    omitted_files = max(0, len(candidates) - len(selected))
    total_characters = 0
    for item in selected:
        path = item.get("path")
        if not isinstance(path, str):
            omitted_files += 1
            continue
        file_url = (
            f"{repository_api}/contents/{quote(path, safe='/')}?"
            f"ref={quote(commit_sha, safe='')}"
        )
        try:
            file_data = await _get_json(client, file_url)
            encoded = file_data.get("content")
            if file_data.get("encoding") != "base64" or not isinstance(encoded, str):
                omitted_files += 1
                continue
            raw_content = base64.b64decode(
                "".join(encoded.split()),
                validate=True,
            )
            if len(raw_content) > MAX_GITHUB_FILE_BYTES:
                omitted_files += 1
                continue
            text = raw_content.decode("utf-8")
        except (
            UnicodeDecodeError,
            ValueError,
            WebSourceError,
        ):
            omitted_files += 1
            continue
        if "\x00" in text:
            omitted_files += 1
            continue
        if total_characters + len(text) > MAX_GITHUB_TOTAL_CHARACTERS:
            omitted_files += 1
            continue
        imported_files.append((path, text))
        total_characters += len(text)

    if not imported_files:
        raise WebSourceError(
            "github_repository_no_text",
            "No supported readable text files were found in this repository.",
        )

    segments: list[dict[str, object]] = []
    content = f"# {full_name}\n\n"
    content += (
        f"Selected text-file snapshot: {len(imported_files)} of "
        f"{len(candidates)} eligible text files.\n"
        "This is not a complete repository snapshot; binary, unsupported, and "
        "oversized files are not included.\n"
    )
    if omitted_files:
        content += (
            f"{omitted_files} eligible file(s) could not be included under "
            "the import limits or retrieval conditions.\n"
        )
    for path, text in imported_files:
        start = len(content)
        content += f"\n## {path}\n\n{text.rstrip()}\n"
        segments.append({"path": path, "start": start, "end": len(content)})

    metadata: dict[str, object] = {
        "source_type": "github_repository",
        "url": source_url,
        "title": full_name,
        "publisher": "GitHub",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "repository": full_name,
        "branch": default_branch,
        "commit_sha": commit_sha,
        "partial": True,
        "selected_file_count": len(imported_files),
        "candidate_file_count": len(candidates),
        "_file_sections": segments,
    }
    return ImportedSource(full_name, content, metadata)


def _is_importable_github_file(item: dict[str, object]) -> bool:
    path = item.get("path")
    size = item.get("size")
    if (
        item.get("type") != "blob"
        or not isinstance(path, str)
        or not isinstance(size, int)
        or size < 0
        or size > MAX_GITHUB_FILE_BYTES
    ):
        return False
    segments = path.split("/")
    if (
        path.startswith("/")
        or any(segment in {"", ".", ".."} for segment in segments)
        or any(segment.casefold() in _GITHUB_IGNORED_DIRECTORIES for segment in segments)
    ):
        return False
    basename = segments[-1].casefold()
    if basename in _GITHUB_SENSITIVE_NAMES or basename.endswith((".pem", ".key")):
        return False
    if basename.startswith(".env") or "secret" in basename or "credential" in basename:
        return False
    return any(basename.endswith(extension) for extension in _GITHUB_TEXT_EXTENSIONS)


def _github_file_priority(item: dict[str, object]) -> tuple[int, str]:
    path = str(item.get("path", "")).casefold()
    basename = path.rsplit("/", 1)[-1]
    if basename.startswith("readme."):
        rank = 0
    elif path.startswith("docs/") or "/docs/" in path:
        rank = 1
    else:
        rank = 2
    return rank, path


async def _get_json(client: SafeWebClient, url: str) -> dict[str, object]:
    response = await client.get(
        url,
        allowed_content_types=frozenset({"application/json"}),
        accept_header="application/vnd.github+json",
    )
    if (urlsplit(response.url).hostname or "").lower() != "api.github.com":
        raise WebSourceError(
            "invalid_source_redirect",
            "GitHub redirected a repository request outside its API domain.",
        )
    try:
        payload = json.loads(response.body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebSourceError(
            "invalid_source_response",
            "The public source returned invalid JSON.",
        ) from exc
    if not isinstance(payload, dict):
        raise WebSourceError(
            "invalid_source_response",
            "The public source returned an invalid response.",
        )
    return payload
