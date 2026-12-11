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


class PendingActions:
    """Approval over the web (chapter 23, backlog B-T3).

    A web page can't stop the agent mid-run to ask "are you sure?", so the
    action waits instead. When the model asks to start a return:

    1. the returns policy is checked first: if the return isn't allowed, the
       tool runs, fails with the reason, and the customer is never asked a
       question whose yes would fail anyway;
    2. if it is allowed, the call is saved as a pending action with its owner,
       the tool call is denied with "awaiting the customer's confirmation",
       and the page is shown a question written by code;
    3. a separate request, from the same signed-in customer, confirms it: the
       tool runs once. Confirming again returns the first result.
    """

    def __init__(self, store, shop, new_id: Callable[[], str] | None = None) -> None:
        import secrets

        self.store = store
        self.shop = shop
        self.new_id = new_id or (lambda: "A-" + secrets.token_hex(6))

    def hook(self, owner: str, customer: str | None, session_id: str,
             emit: Callable[[dict], None]) -> BeforeTool:
        from kestrel.tools import return_eligibility

        def hook(call: ToolCall) -> Decision | None:
            if call.name not in ACTIONS:
                return None
            order_id = str(call.arguments.get("order_id", ""))
            if return_eligibility(self.shop, self.shop.order(order_id), customer):
                return None  # let the tool refuse, with its reason
            action_id = self.new_id()
            self.store.put_record("actions", action_id, {
                "owner": owner, "customer": customer, "session_id": session_id, "status": "pending",
                "call": {"id": call.id, "name": call.name, "arguments": call.arguments}, "text": ""})
            emit({"type": "confirm", "action_id": action_id, "question": _question(call).removesuffix(" [y/N] ")})
            return Decision(False, f"awaiting the customer's confirmation (action {action_id}); "
                                   "tell them to press Confirm or Cancel")
        return hook

    def confirm(self, action_id: str, owner: str) -> dict | None:
        """Run the action once. None if there's no such action for this owner."""
        from kestrel.tools import store_tools

        record, claimed = self._claim(action_id, owner, "running", "")
        if not claimed:
            return record
        c = record["call"]
        tools = store_tools(self.shop, self.store, record["session_id"], record["customer"])
        result = tools.run(ToolCall(c["id"], c["name"], c["arguments"]))
        return self._finish(action_id, record, "done", _outcome(c["arguments"], result))

    def cancel(self, action_id: str, owner: str) -> dict | None:
        text = "Okay, I haven't started the return."
        record, claimed = self._claim(action_id, owner, "cancelled", text)
        return self._finish(action_id, record, "cancelled", text) if claimed else record

    def _claim(self, action_id: str, owner: str, status: str, text: str) -> tuple[dict | None, bool]:
        """Move a pending action to `status` in one atomic step, so only one request, on any server, wins.

        Returns (the record before, True) to the winner. Everyone else gets (what to show, False):
        None for someone else's or a missing action, else its current status and text.
        """
        def change(record: dict | None) -> dict | None:
            if record is None or record["owner"] != owner or record["status"] != "pending":
                return record  # unchanged
            return {**record, "status": status, "text": text}

        before, _ = self.store.update_record("actions", action_id, change)
        if before is None or before["owner"] != owner:
            return None, False
        if before["status"] != "pending":
            return {"status": before["status"], "text": before["text"] or "Still working on it."}, False
        return before, True

    def _finish(self, action_id: str, record: dict, status: str, text: str) -> dict:
        from kestrel.types import Message

        self.store.put_record("actions", action_id, {**record, "status": status, "text": text})
        # The outcome goes into the conversation, so the agent knows it on the next turn.
        history = self.store.load_session(record["owner"], record["session_id"])
        self.store.save_session(record["owner"], record["session_id"],
                                [*history, Message(role="assistant", text=text)])
        return {"status": status, "text": text}


def _outcome(arguments: dict, result) -> str:
    import json

    order = str(arguments.get("order_id", "")).strip().upper()
    if result.is_error:
        return f"I couldn't start the return for {order}: {result.content}"
    return_id = json.loads(result.content).get("return_id", "")
    return f"Return {return_id} started for order {order}. We'll email you a prepaid label."
