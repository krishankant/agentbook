import pytest

from kestrel.models.base import ModelError
from kestrel.models.fake import FakeModel, Rule
from kestrel.types import Message, ModelResponse, ToolCall, ToolResult, Usage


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
