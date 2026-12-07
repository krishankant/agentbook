from kestrel.knowledge.chunking import chunk_all, chunk_doc, slug, split_sections
from kestrel.knowledge.docs import Doc, load_docs

DOC = Doc("care.md", "Care guide", "# Care guide\n\nIntro words here.\n\n## Washing\n\nWash at 30.\n\n## Drying it\n\nDry low.\n")


def test_slug():
    assert slug("Drying & storage!") == "drying-storage"


def test_sections_follow_headings():
    assert split_sections(DOC) == [("Care guide", "Intro words here."), ("Washing", "Wash at 30."),
                                   ("Drying it", "Dry low.")]


def test_heading_only_section_is_skipped():
    doc = Doc("x.md", "X", "# X\n\n## A\n\nalpha\n")
    assert split_sections(doc) == [("A", "alpha")]


def test_chunk_ids_are_stable_and_unique():
    chunks = chunk_all(load_docs())
    ids = [c.id for c in chunks]
    assert len(ids) == len(set(ids))
    assert "returns#used-items" in ids and "returns#returns-and-refunds" in ids
    assert ids == [c.id for c in chunk_all(load_docs())]


def test_heading_path_prefixed():
    chunks = chunk_doc(DOC)
    assert [c.text for c in chunks] == ["Care guide: Intro words here.", "Care guide > Washing: Wash at 30.",
                                        "Care guide > Drying it: Dry low."]
    assert chunks[1].id == "care#washing" and chunks[1].doc == "care.md" and chunks[1].heading == "Washing"


def test_long_section_is_split_without_empty_chunks():
    body = " ".join(f"w{i}" for i in range(250))
    chunks = chunk_doc(Doc("long.md", "Long", body), max_words=100, overlap_words=20)
    assert [c.id for c in chunks] == ["long#long", "long#long-2", "long#long-3"]
    for c in chunks:
        words = c.text.split(": ", 1)[1].split()
        assert 0 < len(words) <= 100
    assert chunks[-1].text.endswith("w249")


def test_overlap_repeats_tail_words():
    body = " ".join(f"w{i}" for i in range(150))
    first, second = chunk_doc(Doc("o.md", "O", body), max_words=100, overlap_words=20)
    assert first.text.split()[-20:] == second.text.split(": ", 1)[1].split()[:20]


def test_all_shop_chunks_fit_the_limit():
    for c in chunk_all(load_docs()):
        assert 0 < len(c.text.split(": ", 1)[1].split()) <= 120
