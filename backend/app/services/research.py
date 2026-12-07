from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Protocol
from urllib.parse import urlencode, urlparse, urlsplit

import httpx

from app.services.web_sources import (
    SafeWebClient,
    WebSourceError,
    canonical_public_url,
    parse_public_page,
    relevant_passages,
)


class SearchProviderError(RuntimeError):
    pass


def official_research_domains(query: str) -> tuple[str, ...]:
    normalized = query.casefold()
    if "portland" in normalized and (
        "oregon" in normalized
        or re.search(r"\bportland\s*,?\s*or\b", normalized)
    ):
        return ("portland.gov", "multco.us", "oregon.gov")
    return ()


def is_official_research_url(url: str) -> bool:
    try:
        normalized_url = canonical_public_url(url)
    except WebSourceError:
        return False
    parsed_url = urlsplit(normalized_url)
    if parsed_url.scheme != "https":
        return False
    hostname = parsed_url.hostname or ""
    return (
        hostname == "multco.us"
        or hostname.endswith(".multco.us")
        or hostname == "gov"
        or hostname.endswith(".gov")
    )


def _matches_research_domains(url: str, domains: tuple[str, ...]) -> bool:
    hostname = urlsplit(url).hostname or ""
    return any(
        hostname == domain or hostname.endswith(f".{domain}")
        for domain in domains
    )


@dataclass(frozen=True)
class ResearchSource:
    title: str
    url: str
    snippet: str
    source_type: str = "web"
    publication_date: str | None = None
    quality_indicator: str = "unverified"
    publisher: str | None = None
    content: str | None = None
    retrieved_at: str | None = None
    publication_type: str | None = None
    publication_source_type: str | None = None
    peer_review_status: str | None = None
    full_text_reviewed: bool | None = None

    def model_payload(self) -> dict[str, object]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "source_type": self.source_type,
            "publication_date": self.publication_date,
            "quality_indicator": self.quality_indicator,
            "publisher": self.publisher,
            "content": self.content,
            "retrieved_at": self.retrieved_at,
            "publication_type": self.publication_type,
            "publication_source_type": self.publication_source_type,
            "peer_review_status": self.peer_review_status,
            "full_text_reviewed": self.full_text_reviewed,
        }


class ResearchProvider(Protocol):
    async def search(self, query: str, limit: int = 5) -> list[ResearchSource]: ...


class UnavailableResearchProvider:
    async def search(self, query: str, limit: int = 5) -> list[ResearchSource]:
        return []


_OPENALEX_QUERY_STOPWORDS = frozenset(
    {
        "academic",
        "and",
        "article",
        "articles",
        "based",
        "conclusion",
        "conclusions",
        "eligible",
        "evidence",
        "find",
        "from",
        "if",
        "identify",
        "journal",
        "location",
        "only",
        "on",
        "onward",
        "peer",
        "present",
        "published",
        "research",
        "reviewed",
        "return",
        "since",
        "study",
        "studies",
        "title",
        "with",
        "about",
        "or",
        "the",
        "to",
        "year",
    }
)
_OPENALEX_GENERIC_TOPIC_TERMS = frozenset(
    {
        "academic",
        "article",
        "articles",
        "based",
        "customer",
        "customers",
        "evidence",
        "find",
        "from",
        "if",
        "identify",
        "journal",
        "loyalty",
        "only",
        "onward",
        "peer",
        "present",
        "published",
        "research",
        "reviewed",
        "satisfaction",
        "since",
        "study",
        "studies",
        "the",
        "with",
        "year",
    }
)


def _openalex_search_query(query: str) -> str:
    tokens = re.findall(r"[a-z]+", query.casefold())
    return " ".join(
        token
        for token in tokens
        if token not in _OPENALEX_QUERY_STOPWORDS
    )


def _minimum_publication_year(query: str) -> int | None:
    match = re.search(
        r"\b(?:since|from)\s+(20\d{2})\b|\b(20\d{2})\s*(?:\+|onward|onwards)\b",
        query,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    value = next(group for group in match.groups() if group is not None)
    return int(value)


def _has_specific_topic_match(title: str, abstract: str, query: str) -> bool:
    topic_terms = [
        token
        for token in re.findall(r"[a-z]+", query.casefold())
        if token not in _OPENALEX_GENERIC_TOPIC_TERMS
    ]
    if len(topic_terms) < 2:
        return True
    source_text = f"{title} {abstract}".casefold()
    return any(
        re.search(
            rf"\b{re.escape(first)}s?[\s-]+{re.escape(second)}s?\b",
            source_text,
        )
        is not None
        for first, second in zip(topic_terms, topic_terms[1:])
    )


class OpenAlexResearchProvider:
    def __init__(
        self,
        client: SafeWebClient | None = None,
        *,
        peer_reviewed_only: bool = False,
    ) -> None:
        self.client = client or SafeWebClient()
        self.peer_reviewed_only = peer_reviewed_only

    async def search(self, query: str, limit: int = 5) -> list[ResearchSource]:
        cleaned_query = query.strip()[:500]
        if not cleaned_query:
            return []
        minimum_year = _minimum_publication_year(cleaned_query)
        search_url = "https://api.openalex.org/works?" + urlencode(
            {
                "search": _openalex_search_query(cleaned_query) or cleaned_query,
                "per-page": (
                    max(1, min(limit * 5, 25))
                    if self.peer_reviewed_only
                    else max(1, min(limit, 8))
                ),
                "select": (
                    "id,display_name,publication_year,type,is_paratext,"
                    "primary_location,abstract_inverted_index"
                ),
            }
        )
        try:
            response = await self.client.get(
                search_url,
                allowed_content_types=frozenset({"application/json"}),
            )
        except WebSourceError as exc:
            raise SearchProviderError("The OpenAlex research provider is unavailable") from exc
        try:
            payload = httpx.Response(200, content=response.body).json()
        except ValueError as exc:
            raise SearchProviderError("The OpenAlex provider returned invalid results") from exc
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            raise SearchProviderError("The OpenAlex provider returned invalid results")

        sources: list[ResearchSource] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            work_url = item.get("id")
            title = item.get("display_name")
            if not isinstance(work_url, str) or not isinstance(title, str):
                continue
            year = item.get("publication_year")
            if minimum_year is not None and (
                not isinstance(year, int) or year < minimum_year
            ):
                continue
            if self.peer_reviewed_only:
                location = item.get("primary_location")
                publication = (
                    location.get("source")
                    if isinstance(location, dict)
                    else None
                )
                if (
                    item.get("type") != "article"
                    or item.get("is_paratext") is True
                    or not isinstance(publication, dict)
                    or publication.get("type") != "journal"
                    or re.search(
                        r"\b(full issue|table of contents|editorial board)\b",
                        title,
                        flags=re.IGNORECASE,
                    )
                ):
                    continue
            try:
                work_url = canonical_public_url(work_url)
            except WebSourceError:
                continue
            abstract = _openalex_abstract(item.get("abstract_inverted_index"))
            if not _has_specific_topic_match(title, abstract, cleaned_query):
                continue
            location = item.get("primary_location")
            publication = (
                location.get("source")
                if isinstance(location, dict)
                else None
            )
            publisher = (
                publication.get("display_name")
                if isinstance(publication, dict)
                else None
            )
            sources.append(
                ResearchSource(
                    title=title[:300],
                    url=work_url,
                    snippet=abstract[:1200],
                    source_type="scholarly",
                    publication_date=str(year) if isinstance(year, int) else None,
                    quality_indicator="openalex_abstract",
                    publisher=publisher if isinstance(publisher, str) else "OpenAlex",
                    content=abstract or None,
                    retrieved_at=datetime.now(timezone.utc).isoformat(),
                    publication_type=(
                        item.get("type") if isinstance(item.get("type"), str) else None
                    ),
                    publication_source_type=(
                        publication.get("type")
                        if isinstance(publication, dict)
                        and isinstance(publication.get("type"), str)
                        else None
                    ),
                    peer_review_status="NOT_INDEPENDENTLY_VERIFIED",
                    full_text_reviewed=False,
                )
            )
            if len(sources) >= max(1, min(limit, 8)):
                break
        return sources


class TavilyResearchProvider:
    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = 10,
    ) -> None:
        if not api_key.strip():
            raise ValueError("A Tavily API key is required.")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    async def search(
        self,
        query: str,
        limit: int = 5,
        *,
        include_domains: tuple[str, ...] = (),
    ) -> list[ResearchSource]:
        cleaned_query = query.strip()[:500]
        if not cleaned_query:
            return []
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                request_payload: dict[str, object] = {
                    "api_key": self.api_key,
                    "query": cleaned_query,
                    "search_depth": "basic",
                    "max_results": max(1, min(limit, 3)),
                    "include_answer": False,
                    "include_raw_content": False,
                }
                if include_domains:
                    request_payload["include_domains"] = list(include_domains)
                response = await client.post(
                    "https://api.tavily.com/search",
                    json=request_payload,
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SearchProviderError("The Tavily search provider is unavailable") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise SearchProviderError("The Tavily provider returned invalid results")
        sources: list[ResearchSource] = []
        seen_urls: set[str] = set()
        for item in payload["results"]:
            if not isinstance(item, dict):
                continue
            href = item.get("url")
            title = item.get("title")
            content = item.get("content")
            if not isinstance(href, str) or not isinstance(title, str):
                continue
            try:
                url = canonical_public_url(href)
            except WebSourceError:
                continue
            hostname = urlsplit(url).hostname or ""
            deduplication_key = _source_deduplication_key(url)
            if not hostname or deduplication_key in seen_urls:
                continue
            seen_urls.add(deduplication_key)
            published_date = item.get("published_date")
            sources.append(
                ResearchSource(
                    title=title[:300],
                    url=url,
                    snippet=content[:3000] if isinstance(content, str) else "",
                    source_type="web",
                    publication_date=(
                        published_date if isinstance(published_date, str) else None
                    ),
                    quality_indicator="tavily_search",
                    publisher=hostname.removeprefix("www."),
                    content=content[:12_000] if isinstance(content, str) else None,
                    retrieved_at=datetime.now(timezone.utc).isoformat(),
                )
            )
            if len(sources) >= max(1, min(limit, 3)):
                break
        return sources


async def retrieve_public_sources(
    provider: ResearchProvider,
    query: str,
    *,
    limit: int = 5,
    official_only: bool = False,
    allowed_domains: tuple[str, ...] = (),
) -> tuple[list[ResearchSource], list[str]]:
    try:
        if isinstance(provider, TavilyResearchProvider) and allowed_domains:
            search_results = await provider.search(
                query,
                limit,
                include_domains=allowed_domains,
            )
        else:
            search_results = await provider.search(query, limit)
    except SearchProviderError as exc:
        return [], [str(exc)]

    client = SafeWebClient()
    sources: list[ResearchSource] = []
    limitations: list[str] = []
    for candidate in search_results[:limit]:
        if (
            official_only
            and not is_official_research_url(candidate.url)
        ) or (
            allowed_domains
            and not _matches_research_domains(candidate.url, allowed_domains)
        ):
            continue
        if candidate.quality_indicator in {
            "openalex_abstract",
            "tavily_search",
        } and candidate.content:
            passages = relevant_passages(
                candidate.content,
                query,
                limit=2,
                max_characters=700,
                minimum_overlap=2,
            )
            if passages:
                sources.append(
                    ResearchSource(
                        title=candidate.title,
                        url=candidate.url,
                        snippet=candidate.snippet[:1200],
                        source_type=candidate.source_type,
                        publication_date=candidate.publication_date,
                        quality_indicator=candidate.quality_indicator,
                        publisher=candidate.publisher,
                        content="\n\n".join(passages),
                        retrieved_at=candidate.retrieved_at,
                        publication_type=candidate.publication_type,
                        publication_source_type=candidate.publication_source_type,
                        peer_review_status=candidate.peer_review_status,
                        full_text_reviewed=candidate.full_text_reviewed,
                    )
                )
                continue
            limitations.append(
                f"No relevant abstract passage was found for {candidate.title}; it was not cited."
            )
            continue
        try:
            response = await client.get(candidate.url)
            page = parse_public_page(response)
        except WebSourceError as exc:
            limitations.append(
                f"Could not retrieve a search result ({exc.code}): {str(exc)}"
            )
            continue
        passages = relevant_passages(
            page.content,
            query,
            limit=2,
            max_characters=700,
        )
        if not passages:
            limitations.append(
                f"No relevant passage was found on {page.publisher}; it was not cited."
            )
            continue
        sources.append(
            ResearchSource(
                title=page.title,
                url=page.url,
                snippet=candidate.snippet[:3000],
                source_type="web",
                publication_date=page.published_at,
                quality_indicator="retrieved_page",
                publisher=page.publisher,
                content="\n\n".join(passages),
                retrieved_at=page.retrieved_at,
            )
        )
    if not sources and not limitations:
        limitations.append(
            "No verified government-domain sources were found; official claims remain unverified."
            if official_only
            else "The search provider returned no public sources."
        )
    return sources, limitations


class JSONResearchProvider:
    def __init__(self, endpoint_url: str, timeout_seconds: float = 10) -> None:
        parsed = urlparse(endpoint_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise SearchProviderError("The research provider URL is invalid")
        self.endpoint_url = endpoint_url
        self.timeout_seconds = timeout_seconds

    async def search(self, query: str, limit: int = 5) -> list[ResearchSource]:
        if not query.strip():
            return []
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(
                    self.endpoint_url,
                    params={"q": query, "limit": max(1, min(limit, 10))},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SearchProviderError("The configured research provider failed") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise SearchProviderError("The research provider returned an invalid response")
        sources: list[ResearchSource] = []
        seen_urls: set[str] = set()
        for item in payload["results"]:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            title = item.get("title")
            snippet = item.get("snippet", "")
            if not isinstance(url, str) or not isinstance(title, str):
                continue
            try:
                canonical = canonical_public_url(url)
            except WebSourceError:
                continue
            deduplication_key = _source_deduplication_key(canonical)
            if deduplication_key in seen_urls:
                continue
            seen_urls.add(deduplication_key)
            sources.append(
                ResearchSource(
                    title=title[:300],
                    url=url,
                    snippet=snippet[:3000] if isinstance(snippet, str) else "",
                    source_type=item.get("source_type", "web")
                    if isinstance(item.get("source_type"), str)
                    else "web",
                    publication_date=item.get("publication_date")
                    if isinstance(item.get("publication_date"), str)
                    else None,
                    quality_indicator=item.get("quality_indicator", "unverified")
                    if isinstance(item.get("quality_indicator"), str)
                    else "unverified",
                    publisher=item.get("publisher")
                    if isinstance(item.get("publisher"), str)
                    else None,
                    content=item.get("content")
                    if isinstance(item.get("content"), str)
                    else None,
                    retrieved_at=item.get("retrieved_at")
                    if isinstance(item.get("retrieved_at"), str)
                    else None,
                )
            )
            if len(sources) >= limit:
                break
        return sources


def _source_deduplication_key(url: str) -> str:
    parsed = urlsplit(url)
    return parsed._replace(path=parsed.path.rstrip("/") or "/").geturl()


def _openalex_abstract(value: object) -> str:
    if not isinstance(value, dict):
        return ""
    words: list[tuple[int, str]] = []
    for token, positions in value.items():
        if not isinstance(token, str) or not isinstance(positions, list):
            continue
        words.extend(
            (position, token)
            for position in positions
            if isinstance(position, int) and position >= 0
        )
    words.sort(key=lambda item: item[0])
    return " ".join(token for _, token in words)[:12_000]


def configured_research_provider(
    *,
    enabled: bool,
    endpoint_url: str | None,
    tavily_api_key: str | None = None,
    scholarly: bool = False,
    peer_reviewed_only: bool = False,
    timeout_seconds: float = 10,
) -> ResearchProvider | None:
    if not enabled:
        return None
    if scholarly:
        return OpenAlexResearchProvider(
            peer_reviewed_only=peer_reviewed_only
        )
    if endpoint_url:
        return JSONResearchProvider(endpoint_url, timeout_seconds)
    if tavily_api_key:
        return TavilyResearchProvider(
            tavily_api_key,
            timeout_seconds=min(timeout_seconds, 10),
        )
    return OpenAlexResearchProvider()


