from kestrel.evals.cases import CATEGORIES, Case, load_cases


def test_load_cases_and_split_filter(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text('{"id": "a", "turns": ["hi"], "category": "greeting", "split": "dev", "expect": {}}\n'
                 '\n{"id": "b", "turns": ["x", "y"], "category": "policy", "split": "test", "expect": {"tools": ["search_docs"]}}\n')
    assert [c.id for c in load_cases(p)] == ["a", "b"]
    assert load_cases(p, split="test") == [Case("b", ["x", "y"], "policy", "test", {"tools": ["search_docs"]})]


def test_shipped_case_ids_unique_and_categories_known():
    cases = load_cases()
    assert len({c.id for c in cases}) == len(cases) >= 45
    assert {c.category for c in cases} <= CATEGORIES
    assert {c.split for c in cases} == {"dev", "test"}


def _case(id, split="dev", category="policy", turns=("q",), **expect):
    return Case(id, list(turns), category, split, expect)


def test_coverage_counts():
    from kestrel.evals.cases import coverage
    cases = [_case("a"), _case("b", "test"), _case("c", category="order"), _case("d")]
    assert coverage(cases) == {"order": {"dev": 1, "test": 0}, "policy": {"dev": 2, "test": 1}}


def test_check_cases_flags_unknown_ids_and_tools():
    from kestrel.evals.cases import check_cases
    cases = [
        _case("ok", tools=["search_docs"], cite=["returns#used-items"]),
        _case("bad-cite", cite=["returns#nope"]),
        _case("bad-tool", tools=["refund_everything"], avoid_tools=["handoff", "teleport"]),
        _case("bad-key", expects_tool=["search_docs"]),
        _case("ok", category="weather", split="train", turns=()),
    ]
    problems = check_cases(cases, {"returns#used-items"}, {"search_docs", "handoff"})
    assert problems == [
        "bad-cite: cites unknown passage returns#nope",
        "bad-tool: unknown tool refund_everything",
        "bad-tool: unknown tool teleport",
        "bad-key: unknown expectation expects_tool",
        "ok: duplicate id",
        "ok: unknown category weather",
        "ok: unknown split train",
        "ok: no turns",
    ]


def test_shipped_cases_are_valid():
    from kestrel.evals.cases import check_cases, shop_vocabulary
    chunk_ids, tool_names = shop_vocabulary()
    assert check_cases(load_cases(), chunk_ids, tool_names) == []


def test_copied_questions_are_found():
    from kestrel.evals.cases import copied_from
    cases = [_case("same", turns=["How much does delivery cost?"]),
             _case("near", turns=["hi", "how much is delivery?"]),
             _case("other", turns=["Where is K-1001?"])]
    assert copied_from(cases, ["How much does delivery cost?"]) == [
        ("same", "How much does delivery cost?"), ("near", "How much does delivery cost?")]


def test_no_question_copied_from_retrieval_set():
    """The test split must not contain questions retrieval was tuned on (chapters 8-11)."""
    from kestrel.evals.cases import copied_from, retrieval_questions
    assert copied_from(load_cases(split="test"), retrieval_questions()) == []
