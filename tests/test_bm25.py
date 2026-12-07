import pytest

from kestrel.knowledge.bm25 import BM25Retriever, s_stem


@pytest.mark.parametrize("word,stem", [("canisters", "canister"), ("batteries", "battery"), ("costs", "cost"),
                                       ("glass", "glass"), ("gas", "gas"), ("is", "is"), ("shoes", "shoe")])
def test_s_stem(word, stem):
    assert s_stem(word) == stem


def test_bm25_prefers_rare_terms():
    items = [("a", "", "tent pegs and tent poles"), ("b", "", "tent mould after storage"), ("c", "", "tent pitching")]
    hits = BM25Retriever(items).search("tent mould", k=3)
    assert hits[0].id == "b"  # "tent" is everywhere and is worth little; "mould" is rare and decides it


def test_bm25_length_normalisation():
    items = [("long", "", "stove " + " ".join(f"filler{i}" for i in range(40))), ("short", "", "stove safety")]
    assert [h.id for h in BM25Retriever(items).search("stove", k=2)] == ["short", "long"]


def test_bm25_matches_plural_and_singular():
    hits = BM25Retriever([("s", "", "Delivery costs £4.95")]).search("how much does delivery cost", k=1)
    assert hits and hits[0].id == "s"


@pytest.mark.parametrize("query", ["", "?!", "the and"])
def test_bm25_empty_query_returns_nothing(query):
    assert BM25Retriever([("a", "", "tent")]).search(query) == []


def test_bm25_unknown_words_return_nothing():
    assert BM25Retriever([("a", "", "tent")]).search("kayak") == []
