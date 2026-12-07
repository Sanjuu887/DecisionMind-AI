import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.rag import EvidenceRetrieval
from app.services.reranking import (
    LocalCrossEncoderReranker,
    RerankerUnavailableError,
)


class FakeInference:
    async def embed(self, text: str) -> list[float]:
        return [1.0, 0.0]


class FakeQdrant:
    def get_collections(self):
        return SimpleNamespace(
            collections=[SimpleNamespace(name="decisionmind_evidence")]
        )

    def query_points(self, **kwargs):
        return SimpleNamespace(
            points=[
                SimpleNamespace(
                    score=0.9,
                    payload={
                        "document_id": "document-1",
                        "document_name": "report.pdf",
                        "chunk_id": "chunk-1",
                        "text": "The original source supports this passage.",
                        "source": {"source": "pdf_page", "page": 2},
                    },
                )
            ]
        )


@pytest.mark.parametrize("unavailable", [False, True])
def test_rag_exposes_vector_order_fallback_when_reranking_is_degraded(
    monkeypatch: pytest.MonkeyPatch,
    unavailable: bool,
) -> None:
    reranker = LocalCrossEncoderReranker(enabled=unavailable)
    if unavailable:
        def fail_to_load():
            raise RerankerUnavailableError(
                "The configured local cross-encoder reranker is unavailable"
            )

        monkeypatch.setattr(reranker, "_load", fail_to_load)
    else:
        reranker.enabled = False

    rag = EvidenceRetrieval(
        FakeQdrant(),
        FakeInference(),
        reranker=reranker,
        reranker_final_limit=1,
    )
    evidence = asyncio.run(
        rag.retrieve(
            uuid4(),
            None,
            [uuid4()],
            "source evidence",
            limit=1,
        )
    )

    assert len(evidence) == 1
    assert evidence[0].source == {"source": "pdf_page", "page": 2}
    assert len(rag.limitations) == 1
    assert "vector-search order was retained" in rag.limitations[0]
