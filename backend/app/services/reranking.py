from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Protocol

logger = logging.getLogger("decisionmind.reranking")


class RerankerUnavailableError(RuntimeError):
    pass


class Reranker(Protocol):
    async def rerank(
        self,
        query: str,
        candidates: list[dict[str, object]],
        limit: int,
    ) -> list[dict[str, object]]: ...


class LocalCrossEncoderReranker:
    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        enabled: bool = True,
    ) -> None:
        self.model_name = model_name
        self.enabled = enabled
        self._model = None
        self._load_lock = threading.Lock()
        self.last_degradation_reason: str | None = None

    def _load(self):
        if not self.enabled:
            raise RerankerUnavailableError("Cross-encoder reranking is disabled")
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import CrossEncoder

                self._model = CrossEncoder(
                    self.model_name,
                    device="cpu",
                )
                return self._model
            except Exception as exc:
                raise RerankerUnavailableError(
                    "The configured local cross-encoder reranker is unavailable"
                ) from exc

    async def rerank(
        self,
        query: str,
        candidates: list[dict[str, object]],
        limit: int,
    ) -> list[dict[str, object]]:
        self.last_degradation_reason = None
        if not candidates:
            return []
        if not self.enabled:
            self.last_degradation_reason = (
                "Cross-encoder reranking is disabled; vector-search order was retained."
            )
            return candidates[:limit]
        try:
            model = await asyncio.to_thread(self._load)
            pairs = [
                [query, str(candidate.get("text", ""))]
                for candidate in candidates
            ]
            scores = await asyncio.to_thread(model.predict, pairs)
        except asyncio.CancelledError:
            raise
        except RerankerUnavailableError:
            self.last_degradation_reason = (
                "The configured cross-encoder is unavailable; vector-search order was retained."
            )
            return candidates[:limit]
        except Exception as exc:
            self.last_degradation_reason = (
                "Cross-encoder reranking failed; vector-search order was retained."
            )
            logger.warning(
                "Cross-encoder reranking failed; preserving vector order",
                extra={"reason": type(exc).__name__},
            )
            return candidates[:limit]
        ranked = list(candidates)
        for candidate, score in zip(ranked, scores):
            candidate = dict(candidate)
            candidate["rerank_score"] = float(score)
        ranked_with_scores = [
            dict(candidate, rerank_score=float(score))
            for candidate, score in zip(candidates, scores)
        ]
        ranked_with_scores.sort(
            key=lambda item: item["rerank_score"],
            reverse=True,
        )
        return ranked_with_scores[:limit]
