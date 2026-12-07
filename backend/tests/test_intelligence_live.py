import asyncio
import json

import pytest
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient

from app.core.config import Settings
from app.services.intelligence import InferenceService, OllamaProvider


pytestmark = pytest.mark.integration


class LiveStructuredOutput(BaseModel):
    status: str
    items: list[int] = Field(min_length=1)


def test_live_ollama_status_and_embedding() -> None:
    settings = Settings(
        _env_file=None,
        ollama_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b",
        ollama_embedding_model="bge-m3",
    )
    provider = OllamaProvider(settings)
    service = InferenceService(provider, settings)
    async def run() -> tuple[dict[str, object], list[float]]:
        status = await service.status()
        embedding = await service.embed("DecisionMind live evidence test")
        return status, embedding

    status, embedding = asyncio.run(run())
    if not status["available"]:
        pytest.fail("Ollama is unavailable")
    assert status["model_available"] is True
    assert status["embedding_model_available"] is True
    assert len(embedding) == 1024
    assert all(isinstance(value, float) for value in embedding)


def test_live_qwen_structured_generation() -> None:
    settings = Settings(
        _env_file=None,
        ollama_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b",
    )
    provider = OllamaProvider(settings)
    service = InferenceService(provider, settings)
    async def run_status() -> dict[str, object]:
        return await service.status()

    status = asyncio.run(run_status())
    if not status["model_available"]:
        pytest.fail("qwen3:4b is unavailable")
    schema = {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "items": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["status", "items"],
        "additionalProperties": False,
    }
    async def run_generation() -> str:
        return await provider.generate(
            "Return JSON with status='ok' and items=[1,2].",
            temperature=0.2,
            max_tokens=128,
            response_schema=schema,
        )

    text = asyncio.run(run_generation())
    payload = json.loads(text)
    assert payload["status"] == "ok"
    assert payload["items"] == [1, 2]


def test_live_qwen_pydantic_output_validation() -> None:
    settings = Settings(
        _env_file=None,
        ollama_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b",
        ollama_max_tokens=128,
    )
    provider = OllamaProvider(settings)
    service = InferenceService(provider, settings)

    async def run() -> LiveStructuredOutput:
        result = await service.generate_structured(
            "Return JSON with status='ok' and items=[1,2].",
            LiveStructuredOutput,
        )
        assert isinstance(result, LiveStructuredOutput)
        return result

    result = asyncio.run(run())
    assert result.status == "ok"
    assert result.items == [1, 2]


def test_live_reranker_benchmark_and_rerank() -> None:
    from app.services.reranking import LocalCrossEncoderReranker

    reranker = LocalCrossEncoderReranker(enabled=True)
    candidates = [
        {
            "chunk_id": "unrelated",
            "text": "The market revenue increased last quarter.",
            "score": 0.8,
        },
        {
            "chunk_id": "relevant",
            "text": "The north corridor has the lowest implementation risk.",
            "score": 0.5,
        },
    ]

    async def run():
        return await reranker.rerank(
            "Which corridor has the lowest implementation risk?",
            candidates,
            2,
        )

    ranked = asyncio.run(run())
    assert ranked
    assert ranked[0]["chunk_id"] == "relevant"
    assert "rerank_score" in ranked[0]


def test_live_bge_qdrant_index_retrieve_delete() -> None:
    from uuid import uuid4

    from app.services.rag import EvidenceRetrieval
    from app.services.reranking import LocalCrossEncoderReranker

    settings = Settings(
        _env_file=None,
        ollama_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b",
        ollama_embedding_model="bge-m3",
    )
    provider = OllamaProvider(settings)
    service = InferenceService(provider, settings)
    qdrant = QdrantClient(url="http://127.0.0.1:6333", timeout=10)
    collection = f"decisionmind_live_{uuid4().hex[:8]}"
    rag = EvidenceRetrieval(
        qdrant,
        service,
        collection=collection,
        reranker=LocalCrossEncoderReranker(enabled=False),
    )
    owner_id = uuid4()
    document_id = uuid4()

    async def run() -> list:
        count = await rag.index_document(
            owner_id,
            document_id,
            "corridor-evidence.txt",
            "live-test-sha256",
            [
                {
                    "index": 0,
                    "text": "The north corridor has the lowest implementation risk.",
                    "source": {"source": "txt", "page": None},
                }
            ],
        )
        assert count == 1
        evidence = await rag.retrieve(
            owner_id,
            uuid4(),
            [document_id],
            "Which corridor has the lowest implementation risk?",
            5,
        )
        assert evidence
        assert evidence[0].document_id == str(document_id)
        assert evidence[0].chunk_id
        await rag.delete_document(document_id)
        return evidence

    try:
        evidence = asyncio.run(run())
        assert evidence[0].source == {"source": "txt", "page": None}
    finally:
        if collection in {item.name for item in qdrant.get_collections().collections}:
            qdrant.delete_collection(collection)


def test_live_pdf_page_retrieval_and_vector_cleanup(tmp_path) -> None:
    import hashlib
    from uuid import uuid4

    import fitz

    from app.services.documents import process_document, read_processed_artifact
    from app.services.rag import EvidenceRetrieval
    from app.services.reranking import LocalCrossEncoderReranker
    from app.services.workflow_orchestration import _guard_research_answer
    from app.schemas.tasks import GeneralTaskAnswer
    from app.storage.local import LocalFileStorage

    settings = Settings(
        _env_file=None,
        ollama_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b",
        ollama_embedding_model="bge-m3",
    )
    provider = OllamaProvider(settings)
    service = InferenceService(provider, settings)
    qdrant = QdrantClient(url="http://127.0.0.1:6333", timeout=10)
    collection = f"decisionmind_pdf_live_{uuid4().hex[:8]}"
    owner_id = uuid4()
    document_id = uuid4()
    decision_id = uuid4()
    storage = LocalFileStorage(tmp_path / "pdf-rag-storage", 5_000_000)
    pdf = fitz.open()
    pdf.new_page().insert_text(
        (72, 72),
        "Field Survey Aster: At Juniper Ridge station, the team counted exactly "
        "17 amber signal flags. This is the only measurement recorded for Aster.",
    )
    pdf.new_page().insert_text(
        (72, 72),
        "Field Survey Borealis: At Juniper Ridge station, the team counted exactly "
        "83 cobalt glass markers. This is the only measurement recorded for Borealis.",
    )
    pdf_bytes = pdf.tobytes()
    pdf.close()
    filename = "two-page-evidence.pdf"
    storage.save(filename, pdf_bytes)
    processed = process_document(storage, filename, ".pdf", "DOCUMENT")
    chunks = read_processed_artifact(storage, processed.artifact_key)["chunks"]
    assert {chunk["source"]["page"] for chunk in chunks} == {1, 2}

    rag = EvidenceRetrieval(
        qdrant,
        service,
        collection=collection,
        reranker=LocalCrossEncoderReranker(enabled=True),
    )

    async def run():
        indexed_count = await rag.index_document(
            owner_id,
            document_id,
            filename,
            hashlib.sha256(pdf_bytes).hexdigest(),
            chunks,
        )
        assert indexed_count == 2
        page_one = await rag.retrieve(
            owner_id,
            decision_id,
            [document_id],
            "In Field Survey Aster at Juniper Ridge, how many amber signal flags were counted?",
            3,
        )
        page_two = await rag.retrieve(
            owner_id,
            decision_id,
            [document_id],
            "In Field Survey Borealis at Juniper Ridge, how many cobalt glass markers were counted?",
            3,
        )
        unsupported_query = (
            "According to the uploaded PDF, what safety precautions are required "
            "when mixing household chemicals?"
        )
        unsupported = await rag.retrieve(
            owner_id,
            decision_id,
            [document_id],
            unsupported_query,
            3,
        )
        other_owner = await rag.retrieve(
            uuid4(),
            decision_id,
            [document_id],
            "In Field Survey Aster at Juniper Ridge, how many amber signal flags were counted?",
            3,
        )
        assert page_one and page_one[0].source["page"] == 1
        assert page_two and page_two[0].source["page"] == 2
        assert page_one[0].document_name == filename
        assert page_two[0].document_id == str(document_id)
        assert not other_owner
        guarded = _guard_research_answer(
            GeneralTaskAnswer(
                answer="The PDF requires gloves and goggles when mixing household chemicals."
            ),
            unsupported_query,
            [
                {
                    "reference": f"document:{item.document_id}",
                    "title": item.document_name,
                    "source_type": "document",
                    "excerpt": item.text,
                    "location": item.source,
                }
                for item in unsupported
            ],
        )
        assert "do not substantiate all factual claims" in guarded.answer
        assert not guarded.citations
        await rag.delete_document(document_id)
        assert not await rag.retrieve(
            owner_id,
            decision_id,
            [document_id],
            "In Field Survey Aster at Juniper Ridge, how many amber signal flags were counted?",
            3,
        )

    try:
        asyncio.run(run())
    finally:
        if collection in {item.name for item in qdrant.get_collections().collections}:
            qdrant.delete_collection(collection)
