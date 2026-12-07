from kestrel.knowledge.chunking import chunk_all
from kestrel.knowledge.docs import load_docs
from kestrel.knowledge.evalset import EvalCase, load_evalset, recall_at_k, report
from kestrel.knowledge.keyword import Hit


class Canned:
    def __init__(self, answers):
        self.answers = answers

    def search(self, query, k=3):
        return [Hit(i, "", "", 1.0) for i in self.answers.get(query, [])][:k]


CASES = [EvalCase("q1", ["a#x"]), EvalCase("q2", ["b#y", "b#z"]), EvalCase("q3", [])]


def test_recall_at_k_counts_answerable_only():
    r = Canned({"q1": ["c#1", "a#x"], "q2": ["b#q"], "q3": ["a#x"]})
    assert recall_at_k(r, CASES, k=2) == 0.5
    assert recall_at_k(r, CASES, k=1) == 0.0


def test_whole_document_hit_counts_for_its_chunks():
    assert recall_at_k(Canned({"q1": ["a.md"], "q2": ["b.md"]}), CASES, k=1) == 1.0


def test_report_lists_each_case():
    rows = report(Canned({"q1": ["a#x"]}), CASES, k=3)
    assert rows[0] == ("q1", True, ["a#x"]) and rows[1] == ("q2", False, []) and rows[2] == ("q3", True, [])


def test_evalset_ids_exist_in_chunks():
    ids = {c.id for c in chunk_all(load_docs())}
    cases = load_evalset()
    assert len(cases) >= 18 and sum(1 for c in cases if not c.expected) >= 2
    for case in cases:
        assert set(case.expected) <= ids, case.question
