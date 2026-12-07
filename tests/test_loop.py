from kestrel.loop import Agent
from kestrel.models.fake import FakeModel
from kestrel.shop import Shop
from kestrel.storage import SQLiteStore
from kestrel.tools import store_tools
from kestrel.types import Message, ModelResponse, ToolCall, Usage


def order_tool():
    import tempfile
    return store_tools(Shop.load(), SQLiteStore(tempfile.mkdtemp() + "/k.db"), "s-test", customer="chen.li@mail.example")


def test_single_turn_answer():
    result = Agent(FakeModel(), order_tool(), "sys").run("hello")
    assert result.stopped == "done" and result.steps == 1
    assert result.text.startswith("Hello!")


def test_tool_round_trip():
    result = Agent(FakeModel(), order_tool(), "sys").run("where is order K-1003?")
    assert result.stopped == "done" and result.steps == 2
    assert "shipped" in result.text
    roles = [(m.role, bool(m.tool_calls), bool(m.tool_results)) for m in result.messages]
    assert roles == [("user", False, False), ("assistant", True, False), ("user", False, True), ("assistant", False, False)]


def test_max_steps_stops():
    call = ModelResponse(Message("assistant", tool_calls=(ToolCall("c", "lookup_order", {"order_id": "K-1001"}),)),
                         "tool_use", Usage(1, 1))
    model = FakeModel(script=[call] * 10)
    result = Agent(model, order_tool(), "sys", max_steps=3).run("loop forever")
    assert result.stopped == "max_steps" and result.steps == 3 and result.text == ""


def test_usage_accumulates():
    result = Agent(FakeModel(), order_tool(), "sys").run("where is order K-1003?")
    assert result.usage.total > 0
    assert result.usage.input_tokens >= 2


def test_history_is_prepended():
    history = [Message("user", text="hi"), Message("assistant", text="Hello!")]
    result = Agent(FakeModel(), order_tool(), "sys").run("where is order K-1003?", history)
    assert result.messages[:2] == history


def test_loop_continues_after_bad_tool_call():
    bad = ModelResponse(Message("assistant", tool_calls=(ToolCall("c1", "nope", {}),)), "tool_use", Usage(1, 1))
    done = ModelResponse(Message("assistant", text="Sorry, let me try again."), "end_turn", Usage(1, 1))
    result = Agent(FakeModel(script=[bad, done]), order_tool(), "sys").run("x")
    assert result.stopped == "done"
    errors = [r for m in result.messages for r in m.tool_results if r.is_error]
    assert errors and errors[0].content.startswith("unknown tool: nope")


def test_model_sees_fitted_history_but_transcript_is_full():
    seen = []

    class Recording(FakeModel):
        def complete(self, system, messages, tools):
            seen.append(list(messages))
            return super().complete(system, messages, tools)

    old = [Message("user", text="old question " + "x" * 4000), Message("assistant", text="old answer")]
    result = Agent(Recording(), order_tool(), "sys", context_budget=200).run("hello", old)
    assert seen[0] == [Message("user", text="hello")]
    assert result.messages[:2] == old


def _forever():
    call = ModelResponse(Message("assistant", tool_calls=(ToolCall("c", "lookup_order", {"order_id": "K-1001"}),)),
                         "tool_use", Usage(1000, 1000))
    return FakeModel(script=[call] * 50)


def test_token_budget_stops():
    result = Agent(_forever(), order_tool(), "sys", max_steps=50, max_total_tokens=5000).run("x")
    assert result.stopped == "token_budget" and result.steps == 3 and result.usage.total == 6000


def test_time_limit_stops():
    ticks = iter(range(0, 1000, 10))  # every clock reading is 10 seconds after the last
    result = Agent(_forever(), order_tool(), "sys", max_steps=50, max_seconds=25,
                   clock=lambda: next(ticks)).run("x")
    assert result.stopped == "time_limit" and result.steps == 2


def test_model_error_returns_safe_text():
    from kestrel.models.base import ModelError

    class Broken(FakeModel):
        def complete(self, system, messages, tools):
            raise ModelError("upstream 500")

    result = Agent(Broken(), order_tool(), "sys").run("hello")
    assert result.stopped == "model_error"
    assert result.text == "Sorry — I can't answer right now. Please try again."
    assert result.messages[-1] == Message("user", text="hello")


def test_model_unavailable_is_not_swallowed():
    import pytest
    from kestrel.models.base import ModelUnavailable

    class Down(FakeModel):
        def complete(self, system, messages, tools):
            raise ModelUnavailable("start ollama")

    with pytest.raises(ModelUnavailable):
        Agent(Down(), order_tool(), "sys").run("hello")


def test_max_steps_returns_partial_transcript():
    result = Agent(_forever(), order_tool(), "sys", max_steps=2, max_total_tokens=10**9).run("x")
    assert result.stopped == "max_steps"
    assert len(result.messages) == 5  # user, (call, result) x 2
    assert all(r.tool_call_id == "c" for m in result.messages for r in m.tool_results)
