import pytest

from kestrel.knowledge.hybrid import HybridRetriever, rrf
from kestrel.knowledge.keyword import Hit


class Canned:
    def __init__(self, ids):
        self.ids = ids

    def search(self, query, k=3):
        return [Hit(i, i.upper(), f"text {i}", 1.0) for i in self.ids][:k]


def test_rrf_known_values():
    fused = rrf([["a", "b", "c"], ["b", "c", "d"]], k=60)
    assert [i for i, _ in fused] == ["b", "c", "a", "d"]
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)
    assert fused[3][1] == pytest.approx(1 / 63)


def test_hybrid_includes_items_found_by_either():
    hits = HybridRetriever([Canned(["a", "b"]), Canned(["c", "a"])]).search("q", k=3)
    assert [h.id for h in hits] == ["a", "c", "b"]
    assert hits[0].title == "A" and hits[0].score == pytest.approx(1 / 61 + 1 / 62)


def test_hybrid_with_nothing_found_returns_nothing():
    assert HybridRetriever([Canned([]), Canned([])]).search("q") == []
