"""The vector index on disk: embeddings are computed once and reused until the documents change."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from kestrel.knowledge.chunking import Chunk
from kestrel.knowledge.embed import Embedder


def fingerprint(chunks: list[Chunk], embedder_name: str) -> str:
    """Changes whenever a chunk's id or text, or the embedding model, changes."""
    h = hashlib.sha256(embedder_name.encode())
    for c in chunks:
        h.update(f"\0{c.id}\0{c.text}".encode())
    return h.hexdigest()


def save_index(folder: str | Path, chunks: list[Chunk], vectors: np.ndarray, fp: str) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder / "vectors.npy", vectors)
    meta = {"fingerprint": fp, "chunks": [asdict(c) for c in chunks]}
    (folder / "chunks.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")


def load_index(folder: str | Path) -> tuple[list[Chunk], np.ndarray, str] | None:
    folder = Path(folder)
    if not (folder / "vectors.npy").exists() or not (folder / "chunks.json").exists():
        return None
    try:
        meta = json.loads((folder / "chunks.json").read_text(encoding="utf-8"))
        return [Chunk(**c) for c in meta["chunks"]], np.load(folder / "vectors.npy"), meta["fingerprint"]
    except (ValueError, KeyError, TypeError, OSError):  # unreadable (e.g. a save cut short): treat as missing
        return None


def load_or_build_index(folder: str | Path, chunks: list[Chunk], embedder: Embedder) -> tuple[np.ndarray, bool]:
    """The saved vectors if they match these chunks and this model; otherwise embed again and save.

    Returns (vectors, rebuilt).
    """
    fp = fingerprint(chunks, embedder.name)
    saved = load_index(folder)
    if saved is not None and saved[2] == fp:
        return saved[1], False
    vectors = embedder.embed([c.text for c in chunks])
    save_index(folder, chunks, vectors, fp)
    return vectors, True
