"""Reranking: a slower, more careful model re-scores the best few candidates from a fast search."""

from __future__ import annotations

from typing import Protocol

from kestrel.knowledge.keyword import Hit, Retriever
from kestrel.models.base import ModelUnavailable


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    """A cross-encoder reads the query and a passage together and scores how well the passage answers it."""

    def __init__(self, model: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        self.model_name = model
        self._model = None

    def score(self, query: str, texts: list[str]) -> list[float]:
        if self._model is None:
            try:
                from fastembed.rerank.cross_encoder import TextCrossEncoder
                self._model = TextCrossEncoder(self.model_name)
            except Exception as exc:
                raise ModelUnavailable(
                    f"Cannot load reranking model {self.model_name} ({type(exc).__name__}). The first run "
                    "downloads it; check your connection, or set KESTREL_RETRIEVER=hybrid to search without it."
                ) from exc
        return [float(s) for s in self._model.rerank(query, texts)]


class RerankRetriever:
    def __init__(self, base: Retriever, reranker: Reranker, candidates: int = 10) -> None:
        self.base = base
        self.reranker = reranker
        self.candidates = candidates  # how many of the base search's results to re-score

    def search(self, query: str, k: int = 3) -> list[Hit]:
        hits = self.base.search(query, self.candidates)
        if not hits:
            return []
        scores = self.reranker.score(query, [h.text for h in hits])
        ranked = sorted(zip(scores, range(len(hits))), key=lambda si: (-si[0], si[1]))
        return [Hit(hits[i].id, hits[i].title, hits[i].text, s) for s, i in ranked[:k]]
