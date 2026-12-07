from __future__ import annotations

import asyncio
import http.client
import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit


MAX_WEB_RESPONSE_BYTES = 1_000_000
MAX_WEB_TEXT_CHARACTERS = 100_000
MAX_WEB_REDIRECTS = 4
WEB_FETCH_TIMEOUT_SECONDS = 10
DEFAULT_ACCEPT_HEADER = "text/html, application/xhtml+xml, text/plain;q=0.9"


class WebSourceError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class WebResponse:
    url: str
    content_type: str
    body: bytes


@dataclass(frozen=True)
class WebPage:
    url: str
    title: str
    publisher: str
    retrieved_at: str
    content: str
    published_at: str | None = None

    def model_payload(self) -> dict[str, str | None]:
        return {
            "url": self.url,
            "title": self.title,
            "publisher": self.publisher,
            "retrieved_at": self.retrieved_at,
            "published_at": self.published_at,
        }


class SafeWebClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = WEB_FETCH_TIMEOUT_SECONDS,
        max_response_bytes: int = MAX_WEB_RESPONSE_BYTES,
        max_redirects: int = MAX_WEB_REDIRECTS,
    ) -> None:
        if timeout_seconds <= 0 or max_response_bytes <= 0 or max_redirects < 0:
            raise ValueError("Web client limits must be positive")
        self.timeout_seconds = timeout_seconds
        self.max_response_bytes = max_response_bytes
        self.max_redirects = max_redirects

    async def get(
        self,
        url: str,
        *,
        allowed_content_types: frozenset[str] | None = None,
        accept_header: str | None = None,
    ) -> WebResponse:
        if accept_header is not None and (
            not accept_header.strip() or "\r" in accept_header or "\n" in accept_header
        ):
            raise ValueError("The Accept header must be a non-empty single line")
        permitted = allowed_content_types or frozenset(
            {"text/html", "application/xhtml+xml", "text/plain"}
        )
        return await asyncio.to_thread(
            self._get_sync,
            url,
            permitted,
            accept_header,
        )

    def _get_sync(
        self,
        url: str,
        allowed_content_types: frozenset[str],
        accept_header: str | None = None,
    ) -> WebResponse:
        current_url = url
        for redirect_count in range(self.max_redirects + 1):
            parsed = _validate_public_url(current_url)
            addresses = _resolve_public_addresses(parsed.hostname or "", parsed.port)
            if accept_header is None:
                response = self._request_once(parsed, addresses[0])
            else:
                response = self._request_once(
                    parsed,
                    addresses[0],
                    accept_header,
                )
            if response.status in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location:
                    raise WebSourceError("invalid_redirect", "The page returned an invalid redirect.")
                if redirect_count >= self.max_redirects:
                    raise WebSourceError("redirect_limit", "The page redirected too many times.")
                current_url = urljoin(current_url, location)
                continue
            if response.status < 200 or response.status >= 300:
                raise WebSourceError(
                    "unavailable",
                    f"The page returned HTTP {response.status}.",
                )
            content_type = response.headers.get("content-type", "").strip()
            mime_type = content_type.split(";", 1)[0].strip().lower()
            if mime_type not in allowed_content_types:
                raise WebSourceError(
                    "unsupported_content_type",
                    "The response content type is not supported.",
                )
            content_length = response.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > self.max_response_bytes:
                        raise WebSourceError(
                            "response_too_large",
                            "The page exceeds the configured response-size limit.",
                        )
                except ValueError:
                    pass
            if len(response.body) > self.max_response_bytes:
                raise WebSourceError(
                    "response_too_large",
                    "The page exceeds the configured response-size limit.",
                )
            return WebResponse(
                url=_canonical_url(current_url),
                content_type=content_type,
                body=response.body,
            )
        raise WebSourceError("redirect_limit", "The page redirected too many times.")

    def _request_once(
        self,
        parsed: SplitResult,
        address: str,
        accept_header: str | None = None,
    ) -> _RawResponse:
        hostname = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        connection_type = (
            _PinnedHTTPSConnection
            if parsed.scheme == "https"
            else _PinnedHTTPConnection
        )
        connection = connection_type(
            hostname,
            address,
            port,
            timeout=self.timeout_seconds,
        )
        try:
            connection.request(
                "GET",
                path,
                headers={
                    "Accept": accept_header or DEFAULT_ACCEPT_HEADER,
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                    "User-Agent": "DecisionMindAI/1.0 (public source retrieval)",
                },
            )
            response = connection.getresponse()
            headers = {key.lower(): value for key, value in response.getheaders()}
            body = response.read(self.max_response_bytes + 1)
            return _RawResponse(response.status, headers, body)
        except (OSError, http.client.HTTPException, ssl.SSLError, TimeoutError) as exc:
            raise WebSourceError(
                "unavailable",
                "The public page could not be retrieved.",
            ) from exc
        finally:
            connection.close()


@dataclass(frozen=True)
class _RawResponse:
    status: int
    headers: dict[str, str]
    body: bytes


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, address: str, port: int, *, timeout: float) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self._resolved_address = address

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._resolved_address, self.port),
            self.timeout,
            self.source_address,
        )


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, address: str, port: int, *, timeout: float) -> None:
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())
        self._resolved_address = address

    def connect(self) -> None:
        raw_socket = socket.create_connection(
            (self._resolved_address, self.port),
            self.timeout,
            self.source_address,
        )
        try:
            self.sock = self._context.wrap_socket(
                raw_socket,
                server_hostname=self.host.encode("idna").decode("ascii"),
            )
        except Exception:
            raw_socket.close()
            raise


class _PageTextParser(HTMLParser):
    _IGNORED_TAGS = {"script", "style", "noscript", "svg", "form"}
    _BLOCK_TAGS = {
        "article",
        "br",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "li",
        "p",
        "section",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.metadata: dict[str, str] = {}
        self._ignored_depth = 0
        self._title_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value or "" for key, value in attrs}
        if tag in self._IGNORED_TAGS:
            self._ignored_depth += 1
        if tag == "title":
            self._title_depth += 1
        if tag == "meta":
            key = (
                attributes.get("property")
                or attributes.get("name")
                or attributes.get("itemprop")
                or ""
            ).lower()
            if key and attributes.get("content"):
                self.metadata[key] = attributes["content"].strip()
        if self._ignored_depth == 0 and tag in self._BLOCK_TAGS:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        if tag in self._IGNORED_TAGS and self._ignored_depth:
            self._ignored_depth -= 1
        if self._ignored_depth == 0 and tag in self._BLOCK_TAGS:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._title_depth:
            self.title_parts.append(data)
        if self._ignored_depth == 0:
            self.text_parts.append(data)


def parse_public_page(response: WebResponse) -> WebPage:
    mime_type = response.content_type.split(";", 1)[0].strip().lower()
    charset_match = re.search(
        r"charset=([A-Za-z0-9._-]+)",
        response.content_type,
        flags=re.IGNORECASE,
    )
    charset = charset_match.group(1) if charset_match else "utf-8"
    try:
        body = response.body.decode(charset, errors="replace")
    except LookupError:
        body = response.body.decode("utf-8", errors="replace")

    parsed_url = urlsplit(response.url)
    if mime_type == "text/plain":
        title = parsed_url.path.rsplit("/", 1)[-1] or parsed_url.hostname or "Web page"
        content = body
        metadata: dict[str, str] = {}
    else:
        parser = _PageTextParser()
        parser.feed(body)
        parser.close()
        title = " ".join(" ".join(parser.title_parts).split())[:300]
        content = "\n".join(
            line.strip()
            for line in "".join(parser.text_parts).splitlines()
            if line.strip()
        )
        metadata = parser.metadata
    content = content[:MAX_WEB_TEXT_CHARACTERS]
    if len(content.strip()) < 50:
        raise WebSourceError("empty_content", "The page did not contain enough readable text.")

    publisher = (
        metadata.get("og:site_name")
        or metadata.get("publisher")
        or (parsed_url.hostname or "Unknown publisher").removeprefix("www.")
    )
    published_at = next(
        (
            metadata[key]
            for key in (
                "article:published_time",
                "datepublished",
                "date",
                "pubdate",
            )
            if metadata.get(key)
        ),
        None,
    )
    return WebPage(
        url=response.url,
        title=title or publisher,
        publisher=publisher[:200],
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        published_at=published_at[:100] if published_at else None,
        content=content,
    )


def relevant_passages(
    content: str,
    query: str,
    *,
    limit: int = 3,
    max_characters: int = 900,
    minimum_overlap: int = 1,
) -> list[str]:
    query_terms = {
        term
        for term in re.findall(r"[a-z0-9]{3,}", query.casefold())
        if term not in {"the", "and", "for", "with", "from", "that", "this"}
    }
    if not query_terms:
        return []
    required_overlap = min(max(1, minimum_overlap), len(query_terms))
    candidates = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", content)
        if sentence.strip()
    ]
    scored: list[tuple[int, int, str]] = []
    for index, sentence in enumerate(candidates):
        words = set(re.findall(r"[a-z0-9]{3,}", sentence.casefold()))
        overlap = len(query_terms.intersection(words))
        if overlap >= required_overlap:
            scored.append((overlap, -index, sentence))
    scored.sort(reverse=True)
    selected: list[str] = []
    for _, _, sentence in scored:
        clipped = sentence[:max_characters]
        if clipped not in selected:
            selected.append(clipped)
        if len(selected) >= limit:
            break
    return selected


def canonical_public_url(url: str) -> str:
    parsed = _validate_public_url(url)
    return _canonical_url(urlunsplit(parsed))


def _validate_public_url(url: str) -> SplitResult:
    if "\\" in url or any(ord(character) < 32 for character in url):
        raise WebSourceError("invalid_url", "The URL contains invalid characters.")
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise WebSourceError("invalid_url", "The URL is invalid.") from exc
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise WebSourceError(
            "invalid_url",
            "Only public HTTP and HTTPS URLs without credentials are supported.",
        )
    expected_port = 443 if parsed.scheme.lower() == "https" else 80
    if port not in {None, expected_port}:
        raise WebSourceError("invalid_port", "Only standard public web ports are supported.")
    normalized_host = hostname.lower()
    if ":" in normalized_host:
        normalized_host = f"[{normalized_host}]"
    return parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=normalized_host,
        fragment="",
    )


def _resolve_public_addresses(hostname: str, port: int | None) -> list[str]:
    try:
        literal = ipaddress.ip_address(hostname)
        addresses = [literal]
    except ValueError:
        try:
            resolved = socket.getaddrinfo(
                hostname.encode("idna").decode("ascii"),
                port,
                type=socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise WebSourceError("dns_failure", "The public domain could not be resolved.") from exc
        addresses = []
        for item in resolved:
            try:
                address = ipaddress.ip_address(item[4][0])
            except ValueError:
                continue
            if address not in addresses:
                addresses.append(address)
    if not addresses:
        raise WebSourceError("dns_failure", "The public domain did not resolve to an address.")
    if any(not address.is_global for address in addresses):
        raise WebSourceError(
            "blocked_address",
            "The URL resolves to a private, reserved, or internal network address.",
        )
    return [str(address) for address in addresses]


def _canonical_url(url: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path or "/",
            parsed.query,
            "",
        )
    )
