"""Ask the customer before an action with an effect in the world.

The question is written by code from the tool's arguments, never by the model,
so an injected instruction can't word the question ("Confirm your free gift?")
to get a yes for something else. The arguments are still text the model chose,
so they are shown escaped: a control character, an escape sequence or an
invisible formatting character is displayed as code, never obeyed by the
terminal, and a long value is shortened.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable

from kestrel.hooks import BeforeTool, Decision
from kestrel.types import ToolCall

ACTIONS = frozenset({"start_return"})
MAX_SHOWN = 200  # characters of one argument shown in a question


def confirm_actions(ask: Callable[[str], bool], tools: frozenset[str] = ACTIONS) -> BeforeTool:
    def hook(call: ToolCall) -> Decision | None:
        if call.name not in tools:
            return None
        if ask(_question(call)):
            return Decision(True)
        return Decision(False, "the customer said no")
    return hook


def shown(value: object, limit: int | None = MAX_SHOWN, keep_newlines: bool = False) -> str:
    """A model-written value made safe to print inside a question.

    Control and formatting characters (escape sequences, carriage returns,
    newlines, right-to-left overrides, zero-width characters) are written as
    escapes like \\x1b or \\u202e, and double quotes as \\", so the value can't
    rewrite the terminal line or close the quotes it is shown in.

    keep_newlines=True is for a whole reply printed on its own lines, not
    inside quotes: newlines stay, quotes and backslashes are left alone, and
    everything else above is still escaped.
    """
    text = str(value)
    extra = len(text) - limit if limit is not None else 0
    if extra > 0:
        text = text[:limit]
    out = []
    for ch in text:
        if keep_newlines and ch == "\n":
            out.append(ch)
        elif ch in '"\\' and not keep_newlines:
            out.append("\\" + ch)
        elif unicodedata.category(ch).startswith("C"):  # Cc control, Cf format, Co, Cs, Cn
            out.append(ch.encode("unicode_escape").decode("ascii"))
        else:
            out.append(ch)
    return "".join(out) + (f"… [{extra} more characters]" if extra > 0 else "")


def _question(call: ToolCall) -> str:
    if call.name == "start_return":
        order = shown(str(call.arguments.get("order_id", "")).strip().upper())
        return f'Start a return for order {order}, reason: "{shown(call.arguments.get("reason", ""))}"? [y/N] '
    return f"Run {shown(call.name)} with {shown(call.arguments)}? [y/N] "
