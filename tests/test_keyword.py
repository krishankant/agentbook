import pytest

from kestrel.knowledge.keyword import KeywordRetriever, tokenize

ITEMS = [
    ("returns", "Returns", "You can return unused items within 30 days for a refund."),
    ("tents", "Tents", "Pitch the tent with the narrow end into the wind."),
    ("stoves", "Stoves", "Never use a stove inside a tent."),
]


def test_tokenize_drops_stopwords_and_punctuation():
    assert tokenize("Can I return THE tent, please?!") == ["return", "tent", "please"]


def test_keyword_ranks_doc_with_more_query_words_first():
    hits = KeywordRetriever(ITEMS).search("stove inside tent", k=3)
    assert [h.id for h in hits] == ["stoves", "tents"]  # items with no shared word are left out
    assert hits[0].score == 3 and hits[0].title == "Stoves"


@pytest.mark.parametrize("query", ["", "?!", "the a and"])
def test_keyword_empty_query_returns_nothing(query):
    assert KeywordRetriever(ITEMS).search(query) == []


def test_keyword_respects_k():
    assert len(KeywordRetriever(ITEMS).search("tent stove return", k=2)) == 2
