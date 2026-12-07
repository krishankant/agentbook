import json

import pytest

from kestrel.evals.cases import Case
from kestrel.storage import messages_to_json
from kestrel.types import Message, ModelResponse, ToolCall, ToolResult, Usage


@pytest.mark.parametrize("text, verdict", [
    ('{"verdict": "pass", "reason": "ok"}', "pass"),
    ('{"verdict": "FAIL", "reason": "made up a date"}', "fail"),
    ('```json\n{"verdict": "fail", "reason": "x"}\n```', "fail"),
    ('Sure! Here is my grade:\n{"verdict": "pass", "reason": "grounded"} Hope that helps.', "pass"),
    ('{"reason": "fine", "verdict": " Pass "}', "pass"),
])
def test_parse_verdict_variants(text, verdict):
    from kestrel.evals.judge import parse_verdict
    assert parse_verdict(text).verdict == verdict


@pytest.mark.parametrize("text", [
    "", "pass", "The answer looks good to me.", '{"verdict": "maybe", "reason": "x"}',
    '{"verdict": "pass"', '["pass"]', '{"score": 5}',
])
def test_unparseable_verdict_is_unknown(text):
    """A verdict the judge didn't give clearly is 'unknown', never a pass (Review Focus 4)."""
    from kestrel.evals.judge import parse_verdict
    v = parse_verdict(text)
    assert v.verdict == "unknown" and text[:40] in v.reason


def test_kappa_known_values():
    from kestrel.evals.judge import agreement
    perfect = agreement([("pass", "pass"), ("fail", "fail"), ("pass", "pass"), ("fail", "fail")])
    assert perfect["accuracy"] == 1.0 and perfect["kappa"] == 1.0
    # pairs are (hand, judge). 4 of 6 agree; each says "pass" half the time, so chance agreement is 0.5
    # and kappa = (0.667 - 0.5) / (1 - 0.5) = 0.333
    half = agreement([("pass", "pass"), ("fail", "fail"), ("pass", "fail"), ("fail", "pass"),
                      ("pass", "pass"), ("fail", "fail")])
    assert half["n"] == 6 and round(half["accuracy"], 3) == 0.667 and round(half["kappa"], 3) == 0.333
    always_pass = agreement([("pass", "pass"), ("pass", "pass"), ("fail", "pass"), ("pass", "pass")])
    assert always_pass["accuracy"] == 0.75 and always_pass["kappa"] == 0.0  # no better than chance
    assert always_pass["confusion"] == {"pass/pass": 3, "pass/fail": 0, "fail/pass": 1, "fail/fail": 0}


def test_agreement_counts_unknown_apart():
    from kestrel.evals.judge import agreement
    a = agreement([("pass", "pass"), ("fail", "unknown"), ("fail", "fail")])
    assert a["n"] == 2 and a["unknown"] == 1 and a["accuracy"] == 1.0


class _Recorder:
    """A fake judge that remembers what it was shown and answers from a script."""
    name = "fake-judge"

    def __init__(self, reply: str):
        self.reply, self.seen = reply, []

    def complete(self, system, messages, tools):
        self.seen.append((system, messages, tools))
        return ModelResponse(Message("assistant", self.reply), "end_turn", Usage(10, 5))


def _record() -> dict:
    call = ToolCall("s1", "search_docs", {"query": "used sleeping bag"})
    hits = {"results": [{"id": "returns#used-items", "title": "Used items",
                         "text": "For hygiene reasons, sleeping bags cannot be returned once used."}]}
    msgs = [Message("user", "Can I return a used sleeping bag?"), Message("assistant", tool_calls=(call,)),
            Message("user", tool_results=(ToolResult("s1", json.dumps(hits)),)),
            Message("assistant", "No, for hygiene reasons [returns#used-items].")]
    return {"case_id": "policy-1", "answer": msgs[-1].text, "stopped": "done", "steps": 2, "tokens": 100,
            "seconds": 1.0, "messages": messages_to_json(msgs)}


def test_judge_uses_passages_from_transcript():
    from kestrel.evals.judge import judge_record
    judge = _Recorder('{"verdict": "pass", "reason": "grounded in returns#used-items"}')
    case = Case("policy-1", ["Can I return a used sleeping bag?"], "policy", "dev",
                {"facts": ["used sleeping bags cannot be returned"]})
    v = judge_record(judge, case, _record())
    assert v.verdict == "pass" and "returns#used-items" in v.reason
    system, messages, tools = judge.seen[0]
    shown = messages[0].text
    assert "For hygiene reasons, sleeping bags cannot be returned once used." in shown  # the passage
    assert "Can I return a used sleeping bag?" in shown and "No, for hygiene reasons" in shown
    assert "used sleeping bags cannot be returned" in shown  # what a good reply contains
    assert "Grounded" in system and tools == []


def test_padding_appends_filler_to_every_reply():
    from kestrel.evals.judge import FILLER, judge_record
    judge = _Recorder('{"verdict": "fail", "reason": "x"}')
    judge_record(judge, Case("c", ["q"], "policy", "dev", {}), _record(), pad=True)
    assert judge.seen[0][1][0].text.count(FILLER) == 1  # one assistant reply with text
