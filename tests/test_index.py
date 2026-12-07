import numpy as np

from kestrel.knowledge.chunking import Chunk
from kestrel.knowledge.embed import HashEmbedder
from kestrel.knowledge.index import fingerprint, load_index, load_or_build_index, save_index

CHUNKS = [Chunk("a#x", "a.md", "X", "A > X: tents and poles"), Chunk("a#y", "a.md", "Y", "A > Y: stoves")]


def test_index_roundtrip(tmp_path):
    vectors = HashEmbedder().embed([c.text for c in CHUNKS])
    save_index(tmp_path, CHUNKS, vectors, "fp1")
    chunks, loaded, fp = load_index(tmp_path)
    assert chunks == CHUNKS and np.allclose(loaded, vectors) and fp == "fp1"


def test_missing_index_loads_as_none(tmp_path):
    assert load_index(tmp_path / "nothing") is None


def test_fingerprint_changes_with_text_and_embedder():
    changed = [CHUNKS[0], Chunk("a#y", "a.md", "Y", "A > Y: stoves and fuel")]
    assert fingerprint(CHUNKS, "hash-256") != fingerprint(changed, "hash-256")
    assert fingerprint(CHUNKS, "hash-256") != fingerprint(CHUNKS, "other")


def test_index_fingerprint_mismatch_rebuilds(tmp_path):
    e = HashEmbedder()
    vectors, rebuilt = load_or_build_index(tmp_path, CHUNKS, e)
    assert rebuilt and vectors.shape == (2, e.dims)
    _, rebuilt_again = load_or_build_index(tmp_path, CHUNKS, e)
    assert not rebuilt_again
    edited = [CHUNKS[0], Chunk("a#y", "a.md", "Y", "A > Y: stoves and fuel")]
    vectors2, rebuilt3 = load_or_build_index(tmp_path, edited, e)
    assert rebuilt3 and np.allclose(vectors2[1], e.embed([edited[1].text])[0])


def test_corrupt_index_is_rebuilt(tmp_path):
    e = HashEmbedder()
    load_or_build_index(tmp_path, CHUNKS, e)
    (tmp_path / "chunks.json").write_text('{"fingerprint": "abc", "chun')  # a save cut short
    vectors, rebuilt = load_or_build_index(tmp_path, CHUNKS, e)
    assert rebuilt and vectors.shape == (2, e.dims)
    assert load_index(tmp_path)[2] == fingerprint(CHUNKS, e.name)
