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
