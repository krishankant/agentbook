"""Vector search: rank chunks by the cosine similarity of their embeddings to the query's."""

from __future__ import annotations

import numpy as np

from kestrel.knowledge.chunking import Chunk
from kestrel.knowledge.embed import Embedder
from kestrel.knowledge.keyword import Hit


class VectorRetriever:
    def __init__(self, chunks: list[Chunk], embedder: Embedder, vectors: np.ndarray | None = None) -> None:
        self.chunks = chunks
        self.embedder = embedder
        self.vectors = vectors if vectors is not None else embedder.embed([c.text for c in chunks])

    def search(self, query: str, k: int = 3) -> list[Hit]:
        q = self.embedder.embed_query(query)
        if not q.any():  # no words we can embed: nothing can be similar to it
            return []
        scores = self.vectors @ q  # rows and q are unit length, so the dot product is the cosine
        best = np.argsort(-scores, kind="stable")[:k]
        return [Hit(self.chunks[i].id, self.chunks[i].heading, self.chunks[i].text, float(scores[i])) for i in best]
