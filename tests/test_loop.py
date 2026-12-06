import json

from kestrel.loop import Agent
from kestrel.models.fake import FakeModel
from kestrel.shop import Shop
from kestrel.types import Message, ModelResponse, ToolCall, ToolSpec, Usage

ORDER_SPEC = ToolSpec("lookup_order", "Look up an order by id.",
                      {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]})


def order_tool():
    shop = Shop.load()
    return {"lookup_order": lambda order_id: json.dumps(shop.order(order_id))}


def test_single_turn_answer():
    result = Agent(FakeModel(), order_tool(), [ORDER_SPEC], "sys").run("hello")
    assert result.stopped == "done" and result.steps == 1
    assert result.text.startswith("Hello!")


def test_tool_round_trip():
    result = Agent(FakeModel(), order_tool(), [ORDER_SPEC], "sys").run("where is order K-1003?")
    assert result.stopped == "done" and result.steps == 2
    assert "shipped" in result.text
    roles = [(m.role, bool(m.tool_calls), bool(m.tool_results)) for m in result.messages]
    assert roles == [("user", False, False), ("assistant", True, False), ("user", False, True), ("assistant", False, False)]


def test_max_steps_stops():
    call = ModelResponse(Message("assistant", tool_calls=(ToolCall("c", "lookup_order", {"order_id": "K-1001"}),)),
                         "tool_use", Usage(1, 1))
    model = FakeModel(script=[call] * 10)
    result = Agent(model, order_tool(), [ORDER_SPEC], "sys", max_steps=3).run("loop forever")
    assert result.stopped == "max_steps" and result.steps == 3 and result.text == ""


def test_usage_accumulates():
    result = Agent(FakeModel(), order_tool(), [ORDER_SPEC], "sys").run("where is order K-1003?")
    assert result.usage.total > 0
    assert result.usage.input_tokens >= 2


def test_history_is_prepended():
    history = [Message("user", text="hi"), Message("assistant", text="Hello!")]
    result = Agent(FakeModel(), order_tool(), [ORDER_SPEC], "sys").run("where is order K-1003?", history)
    assert result.messages[:2] == history
