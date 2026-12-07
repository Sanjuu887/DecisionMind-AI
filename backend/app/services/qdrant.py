from functools import lru_cache

import httpx
from pydantic import ValidationError
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from app.core.config import Settings, get_settings


class QdrantError(RuntimeError):
    pass


class QdrantConfigurationError(QdrantError):
    pass


class QdrantUnavailableError(QdrantError):
    pass


def create_qdrant_client(settings: Settings | None = None) -> QdrantClient:
    try:
        active_settings = settings or get_settings()
        return QdrantClient(
            url=active_settings.qdrant_connection_url,
            timeout=active_settings.qdrant_timeout_seconds,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        raise QdrantConfigurationError("Qdrant connection configuration is invalid") from exc


@lru_cache(maxsize=1)
def get_qdrant_client() -> QdrantClient:
    return create_qdrant_client()


def check_qdrant_connection(client: QdrantClient | None = None) -> None:
    qdrant = client if client is not None else get_qdrant_client()
    try:
        qdrant.get_collections()
    except (ResponseHandlingException, UnexpectedResponse, httpx.HTTPError) as exc:
        raise QdrantUnavailableError("Qdrant is unavailable") from exc


def close_qdrant_client() -> None:
    if get_qdrant_client.cache_info().currsize:
        get_qdrant_client().close()
    get_qdrant_client.cache_clear()
