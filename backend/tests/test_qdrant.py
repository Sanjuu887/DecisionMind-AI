import os
from unittest.mock import Mock

import httpx
import pytest

from app.core.config import Settings
from app.services.qdrant import (
    QdrantUnavailableError,
    check_qdrant_connection,
    create_qdrant_client,
)


def test_client_uses_validated_configuration(monkeypatch) -> None:
    settings = Settings(_env_file=None, qdrant_url="http://127.0.0.1:6333")
    client = Mock()
    constructor = Mock(return_value=client)
    monkeypatch.setattr("app.services.qdrant.QdrantClient", constructor)

    assert create_qdrant_client(settings) is client
    constructor.assert_called_once_with(
        url="http://127.0.0.1:6333/",
        timeout=3.0,
    )


def test_qdrant_health_check_handles_unavailable_service() -> None:
    client = Mock()
    client.get_collections.side_effect = httpx.ConnectError("connection refused")

    with pytest.raises(QdrantUnavailableError, match="Qdrant is unavailable"):
        check_qdrant_connection(client)


@pytest.mark.integration
@pytest.mark.skipif(not os.getenv("TEST_QDRANT_URL"), reason="TEST_QDRANT_URL is not configured")
def test_qdrant_connection_integration() -> None:
    client = create_qdrant_client(
        Settings(_env_file=None, qdrant_url=os.environ["TEST_QDRANT_URL"])
    )
    try:
        check_qdrant_connection(client)
    finally:
        client.close()
