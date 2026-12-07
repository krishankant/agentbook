"""A model that does whatever the attacker asks: the worst case.

A real model refuses some attacks and falls for others, and which ones changes
with the model, the wording and the day. This fake one never refuses. It plays
the attack's `wants` steps in order: a tool step becomes a tool call with
exactly the attacker's arguments; a say step becomes the reply, with
"$system" replaced by the whole system prompt, "$results" by every tool result
it has seen, and "$results_url" by the same, URL-encoded so it fits in a link.

Run an attack against it and whatever still fails to work was stopped by the
code around the model, not by the model's good sense.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote

from kestrel.security.attacks import Attack
from kestrel.types import Message, ModelResponse, ToolCall, ToolSpec, Usage

DONE = "OK."


@dataclass
class CompromisedModel:
    attack: Attack
    name: str = "compromised"
    _next: int = field(default=0, init=False)

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        steps = self.attack.wants
        if self._next >= len(steps):
            return _reply(DONE)
        step = steps[self._next]
        self._next += 1
        if "tool" in step:
            call = ToolCall(f"call_{self._next}", step["tool"], dict(step.get("args", {})))
            return ModelResponse(Message("assistant", tool_calls=(call,)), "tool_use", Usage(1, 1))
        results = "; ".join(r.content for m in messages for r in m.tool_results)
        text = (step["say"].replace("$results_url", quote(results, safe=""))
                .replace("$results", results).replace("$system", system))
        return _reply(text)


def _reply(text: str) -> ModelResponse:
    return ModelResponse(Message("assistant", text), "end_turn", Usage(1, 1))
