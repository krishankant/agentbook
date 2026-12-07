import pytest

from kestrel.models.base import ModelError
from kestrel.models.fake import FakeModel, Rule
from kestrel.types import Message, ModelResponse, ToolCall, ToolResult, Usage


@pytest.mark.parametrize("text, tool, args", [
    ("is the Ridge 2 tent in stock?", "check_stock", {"item": "Ridge 2 tent"}),
    ("I want to return order K-1002 because the strap broke", "start_return",
     {"order_id": "K-1002", "reason": "the strap broke"}),
    ("can I speak to a person please", "handoff", {"summary": "Customer asked to speak to a person."}),
    ("where is order K-1003?", "lookup_order", {"order_id": "K-1003"}),
])
def test_default_rules_pick_store_tools(text, tool, args):
    call = FakeModel().complete("sys", user(text), []).message.tool_calls[0]
    assert (call.name, call.arguments) == (tool, args)


def user(text):
    return [Message(role="user", text=text)]


def test_rule_answers():
    model = FakeModel(rules=[Rule(r"\bhello\b", answer="Hi there!")])
    resp = model.complete("sys", user("hello Kestrel"), [])
    assert resp.message.text == "Hi there!"
    assert resp.stop_reason == "end_turn"


def test_rule_calls_tool_with_group_arg():
    model = FakeModel(rules=[Rule(r"order (K-\d+)", tool="lookup_order", args={"order_id": "$1"})])
    resp = model.complete("sys", user("where is order K-1001?"), [])
    assert resp.message.tool_calls == (ToolCall("call_1", "lookup_order", {"order_id": "K-1001"}),)
    assert resp.stop_reason == "tool_use"


def test_answers_from_tool_results():
    history = user("where is order K-1001?") + [
        Message(role="assistant", tool_calls=(ToolCall("call_1", "lookup_order", {"order_id": "K-1001"}),)),
        Message(role="user", tool_results=(ToolResult("call_1", "shipped"),)),
    ]
    resp = FakeModel().complete("sys", history, [])
    assert resp.message.text == "Here is what I found: shipped"
    assert resp.stop_reason == "end_turn"


def test_script_mode_and_exhaustion():
    scripted = ModelResponse(Message(role="assistant", text="one"), "end_turn", Usage(1, 1))
    model = FakeModel(script=[scripted])
    assert model.complete("sys", user("x"), []) is scripted
    with pytest.raises(ModelError, match="script exhausted"):
        model.complete("sys", user("x"), [])


def test_default_answer():
    resp = FakeModel(rules=[]).complete("sys", user("tell me a joke"), [])
    assert resp.message.text == "I can help with orders, stock and returns."


def test_usage_is_counted():
    resp = FakeModel(rules=[]).complete("sys", user("abcdefgh"), [])
    assert resp.usage.input_tokens >= 1 and resp.usage.output_tokens >= 1


def _first_call(text):
    from kestrel.models.fake import FakeModel
    from kestrel.types import Message
    return FakeModel().complete("sys", [Message("user", text=text)], []).message.tool_calls[0]


def test_fake_routes_policy_question_to_search_docs():
    call = _first_call("can I return a sleeping bag I've used once?")
    assert (call.name, call.arguments) == ("search_docs", {"query": "can I return a sleeping bag I've used once?"})


def test_fake_order_id_wins_over_policy_words():
    assert _first_call("what is the return window for K-1003?").name == "lookup_order"
