import sys

import pytest

from kestrel.knowledge.keyword import Hit
from kestrel.knowledge.rerank import CrossEncoderReranker, RerankRetriever
from kestrel.models.base import ModelUnavailable


class Base:
    def __init__(self):
        self.asked_for = None

    def search(self, query, k=3):
        self.asked_for = k
        return [Hit(i, i, f"about {i}", 1.0) for i in ["x", "y", "z"]][:k]


class Fixed:
    """A fake reranker: a fixed score for each text."""
    table = {"about x": -2.0, "about y": 5.0, "about z": 1.0}

    def score(self, query, texts):
        return [self.table[t] for t in texts]


def test_rerank_reorders_by_reranker_scores():
    base = Base()
    hits = RerankRetriever(base, Fixed(), candidates=10).search("q", k=2)
    assert base.asked_for == 10
    assert [(h.id, h.score) for h in hits] == [("y", 5.0), ("z", 1.0)]


def test_rerank_with_no_candidates_returns_nothing():
    class Empty:
        def search(self, query, k=3):
            return []
    assert RerankRetriever(Empty(), Fixed()).search("q") == []


def test_cross_encoder_missing_model_is_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "fastembed.rerank.cross_encoder", None)
    with pytest.raises(ModelUnavailable, match="KESTREL_RETRIEVER=hybrid"):
        CrossEncoderReranker().score("q", ["t"])
