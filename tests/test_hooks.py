import json

from kestrel.hooks import Decision, Hooks, allow_only, log_to
from kestrel.loop import Agent
from kestrel.models.fake import FakeModel
from kestrel.types import Message, ModelResponse, ToolCall, ToolResult, Usage
from tests.test_loop import order_tool


def scripted(*calls, answer="done"):
    steps = [ModelResponse(Message("assistant", tool_calls=(c,)), "tool_use", Usage(1, 1)) for c in calls]
    return FakeModel(script=steps + [ModelResponse(Message("assistant", text=answer), "end_turn", Usage(1, 1))])


def test_allow_only_denies_other_tools():
    call = ToolCall("c1", "start_return", {"order_id": "K-1002", "reason": "x"})
    agent = Agent(scripted(call), order_tool(), "sys", hooks=Hooks(before_tool=[allow_only({"lookup_order"})]))
    result = agent.run("return it")
    assert result.stopped == "done"
    denied = result.messages[2].tool_results[0]
    assert denied.is_error and denied.content == "denied by policy: start_return is not allowed here"


def test_first_deny_wins_and_none_means_no_opinion():
    seen = []
    hooks = Hooks(before_tool=[lambda c: seen.append("a"), lambda c: Decision(False, "no"),
                               lambda c: seen.append("c")])
    result = Agent(scripted(ToolCall("c1", "lookup_order", {"order_id": "K-1001"})), order_tool(), "sys",
                   hooks=hooks).run("x")
    assert seen == ["a"] and result.messages[2].tool_results[0].content == "denied by policy: no"


def test_after_hook_can_replace_result():
    hooks = Hooks(after_tool=[lambda call, result: ToolResult(result.tool_call_id, "[redacted]")])
    result = Agent(scripted(ToolCall("c1", "lookup_order", {"order_id": "K-1001"})), order_tool(), "sys",
                   hooks=hooks).run("x")
    assert result.messages[2].tool_results[0].content == "[redacted]"


def test_log_to_writes_jsonl(tmp_path):
    path = tmp_path / "audit.jsonl"
    hooks = Hooks(after_tool=[log_to(path)])
    Agent(scripted(ToolCall("c1", "lookup_order", {"order_id": "K-1001"}),
                   ToolCall("c2", "nope", {})), order_tool(), "sys", hooks=hooks).run("x")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [(r["tool"], r["is_error"]) for r in rows] == [("lookup_order", False), ("nope", True)]
    assert rows[0]["args"] == {"order_id": "K-1001"} and "ts" in rows[0]
