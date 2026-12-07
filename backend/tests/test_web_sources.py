from __future__ import annotations

import asyncio

import pytest

from app.services.web_sources import (
    SafeWebClient,
    WebSourceError,
    WebResponse,
    _RawResponse,
    parse_public_page,
    relevant_passages,
)


class FakeSafeWebClient(SafeWebClient):
    def __init__(self, responses: list[_RawResponse]) -> None:
        super().__init__()
        self.responses = responses
        self.requested_hosts: list[str] = []
        self.requested_accept_headers: list[str | None] = []

    def _request_once(
        self,
        parsed,
        address: str,
        accept_header: str | None = None,
    ) -> _RawResponse:
        self.requested_hosts.append(parsed.hostname or "")
        self.requested_accept_headers.append(accept_header)
        return self.responses.pop(0)


def _resolve_to_public_ip(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.web_sources.socket.getaddrinfo",
        lambda host, port, type: [
            (2, 1, 6, "", ("93.184.216.34", port or 443))
        ],
    )


def test_safe_web_client_extracts_public_page_metadata(monkeypatch) -> None:
    _resolve_to_public_ip(monkeypatch)
    client = FakeSafeWebClient(
        [
            _RawResponse(
                200,
                {"content-type": "text/html; charset=utf-8"},
                (
                    b"<html><head><title>Research report</title>"
                    b'<meta property="og:site_name" content="Example Publisher">'
                    b'<meta property="article:published_time" content="2026-01-02">'
                    b"</head><body><script>ignore this</script>"
                    b"<article><p>Multi-agent systems improve decision quality.</p>"
                    b"<p>Human oversight remains important.</p></article></body></html>"
                ),
            )
        ]
    )
    response = asyncio.run(client.get("https://example.org/report"))
    page = parse_public_page(response)

    assert response.url == "https://example.org/report"
    assert page.title == "Research report"
    assert page.publisher == "Example Publisher"
    assert page.published_at == "2026-01-02"
    assert "ignore this" not in page.content
    assert relevant_passages(page.content, "multi-agent systems decision quality")


def test_safe_web_client_allows_explicit_accept_header(monkeypatch) -> None:
    _resolve_to_public_ip(monkeypatch)
    client = FakeSafeWebClient(
        [_RawResponse(200, {"content-type": "application/json"}, b"{}")]
    )

    asyncio.run(
        client.get(
            "https://api.github.com/repos/example/project",
            allowed_content_types=frozenset({"application/json"}),
            accept_header="application/vnd.github+json",
        )
    )

    assert client.requested_accept_headers == ["application/vnd.github+json"]


def test_safe_web_client_rejects_multiline_accept_header() -> None:
    with pytest.raises(ValueError, match="single line"):
        asyncio.run(
            FakeSafeWebClient([]).get(
                "https://api.github.com/repos/example/project",
                accept_header="application/json\r\nX-Injected: true",
            )
        )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/private",
        "http://localhost/private",
        "http://example.org:8080/private",
        "http://user:password@example.org/private",
    ],
)
def test_safe_web_client_blocks_unsafe_urls_before_request(url: str) -> None:
    client = FakeSafeWebClient([])
    with pytest.raises(WebSourceError):
        asyncio.run(client.get(url))
    assert client.requested_hosts == []


def test_safe_web_client_blocks_private_dns_results(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.web_sources.socket.getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("10.0.0.12", 443))],
    )
    client = FakeSafeWebClient([])

    with pytest.raises(WebSourceError, match="private"):
        asyncio.run(client.get("https://internal.example.org/page"))
    assert client.requested_hosts == []


def test_safe_web_client_revalidates_redirect_targets(monkeypatch) -> None:
    _resolve_to_public_ip(monkeypatch)
    client = FakeSafeWebClient(
        [
            _RawResponse(
                302,
                {"location": "http://127.0.0.1/internal"},
                b"",
            )
        ]
    )

    with pytest.raises(WebSourceError, match="private"):
        asyncio.run(client.get("https://example.org/redirect"))
    assert client.requested_hosts == ["example.org"]


def test_safe_web_client_rejects_nontext_and_oversized_content(monkeypatch) -> None:
    _resolve_to_public_ip(monkeypatch)
    unsupported = FakeSafeWebClient(
        [_RawResponse(200, {"content-type": "application/pdf"}, b"%PDF-")]
    )
    with pytest.raises(WebSourceError, match="content type"):
        asyncio.run(unsupported.get("https://example.org/document"))

    oversized = FakeSafeWebClient(
        [_RawResponse(200, {"content-type": "text/plain"}, b"x" * 11)]
    )
    oversized.max_response_bytes = 10
    with pytest.raises(WebSourceError, match="size limit"):
        asyncio.run(oversized.get("https://example.org/large.txt"))


def test_plain_text_page_gets_title_and_domain() -> None:
    page = parse_public_page(
        WebResponse(
            url="https://example.org/reports/analysis.txt",
            content_type="text/plain",
            body=b"A useful public report with enough readable text to process. " * 2,
        )
    )
    assert page.title == "analysis.txt"
    assert page.publisher == "example.org"
