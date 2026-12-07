import json
import time

from kestrel.shop import Shop
from kestrel.storage import SQLiteStore
from kestrel.tools import Tool, ToolRegistry, store_tools
from kestrel.types import ToolCall, ToolSpec

ECHO = ToolSpec("echo", "Echo text.", {
    "type": "object",
    "properties": {"text": {"type": "string"}, "times": {"type": "integer"}},
    "required": ["text"],
})


def registry(fn=lambda text, times=1: text * times, **kw):
    return ToolRegistry([Tool(ECHO, fn)], **kw)


def test_unknown_tool_is_error_result():
    r = registry().run(ToolCall("c1", "nope", {}))
    assert r.is_error and r.tool_call_id == "c1"
    assert r.content == "unknown tool: nope. Available: echo"


def test_missing_required_arg_is_error_result():
    r = registry().run(ToolCall("c1", "echo", {}))
    assert r.is_error and "missing required argument: text" in r.content


def test_wrong_type_is_error_result():
    r = registry().run(ToolCall("c1", "echo", {"text": "a", "times": "2"}))
    assert r.is_error and "times" in r.content and "integer" in r.content


def test_unknown_arg_is_error_result():
    r = registry().run(ToolCall("c1", "echo", {"text": "a", "colour": "red"}))
    assert r.is_error and "unknown argument: colour" in r.content


def test_exception_becomes_error_result():
    def broken(text, times=1):
        raise ValueError("database is down")
    r = registry(broken).run(ToolCall("c1", "echo", {"text": "a"}))
    assert r.is_error and r.content == "ValueError: database is down"


def test_timeout_becomes_error_result():
    def slow(text, times=1):
        time.sleep(0.5)
        return text
    r = registry(slow, timeout_s=0.1).run(ToolCall("c1", "echo", {"text": "a"}))
    assert r.is_error and r.content == "timed out after 0.1s"


def test_truncation_marks_remaining():
    r = registry(max_chars=10).run(ToolCall("c1", "echo", {"text": "x" * 25}))
    assert not r.is_error
    assert r.content == "x" * 10 + "\n[truncated: 15 more characters]"


def tools_with_store(tmp_path):
    return store_tools(Shop.load(), SQLiteStore(tmp_path / "k.db"), "s-test")


def test_store_tools_specs_are_valid_schema(tmp_path):
    specs = tools_with_store(tmp_path).specs()
    assert [s.name for s in specs] == ["lookup_order", "check_stock", "start_return", "handoff"]
    for s in specs:
        assert s.parameters["type"] == "object"
        assert set(s.parameters["required"]) <= set(s.parameters["properties"])


def test_check_stock_states_availability_in_words(tmp_path):
    tools = tools_with_store(tmp_path)
    out = json.loads(tools.run(ToolCall("a", "check_stock", {"item": "Summit 3 tent"})).content)
    assert out["availability"] == "OUT OF STOCK"
    ok = json.loads(tools.run(ToolCall("b", "check_stock", {"item": "Ridge 2 tent"})).content)
    assert ok["availability"] == "in stock (4 left)"


def test_store_tools_behaviour(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    tools = store_tools(Shop.load(), store, "s-test", customer="ana.ruiz@mail.example")
    assert "we_sell" in json.loads(tools.run(ToolCall("a", "check_stock", {"item": "hammock"})).content)
    assert "no order" in tools.run(ToolCall("b", "lookup_order", {"order_id": "K-9999"})).content
    started = json.loads(tools.run(ToolCall("c", "start_return", {"order_id": "K-1001", "reason": "strap broke"})).content)
    assert started["return_id"] == "R-0001"
    assert json.loads(tools.run(ToolCall("d", "handoff", {"summary": "wants a person"})).content)["handoff_id"] == "H-0001"
    assert store.add_return("K-1001", "x") == "R-0002"  # the tool's return was written to the store


def test_search_tool_returns_results_json():
    from kestrel.knowledge.keyword import KeywordRetriever
    from kestrel.tools import search_tool
    tool = search_tool(KeywordRetriever([("returns", "Returns", "Return within 30 days.")]))
    assert tool.name == "search_docs"
    out = json.loads(tool.fn(query="return days"))
    assert out == {"results": [{"id": "returns", "title": "Returns", "text": "Return within 30 days."}]}


def test_search_tool_reports_nothing_found():
    from kestrel.knowledge.keyword import KeywordRetriever
    from kestrel.tools import search_tool
    out = json.loads(search_tool(KeywordRetriever([("a", "A", "tents")])).fn(query="bicycles"))
    assert out == {"results": [], "note": "nothing found for 'bicycles'"}


def test_registry_with_tools_adds_a_tool():
    from kestrel.tools import ToolRegistry, search_tool
    from kestrel.knowledge.keyword import KeywordRetriever
    base = ToolRegistry([])
    more = base.with_tools(search_tool(KeywordRetriever([])))
    assert [s.name for s in more.specs()] == ["search_docs"] and base.specs() == []


def test_low_score_results_become_nothing_found():
    from kestrel.knowledge.keyword import KeywordRetriever
    from kestrel.tools import search_tool
    r = KeywordRetriever([("a", "A", "tent poles"), ("b", "B", "tent")])
    out = json.loads(search_tool(r, min_score=2).fn(query="tent poles"))
    assert [x["id"] for x in out["results"]] == ["a"]
    out = json.loads(search_tool(r, min_score=5).fn(query="tent poles"))
    assert out == {"results": [], "note": "nothing found for 'tent poles'"}


def test_search_gets_time_for_a_cold_start():
    """The first search loads embedding and reranking models; the 5 s default timed it out (ch12 baseline)."""
    from kestrel.knowledge.keyword import KeywordRetriever
    from kestrel.tools import search_tool
    assert search_tool(KeywordRetriever([])).timeout_s == 30.0
    assert search_tool(KeywordRetriever([]), timeout_s=2.0).timeout_s == 2.0
