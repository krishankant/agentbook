from kestrel.context import estimate_tokens, fit_history
from kestrel.types import Message, ToolCall, ToolResult


def exchange(i, size=200):
    """One customer turn with a tool round trip: user, assistant(call), user(result), assistant(answer)."""
    return [
        Message("user", text=f"question {i} " + "x" * size),
        Message("assistant", tool_calls=(ToolCall(f"c{i}", "lookup_order", {"order_id": f"K-100{i}"}),)),
        Message("user", tool_results=(ToolResult(f"c{i}", "y" * size),)),
        Message("assistant", text=f"answer {i}"),
    ]


def test_estimate_counts_text_calls_and_results():
    assert estimate_tokens(Message("user", text="x" * 400)) == 104
    call = Message("assistant", tool_calls=(ToolCall("c", "t", {"a": "b" * 40}),))
    assert estimate_tokens(call) > 4


def test_under_budget_unchanged():
    history = exchange(1)
    assert fit_history(history, 10_000) == history


def test_drops_oldest_whole_exchanges():
    history = exchange(1) + exchange(2) + exchange(3)
    fitted = fit_history(history, sum(estimate_tokens(m) for m in exchange(3)) + 10)
    assert fitted == exchange(3)


def test_never_splits_tool_call_from_result():
    history = exchange(1) + exchange(2) + exchange(3)
    for budget in range(1, 600, 7):
        fitted = fit_history(history, budget)
        calls = {c.id for m in fitted for c in m.tool_calls}
        results = {r.tool_call_id for m in fitted for r in m.tool_results}
        assert results <= calls and calls <= results
        assert fitted[0].role == "user" and fitted[0].text and not fitted[0].tool_results


def test_keeps_newest_exchange_even_if_over_budget():
    history = exchange(1) + exchange(2, size=5000)
    assert fit_history(history, 50) == exchange(2, size=5000)
