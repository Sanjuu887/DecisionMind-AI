from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from typing import Iterable
from uuid import UUID, NAMESPACE_URL, uuid5

from qdrant_client import QdrantClient
from qdrant_client.http import models

from app.services.intelligence import InferenceService
from app.services.reranking import Reranker

logger = logging.getLogger("decisionmind.rag")


@dataclass(frozen=True)
class EvidenceItem:
    document_id: str
    document_name: str
    chunk_id: str
    text: str
    source: dict[str, object]
    score: float
    origin: str = "direct_evidence"

    def model_payload(self) -> dict[str, object]:
        return {
            "document_id": self.document_id,
            "document_name": self.document_name,
            "chunk_id": self.chunk_id,
            "text": self.text,
            "source": self.source,
            "score": round(self.score, 6),
            "origin": self.origin,
        }


class EvidenceRetrieval:
    def __init__(
        self,
        qdrant: QdrantClient,
        inference: InferenceService,
        collection: str = "decisionmind_evidence",
        reranker: Reranker | None = None,
        reranker_top_k: int = 20,
        reranker_final_limit: int = 8,
    ) -> None:
        self.qdrant = qdrant
        self.inference = inference
        self.collection = collection
        self.reranker = reranker
        self.reranker_top_k = reranker_top_k
        self.reranker_final_limit = reranker_final_limit
        self.limitations: list[str] = []

    async def ensure_collection(self, vector_size: int) -> None:
        names = {
            item.name for item in self.qdrant.get_collections().collections
        }
        if self.collection not in names:
            self.qdrant.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )

    async def index_document(
        self,
        owner_id: UUID,
        document_id: UUID,
        document_name: str,
        document_sha256: str,
        chunks: Iterable[dict[str, object]],
    ) -> int:
        points: list[models.PointStruct] = []
        vector_size: int | None = None
        for chunk in chunks:
            text = chunk.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            index = int(chunk.get("index", 0))
            source = chunk.get("source")
            if not isinstance(source, dict):
                source = {}
            chunk_id = str(
                uuid5(
                    NAMESPACE_URL,
                    f"{document_sha256}:{index}:{text}",
                )
            )
            vector = await self.inference.embed(text[:4000])
            vector_size = len(vector)
            points.append(
                models.PointStruct(
                    id=chunk_id,
                    vector=vector,
                    payload={
                        "owner_id": str(owner_id),
                        "document_id": str(document_id),
                        "document_name": document_name,
                        "document_sha256": document_sha256,
                        "chunk_id": chunk_id,
                        "chunk_index": index,
                        "text": text,
                        "source": source,
                        "kind": "document",
                    },
                )
            )
        if not points:
            return 0
        if vector_size is None:
            return 0
        await self.ensure_collection(vector_size)
        self.qdrant.upsert(
            collection_name=self.collection,
            points=points,
            wait=True,
        )
        return len(points)

    async def delete_document(self, document_id: UUID) -> None:
        if self.collection not in {
            item.name for item in self.qdrant.get_collections().collections
        }:
            return
        self.qdrant.delete(
            collection_name=self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=str(document_id)),
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def retrieve(
        self,
        owner_id: UUID,
        decision_id: UUID | None,
        attached_document_ids: Iterable[UUID],
        query: str,
        limit: int = 8,
    ) -> list[EvidenceItem]:
        self.limitations = []
        if not query.strip():
            return []
        if self.collection not in {
            item.name for item in self.qdrant.get_collections().collections
        }:
            return []
        attached = [str(document_id) for document_id in attached_document_ids]
        if not attached:
            return []
        vector = await self.inference.embed(query)
        response = self.qdrant.query_points(
            collection_name=self.collection,
            query=vector,
            limit=max(limit * 3, limit),
            with_payload=True,
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="owner_id",
                        match=models.MatchValue(value=str(owner_id)),
                    ),
                    models.FieldCondition(
                        key="document_id",
                        match=models.MatchAny(any=attached),
                    ),
                ]
            ),
        )
        evidence: list[EvidenceItem] = []
        for point in response.points:
            payload = point.payload or {}
            text = payload.get("text")
            if not isinstance(text, str):
                continue
            score = float(point.score or 0)
            if score < 0.25:
                continue
            source = payload.get("source")
            evidence.append(
                EvidenceItem(
                    document_id=str(payload.get("document_id", "")),
                    document_name=str(payload.get("document_name", "")),
                    chunk_id=str(payload.get("chunk_id", "")),
                    text=text,
                    source=source if isinstance(source, dict) else {},
                    score=score,
                )
            )
        evidence.sort(key=lambda item: item.score, reverse=True)
        evidence = evidence[: max(limit, self.reranker_top_k)]
        if self.reranker is None:
            return evidence[:limit]
        reranked = await self.reranker.rerank(
            query,
            [item.model_payload() for item in evidence],
            min(limit, self.reranker_final_limit),
        )
        degradation = getattr(self.reranker, "last_degradation_reason", None)
        if isinstance(degradation, str) and degradation:
            self.limitations.append(degradation)
        reranked_items: list[EvidenceItem] = []
        for item in reranked:
            reranked_items.append(
                EvidenceItem(
                    document_id=str(item.get("document_id", "")),
                    document_name=str(item.get("document_name", "")),
                    chunk_id=str(item.get("chunk_id", "")),
                    text=str(item.get("text", "")),
                    source=item.get("source")
                    if isinstance(item.get("source"), dict)
                    else {},
                    score=float(item.get("rerank_score", item.get("score", 0))),
                )
            )
        return reranked_items
