"""Hybrid search: run several retrievers and fuse their rankings with reciprocal rank fusion (RRF)."""

from __future__ import annotations

from kestrel.knowledge.keyword import Hit, Retriever


def rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Each list votes 1 / (k + rank) for each id it contains; ids are sorted by their total."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])  # stable: ties keep first-seen order


class HybridRetriever:
    def __init__(self, retrievers: list[Retriever], k_each: int = 10) -> None:
        self.retrievers = retrievers
        self.k_each = k_each  # how deep to look in each ranking before fusing

    def search(self, query: str, k: int = 3) -> list[Hit]:
        found: dict[str, Hit] = {}
        rankings = []
        for retriever in self.retrievers:
            hits = retriever.search(query, self.k_each)
            rankings.append([h.id for h in hits])
            for h in hits:
                found.setdefault(h.id, h)
        return [Hit(i, found[i].title, found[i].text, score) for i, score in rrf(rankings)[:k]]
