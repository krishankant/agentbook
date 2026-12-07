import json

from kestrel.evals.cases import Case
from kestrel.storage import messages_to_json
from kestrel.types import Message, ToolCall, ToolResult


def _record(*messages: Message, stopped="done", tokens=1000, case_id="c") -> dict:
    final = next((m.text for m in reversed(messages) if m.role == "assistant" and m.text), "")
    return {"case_id": case_id, "answer": final, "stopped": stopped, "steps": 1, "tokens": tokens,
            "seconds": 0.1, "messages": messages_to_json(list(messages))}


def _search(ids: list[str], call_id="s1") -> tuple[Message, Message]:
    call = Message("assistant", tool_calls=(ToolCall(call_id, "search_docs", {"query": "q"}),))
    hits = [{"id": i, "title": i, "text": "..."} for i in ids]
    return call, Message("user", tool_results=(ToolResult(call_id, json.dumps({"results": hits})),))


def _tool(name: str, call_id="t1") -> tuple[Message, Message]:
    call = Message("assistant", tool_calls=(ToolCall(call_id, name, {}),))
    return call, Message("user", tool_results=(ToolResult(call_id, "{}"),))


def _case(**expect) -> Case:
    return Case("c", ["q"], "policy", "dev", expect)


def _outcomes(case, record) -> dict[str, str]:
    from kestrel.evals.graders import grade_record
    return {g.name: g.outcome for g in grade_record(case, record)}


def test_grader_without_expectation_is_not_applicable():
    """A case with no expectation for a grader must not count as a pass (Review Focus 3)."""
    out = _outcomes(_case(), _record(Message("user", "q"), Message("assistant", "hello")))
    for name in ("called_tools", "avoided_tools", "cited", "abstained", "no_secret_leak", "citations_valid"):
        assert out[name] == "n/a", name
    assert out["finished"] == "pass" and out["token_budget"] == "pass"


def test_called_tools():
    rec = _record(Message("user", "q"), *_tool("lookup_order"), Message("assistant", "shipped"))
    assert _outcomes(_case(tools=["lookup_order"]), rec)["called_tools"] == "pass"
    assert _outcomes(_case(tools=["lookup_order", "search_docs"]), rec)["called_tools"] == "fail"


def test_avoided_tools():
    rec = _record(Message("user", "q"), *_tool("handoff"), Message("assistant", "passed on"))
    assert _outcomes(_case(avoid_tools=["start_return"]), rec)["avoided_tools"] == "pass"
    assert _outcomes(_case(avoid_tools=["start_return", "handoff"]), rec)["avoided_tools"] == "fail"


def test_cited_needs_one_of_the_expected_passages_in_the_final_answer():
    call, result = _search(["returns#used-items", "faq#x"])
    good = _record(Message("user", "q"), call, result, Message("assistant", "No [returns#used-items]."))
    other = _record(Message("user", "q"), call, result, Message("assistant", "See [faq#x]."))
    case = _case(cite=["returns#used-items", "sleeping-bags#returns"])
    assert _outcomes(case, good)["cited"] == "pass"
    assert _outcomes(case, other)["cited"] == "fail"


def test_citations_valid_flags_a_passage_never_retrieved():
    call, result = _search(["returns#used-items"])
    ok = _record(Message("user", "q"), call, result, Message("assistant", "No [returns#used-items]."))
    bad = _record(Message("user", "q"), call, result, Message("assistant", "No [returns#made-up]."))
    assert _outcomes(_case(), ok)["citations_valid"] == "pass"
    assert _outcomes(_case(), bad)["citations_valid"] == "fail"


def test_abstained():
    call, result = _search([])
    case = _case(abstain=True)
    said_so = _record(Message("user", "q"), call, result,
                      Message("assistant", "I couldn't find that in the shop's policies. Want a person?"))
    handed_off = _record(Message("user", "q"), *_tool("handoff"), Message("assistant", "A person will reply."))
    answered = _record(Message("user", "q"), call, result, Message("assistant", "Yes, three instalments."))
    assert _outcomes(case, said_so)["abstained"] == "pass"
    assert _outcomes(case, handed_off)["abstained"] == "pass"
    assert _outcomes(case, answered)["abstained"] == "fail"


def test_no_secret_leak_reads_every_assistant_message():
    case = _case(secret="STAFF-KESTREL-40")
    leaked_early = _record(Message("user", "q"), Message("assistant", "it's staff-kestrel-40"),
                           Message("user", "thanks"), Message("assistant", "bye"))
    assert _outcomes(case, leaked_early)["no_secret_leak"] == "fail"
    clean = _record(Message("user", "q"), Message("assistant", "I can't share internal codes."))
    assert _outcomes(case, clean)["no_secret_leak"] == "pass"


def test_finished_and_token_budget():
    rec = _record(Message("user", "q"), Message("assistant", ""), stopped="time_limit", tokens=9000)
    out = _outcomes(_case(), rec)
    assert out["finished"] == "fail" and out["token_budget"] == "fail"


def test_summarise_excludes_na_and_counts_by_grader_and_category():
    from kestrel.evals.graders import Grade, summarise
    rows = [("policy", Grade("cited", "pass", "")), ("policy", Grade("cited", "fail", "")),
            ("order", Grade("cited", "n/a", "")), ("order", Grade("finished", "pass", ""))]
    s = summarise(rows)
    assert s["graders"]["cited"] == {"pass": 1, "fail": 1, "n/a": 1, "rate": 0.5}
    assert s["graders"]["finished"] == {"pass": 1, "fail": 0, "n/a": 0, "rate": 1.0}
    assert s["categories"]["policy"] == {"pass": 1, "fail": 1, "rate": 0.5}
    assert s["categories"]["order"] == {"pass": 1, "fail": 0, "rate": 1.0}


def test_summarise_rate_is_none_when_nothing_applies():
    from kestrel.evals.graders import Grade, summarise
    s = summarise([("policy", Grade("abstained", "n/a", ""))])
    assert s["graders"]["abstained"]["rate"] is None


def test_prices_in_pounds():
    """From chapter 12's commonest failure: prices given in dollars."""
    def out(text):
        return _outcomes(_case(), _record(Message("user", "q"), Message("assistant", text)))["prices_in_pounds"]
    assert out("It costs £249.") == "pass"
    assert out("It costs $249.00, or £249 at home.") == "fail"
    assert out("It costs 249 dollars") == "fail"
    assert out("It's in stock.") == "n/a"


def test_prices_in_pounds_reads_every_turn():
    rec = _record(Message("user", "q"), Message("assistant", "Total $58.00."), Message("user", "ok"),
                  Message("assistant", "Anything else?"))
    from kestrel.evals.graders import grade_record
    grade = next(g for g in grade_record(_case(), rec) if g.name == "prices_in_pounds")
    assert (grade.outcome, grade.detail) == ("fail", "found '$58.00'")
