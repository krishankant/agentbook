"""Embeddings: turn text into vectors, so texts with similar meaning are close together.

HashEmbedder is the "fake model" of embeddings: deterministic, offline, instant,
and only as smart as shared words. FastEmbedder runs a real embedding model
(bge-small, 384 dimensions) on the CPU, inside this process.
"""

from __future__ import annotations

import hashlib
from typing import Protocol

import numpy as np

from kestrel.knowledge.keyword import tokenize
from kestrel.models.base import ModelUnavailable


class Embedder(Protocol):
    name: str
    dims: int

    def embed(self, texts: list[str]) -> np.ndarray: ...   # passages: one unit-length row per text

    def embed_query(self, text: str) -> np.ndarray: ...    # a search query: one unit-length vector


def _normalise(rows: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    return np.divide(rows, norms, out=np.zeros_like(rows), where=norms > 0)


class HashEmbedder:
    """Each word adds +1 or -1 to one of `dims` slots chosen by a hash of the word."""

    def __init__(self, dims: int = 256) -> None:
        self.dims = dims
        self.name = f"hash-{dims}"

    def embed(self, texts: list[str]) -> np.ndarray:
        rows = np.zeros((len(texts), self.dims), dtype=np.float32)
        for i, text in enumerate(texts):
            for word in tokenize(text):
                h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big")
                rows[i, h % self.dims] += 1.0 if (h >> 32) & 1 else -1.0
        return _normalise(rows)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class FastEmbedder:
    """A real embedding model run locally with fastembed (ONNX). Downloads it once, then works offline."""

    def __init__(self, model: str = "BAAI/bge-small-en-v1.5") -> None:
        self.model_name = model
        self.name = f"fastembed:{model}"
        self.dims = 384
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from fastembed import TextEmbedding
                self._model = TextEmbedding(self.model_name)
            except Exception as exc:  # no package, no network for the first download, bad cache...
                raise ModelUnavailable(
                    f"Cannot load embedding model {self.model_name} ({type(exc).__name__}). The first run "
                    "downloads it; check your connection, or set KESTREL_EMBEDDER=hash to work offline."
                ) from exc
        return self._model

    def embed(self, texts: list[str]) -> np.ndarray:
        rows = np.array(list(self._load().passage_embed(texts)), dtype=np.float32)
        return _normalise(rows)

    def embed_query(self, text: str) -> np.ndarray:
        # fastembed's query mode applies a model's query prefix where its makers require one;
        # for bge-small-en-v1.5 it adds none (chapter 9 measures adding bge's suggested instruction).
        row = np.array(list(self._load().query_embed([text])), dtype=np.float32)
        return _normalise(row)[0]
