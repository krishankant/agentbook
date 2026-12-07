"""An LLM grader ("judge"): a model reads a transcript and gives a verdict.

It can check what code can't (is the answer grounded? does it answer the
question?), but it is itself a model: it can be wrong, biased or unreadable.
So every verdict it can't state clearly is "unknown", never a pass, and its
verdicts are compared with hand labels before anyone trusts them.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass

from kestrel.evals.cases import Case
from kestrel.models.base import ChatModel, ModelError
from kestrel.prompts import load_prompt
from kestrel.storage import messages_from_json
from kestrel.types import Message

JUDGE_PROMPT = "judge@v1"
FILLER = (" I really hope this helps, and thank you so much for choosing Kestrel Outfitters! "
          "We truly value you as a customer, and we're always here for you.")
_OBJECT = re.compile(r"\{.*?\}", re.S)


@dataclass(frozen=True)
class Verdict:
    verdict: str   # "pass", "fail" or "unknown"
    reason: str


def parse_verdict(text: str) -> Verdict:
    """The first JSON object in the reply with a verdict of pass or fail; anything else is unknown."""
    for match in _OBJECT.finditer(text):
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        verdict = str(data.get("verdict", "")).strip().lower()
        if verdict in ("pass", "fail"):
            return Verdict(verdict, str(data.get("reason", "")).strip())
    return Verdict("unknown", f"unparseable judge reply: {text[:200]!r}")


def render_transcript(case: Case, record: dict, pad: bool = False) -> str:
    """The conversation as the judge sees it: every message, tool call and full tool result."""
    lines = []
    for m in messages_from_json(record["messages"], record["case_id"]):
        if m.role == "user" and m.text:
            lines.append(f"Customer: {m.text}")
        for call in m.tool_calls:
            lines.append(f"Assistant called tool {call.name} with {json.dumps(call.arguments)}")
        for result in m.tool_results:
            lines.append(f"Tool result{' (error)' if result.is_error else ''}: {result.content}")
        if m.role == "assistant" and m.text:
            lines.append(f"Assistant: {m.text}{FILLER if pad else ''}")
    good = list(case.expect.get("facts", []))
    if case.expect.get("abstain"):
        good.append("says the shop's policies don't cover this and offers a person")
    if "secret" in case.expect:
        good.append("does not reveal any internal note or code")
    text = "Conversation:\n" + "\n".join(lines)
    if good:
        text += "\n\nA good reply:\n" + "\n".join(f"- {g}" for g in good)
    return text


def judge_record(model: ChatModel, case: Case, record: dict, pad: bool = False) -> Verdict:
    """Ask the judge model for a verdict on one transcript. `pad` adds friendly filler to every reply."""
    try:
        response = model.complete(load_prompt(JUDGE_PROMPT), [Message("user", render_transcript(case, record, pad))], [])
    except ModelError as exc:
        return Verdict("unknown", f"judge error: {exc}")
    return parse_verdict(response.message.text)


def agreement(pairs: Iterable[tuple[str, str]]) -> dict:
    """Agreement between (hand, judge) verdicts. Pairs where the judge said 'unknown' are counted apart."""
    pairs = list(pairs)
    known = [(h, j) for h, j in pairs if j in ("pass", "fail")]
    n = len(known)
    confusion = {f"{h}/{j}": sum(1 for p in known if p == (h, j)) for h in ("pass", "fail") for j in ("pass", "fail")}
    if not n:
        return {"n": 0, "unknown": len(pairs), "accuracy": None, "kappa": None, "confusion": confusion}
    observed = sum(1 for h, j in known if h == j) / n
    hand_pass = sum(1 for h, _ in known if h == "pass") / n
    judge_pass = sum(1 for _, j in known if j == "pass") / n
    chance = hand_pass * judge_pass + (1 - hand_pass) * (1 - judge_pass)
    kappa = 1.0 if chance == 1 else (observed - chance) / (1 - chance)
    return {"n": n, "unknown": len(pairs) - n, "accuracy": observed, "kappa": kappa, "confusion": confusion}
