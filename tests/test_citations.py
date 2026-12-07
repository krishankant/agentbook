import json

from kestrel.knowledge.citations import check_citations, extract_citations, retrieved_ids, strip_citations
from kestrel.types import Message, ToolCall, ToolResult


def test_extracts_citations_in_order_without_repeats():
    text = "Used bags can't go back [returns#used-items]. See also [faq#x][returns#used-items]."
    assert extract_citations(text) == ["returns#used-items", "faq#x"]


def test_unknown_citation_is_flagged():
    check = check_citations("No [returns#used-items] and [returns#made-up]", {"returns#used-items"})
    assert check.cited == ["returns#used-items", "returns#made-up"]
    assert check.unknown == ["returns#made-up"] and not check.ok


def test_answer_without_citation_after_search_is_flagged():
    check = check_citations("Yes, of course you can.", {"returns#used-items"})
    assert check.uncited_answer and not check.ok


def test_answer_without_search_needs_no_citation():
    check = check_citations("Your order K-1003 has shipped.", set())
    assert check.ok and not check.uncited_answer


def test_good_answer_is_ok():
    assert check_citations("No [returns#used-items].", {"returns#used-items", "faq#x"}).ok


def _search_turn(call_id, ids):
    call = Message("assistant", tool_calls=(ToolCall(call_id, "search_docs", {"query": "q"}),))
    payload = {"results": [{"id": i, "title": "", "text": ""} for i in ids]} if ids else {"results": [], "note": "x"}
    return [call, Message("user", tool_results=(ToolResult(call_id, json.dumps(payload)),))]


def test_retrieved_ids_from_transcript():
    other = [Message("assistant", tool_calls=(ToolCall("c9", "lookup_order", {"order_id": "K-1001"}),)),
             Message("user", tool_results=(ToolResult("c9", '{"results": [{"id": "not-a-doc#x"}]}'),))]
    messages = [Message("user", text="hi"), *_search_turn("c1", ["a#x", "b#y"]), *other, *_search_turn("c2", [])]
    assert retrieved_ids(messages) == {"a#x", "b#y"}


def test_error_results_are_ignored():
    call = Message("assistant", tool_calls=(ToolCall("c1", "search_docs", {"query": "q"}),))
    bad = Message("user", tool_results=(ToolResult("c1", "missing required argument: query", is_error=True),))
    assert retrieved_ids([call, bad]) == set()


def test_strip_citations_removes_only_the_named_ones():
    text = "No [returns#used-items], see [returns#made-up]."
    assert strip_citations(text, ["returns#made-up"]) == "No [returns#used-items], see."


def test_truncated_search_result_is_skipped_not_a_crash():
    # Chapter 7's whole-document results were cut at the tool's size limit; such a result,
    # saved in a session, is not valid JSON.
    call = Message("assistant", tool_calls=(ToolCall("c1", "search_docs", {"query": "q"}),))
    cut = Message("user", tool_results=(ToolResult("c1", '{"results": [{"id": "returns.md", "te\n[truncated: 397 more characters]'),))
    assert retrieved_ids([call, cut, *_search_turn("c2", ["a#x"])]) == {"a#x"}
