import sys

import numpy as np
import pytest

from kestrel.knowledge.embed import FastEmbedder, HashEmbedder
from kestrel.models.base import ModelUnavailable


def test_hash_embedder_is_deterministic_and_normalised():
    e = HashEmbedder(dims=64)
    a, b = e.embed(["return a tent", "return a tent"])
    assert a.shape == (64,) and a.dtype == np.float32
    assert np.allclose(a, b) and abs(np.linalg.norm(a) - 1) < 1e-6
    assert np.allclose(HashEmbedder(dims=64).embed_query("return a tent"), a)


def test_similar_texts_score_higher_with_hash_embedder():
    e = HashEmbedder()
    q = e.embed_query("wash sleeping bag")
    close, far = e.embed(["how to wash a sleeping bag", "gas canisters on aircraft"])
    assert q @ close > q @ far


def test_text_with_no_words_embeds_to_zero():
    assert not HashEmbedder(dims=8).embed_query("?!").any()


def test_fastembedder_missing_model_is_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "fastembed", None)  # import fails, nothing is downloaded
    with pytest.raises(ModelUnavailable, match="KESTREL_EMBEDDER=hash"):
        FastEmbedder().embed(["anything"])
