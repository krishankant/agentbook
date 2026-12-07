import json

from kestrel.cli import build_agent
from kestrel.evals.cases import Case
from kestrel.evals.runner import load_run, run_suite
from kestrel.models.fake import FakeModel


def test_run_suite_writes_transcripts(tmp_path):
    cases = [Case("o1", ["where is order K-1003?"], "order", "dev", {}),
             Case("m1", ["hello", "is the Ridge 2 tent in stock?"], "stock", "dev", {})]
    records = run_suite(cases, lambda case: build_agent(FakeModel(), customer=case.customer), "t", folder=tmp_path, config={"provider": "fake"})
    assert [r["case_id"] for r in records] == ["o1", "m1"]
    assert records[1]["answer"].startswith("Here is what I found:") and records[1]["stopped"] == "done"
    saved = load_run("t", folder=tmp_path)
    assert saved == records and saved[0]["config"] == {"provider": "fake"}
    msgs = json.loads(saved[1]["messages"])["messages"]
    assert [m["role"] for m in msgs][:2] == ["user", "assistant"] and len(msgs) == 6  # turn 1: user, answer; turn 2: user, tool call, result, answer
