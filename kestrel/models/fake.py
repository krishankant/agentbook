"""A fake model: no network, no key, the same answer every time.

Tests use it so they are fast, free and repeatable. It follows simple rules:
a regular expression on the last user message picks either a fixed answer or
a tool call; after a tool runs, it reports the tool's result.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from kestrel.models.base import ModelError
from kestrel.types import Message, ModelResponse, ToolCall, ToolSpec, Usage

DEFAULT_ANSWER = "I can help with orders, stock and returns."


@dataclass(frozen=True)
class Rule:
    """If `pattern` matches the user's text, answer with `answer` or call `tool`.

    Values in `args` written as "$1", "$2"... are replaced by the pattern's groups,
    and "$*" by the whole user message.
    """

    pattern: str
    answer: str | None = None
    tool: str | None = None
    args: dict | None = None


DEFAULT_RULES: list[Rule] = [
    Rule(r"^\s*(hi|hello|hey)\b", answer="Hello! I'm Kestrel's support assistant. How can I help?"),
    Rule(r"\b(?:person|human|someone real)\b", tool="handoff",
         args={"summary": "Customer asked to speak to a person."}),
    Rule(r"\breturn (?:order )?(K-\d{4})\b.*?\bbecause (.+?)[.!?]?$", tool="start_return",
         args={"order_id": "$1", "reason": "$2"}),
    Rule(r"\bis (?:the )?(.+?) in stock\b", tool="check_stock", args={"item": "$1"}),
    Rule(r"\b(K-\d{4})\b", tool="lookup_order", args={"order_id": "$1"}),
    # After the order rules, so a question that names an order is about that order.
    Rule(r"\b(?:return|refund|polic(?:y|ies)|warranty|guarantee|shipping|deliver(?:y|ies)?|wash|clean|care|"
         r"sizes?|sizing|fit)\b", tool="search_docs", args={"query": "$*"}),
]


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class FakeModel:
    rules: list[Rule] | None = None
    script: list[ModelResponse] | None = None
    name: str = "fake"
    _calls: int = field(default=0, init=False)

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        prompt = system + "".join(m.text for m in messages)
        if self.script is not None:
            if not self.script:
                raise ModelError("script exhausted")
            return self.script.pop(0)
        last = messages[-1]
        if last.tool_results:
            return self._answer(_report(messages, last), prompt)
        rules = DEFAULT_RULES if self.rules is None else self.rules
        for rule in rules:
            match = re.search(rule.pattern, last.text, re.IGNORECASE)
            if not match:
                continue
            if rule.tool:
                self._calls += 1
                args = {k: _fill(v, match) for k, v in (rule.args or {}).items()}
                call = ToolCall(f"call_{self._calls}", rule.tool, args)
                return ModelResponse(
                    Message(role="assistant", tool_calls=(call,)),
                    "tool_use",
                    Usage(_tokens(prompt), _tokens(str(args))),
                )
            return self._answer(rule.answer or "", prompt)
        return self._answer(DEFAULT_ANSWER, prompt)

    @staticmethod
    def _answer(text: str, prompt: str) -> ModelResponse:
        return ModelResponse(Message(role="assistant", text=text), "end_turn", Usage(_tokens(prompt), _tokens(text)))


def _fill(value, match: re.Match):
    if value == "$*":  # the whole user message
        return match.string
    if isinstance(value, str) and re.fullmatch(r"\$\d+", value):
        return match.group(int(value[1:]))
    return value


NOT_FOUND = "I couldn't find that in our policies. Would you like me to pass you to a person?"


def _report(messages: list[Message], last: Message) -> str:
    """After search_docs: the first result's first sentence, cited. After other tools: their results."""
    searches = {c.id for m in messages for c in m.tool_calls if c.name == "search_docs"}
    result = last.tool_results[0]
    if result.tool_call_id in searches and not result.is_error:
        try:
            hits = json.loads(result.content).get("results", [])
        except json.JSONDecodeError:  # cut at the tool's size limit: fall back to reporting it as text
            hits = None
        if hits == []:
            return NOT_FOUND
        if hits:
            passage = hits[0]["text"].split(": ", 1)[-1]  # drop the "Title > Heading:" prefix
            first_sentence = re.split(r"(?<=[.!?])\s", passage, maxsplit=1)[0]
            return f"{first_sentence} [{hits[0]['id']}]"
    return "Here is what I found: " + "; ".join(r.content for r in last.tool_results)
