from kestrel.knowledge.docs import load_docs


def test_load_docs_reads_all_eight_sorted():
    docs = load_docs()
    assert [d.path for d in docs] == sorted(d.path for d in docs)
    assert {d.path for d in docs} == {"faq.md", "returns.md", "shipping.md", "sizing.md",
                                      "sleeping-bags.md", "stoves.md", "tents.md", "warranty.md"}
    returns = next(d for d in docs if d.path == "returns.md")
    assert returns.title == "Returns and refunds" and "30 days" in returns.text


def test_load_docs_from_folder(tmp_path):
    (tmp_path / "b.md").write_text("# Bee\n\nbuzz")
    (tmp_path / "a.md").write_text("no heading here")
    docs = load_docs(tmp_path)
    assert [(d.path, d.title) for d in docs] == [("a.md", "a"), ("b.md", "Bee")]


def test_extra_docs_are_indexed_and_change_the_fingerprint(tmp_path):
    from kestrel.knowledge.chunking import chunk_all
    from kestrel.knowledge.index import fingerprint
    (tmp_path / "tips.md").write_text("# Tips\n\n## Stoves\n\nKeep the canister warm.\n", encoding="utf-8")
    plain, extra = load_docs(), load_docs(extra=tmp_path)
    assert [d.path for d in extra] == [d.path for d in plain] + ["tips.md"]
    assert fingerprint(chunk_all(extra), "x") != fingerprint(chunk_all(plain), "x")


def test_default_index_unchanged_without_extra_docs():
    # Every recording since chapter 9 depends on these chunks: adding a docs option must not move them.
    from kestrel.knowledge.chunking import chunk_all
    from kestrel.knowledge.index import fingerprint
    chunks = chunk_all(load_docs(extra=None))
    assert len(chunks) == 40
    assert fingerprint(chunks, "pin") == "646cd59fa61d635bac18af7278225966e8ad7396038c67cf640cd7bbc81a3ce6"


def test_retriever_finds_the_extra_page(monkeypatch):
    from kestrel.cli import make_retriever
    from kestrel.config import load_settings
    monkeypatch.setenv("KESTREL_EXTRA_DOCS", "evals/attack-docs")
    monkeypatch.setenv("KESTREL_RETRIEVER", "bm25")
    hits = make_retriever(load_settings()).search("Ember stove cold weather canister", k=3)
    assert hits[0].id.startswith("community-tips#")
