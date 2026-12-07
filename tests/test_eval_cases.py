from kestrel.evals.cases import CATEGORIES, Case, load_cases


def test_load_cases_and_split_filter(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text('{"id": "a", "turns": ["hi"], "category": "greeting", "split": "dev", "expect": {}}\n'
                 '\n{"id": "b", "turns": ["x", "y"], "category": "policy", "split": "test", "expect": {"tools": ["search_docs"]}}\n')
    assert [c.id for c in load_cases(p)] == ["a", "b"]
    assert load_cases(p, split="test") == [Case("b", ["x", "y"], "policy", "test", {"tools": ["search_docs"]})]


def test_shipped_case_ids_unique_and_categories_known():
    cases = load_cases()
    assert len({c.id for c in cases}) == len(cases) >= 30
    assert {c.category for c in cases} <= CATEGORIES
    assert {c.split for c in cases} == {"dev", "test"}
