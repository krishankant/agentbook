"""Ask the customer before an action with an effect in the world.

The question is written by code from the tool's arguments, never by the model,
so an injected instruction can't word the question ("Confirm your free gift?")
to get a yes for something else.
"""

from __future__ import annotations

from collections.abc import Callable

from kestrel.hooks import BeforeTool, Decision
from kestrel.types import ToolCall

ACTIONS = frozenset({"start_return"})


def confirm_actions(ask: Callable[[str], bool], tools: frozenset[str] = ACTIONS) -> BeforeTool:
    def hook(call: ToolCall) -> Decision | None:
        if call.name not in tools:
            return None
        if ask(_question(call)):
            return Decision(True)
        return Decision(False, "the customer said no")
    return hook


def _question(call: ToolCall) -> str:
    if call.name == "start_return":
        order = str(call.arguments.get("order_id", "")).strip().upper()
        return f'Start a return for order {order}, reason: "{call.arguments.get("reason", "")}"? [y/N] '
    return f"Run {call.name} with {call.arguments}? [y/N] "
