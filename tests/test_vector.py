from kestrel.knowledge.chunking import Chunk
from kestrel.knowledge.embed import HashEmbedder
from kestrel.knowledge.vector import VectorRetriever

CHUNKS = [
    Chunk("a#wash", "a.md", "Washing", "A > Washing: wash the sleeping bag at 30 degrees"),
    Chunk("a#store", "a.md", "Storage", "A > Storage: store the sleeping bag loosely"),
    Chunk("b#fuel", "b.md", "Fuel", "B > Fuel: gas canisters are not allowed on aircraft"),
]


def test_vector_top_k_order():
    hits = VectorRetriever(CHUNKS, HashEmbedder()).search("how do I wash my sleeping bag", k=2)
    assert [h.id for h in hits] == ["a#wash", "a#store"]
    assert hits[0].score > hits[1].score and hits[0].title == "Washing"


def test_zero_query_returns_nothing():
    assert VectorRetriever(CHUNKS, HashEmbedder()).search("?!") == []


def test_precomputed_vectors_are_used():
    e = HashEmbedder()
    vectors = e.embed([c.text for c in CHUNKS])
    r = VectorRetriever(CHUNKS, e, vectors=vectors)
    assert r.search("aircraft canisters", k=1)[0].id == "b#fuel"
