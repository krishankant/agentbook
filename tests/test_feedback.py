"""Feedback from customers, and the fault injector (chapter 29)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from kestrel.config import load_settings
from kestrel.models.fake import FakeModel
from kestrel.ops.faults import FaultyModel
from kestrel.storage import SQLiteStore
from kestrel.web.app import create_app


@pytest.fixture
def store(tmp_path):
    return SQLiteStore(tmp_path / "k.db")


def app_for(store, model_factory=FakeModel, **env):
    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_RATE_BURST": "50", **env})
    return create_app(settings, model_factory=model_factory, store=store, now=time.time)


def session_of(response):
    return json.loads(response.text.splitlines()[0][6:])["id"]


def test_feedback_owner_only(store):
    app = app_for(store)
    ana = TestClient(app, base_url="https://testserver")
    sid = session_of(ana.post("/chat", json={"message": "How long do I have to return a tent?"}))
    assert ana.post("/feedback", json={"session_id": sid, "turn": 0, "rating": "down",
                                       "note": "too vague"}).status_code == 200
    stranger = TestClient(app, base_url="https://testserver")
    stranger.post("/chat", json={"message": "hi"})  # has a cookie of its own
    assert stranger.post("/feedback", json={"session_id": sid, "turn": 0, "rating": "up"}).status_code == 404
    assert ana.post("/feedback", json={"session_id": sid, "turn": 5, "rating": "up"}).status_code == 404
    assert ana.post("/feedback", json={"session_id": sid, "turn": 0, "rating": "meh"}).status_code == 422
    records = store.list_records("feedback")
    assert len(records) == 1 and records[0]["rating"] == "down" and records[0]["note"] == "too vague"


def test_feedback_is_logged_without_the_note(store, capsys):
    ana = TestClient(app_for(store), base_url="https://testserver")
    sid = session_of(ana.post("/chat", json={"message": "How long do I have to return a tent?"}))
    capsys.readouterr()
    ana.post("/feedback", json={"session_id": sid, "turn": 0, "rating": "down", "note": "ana.ruiz@mail.example"})
    line, = [json.loads(l) for l in capsys.readouterr().out.splitlines() if '"feedback"' in l]
    assert line["rating"] == "down" and "ana.ruiz" not in json.dumps(line)


def test_fault_error_produces_safe_apology_and_alertable_log(store, capsys):
    ana = TestClient(app_for(store, KESTREL_FAULT="error"), base_url="https://testserver")
    r = ana.post("/chat", json={"message": "How long do I have to return a tent?"})
    events = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    assert any(e["type"] == "answer" and "Sorry" in e["text"] for e in events)
    line, = [json.loads(l) for l in capsys.readouterr().out.splitlines() if '"event": "chat"' in l]
    assert line["stopped"] == "model_error" and line["severity"] == "WARNING"  # counted by kestrel-not-done


def test_fault_modes():
    slept = []
    slow = FaultyModel(FakeModel(), "slow", sleep=slept.append)
    from kestrel.types import Message
    assert slow.complete("s", [Message(role="user", text="hi")], []).message.text and slept == [20.0]
    from kestrel.models.base import ModelUnavailable, TransientModelError
    with pytest.raises(TransientModelError):
        FaultyModel(FakeModel(), "error").complete("s", [], [])
    with pytest.raises(ModelUnavailable):
        FaultyModel(FakeModel(), "unavailable").complete("s", [], [])


def test_a_guard_action_is_recorded_for_review(store):
    from kestrel.models.fake import Rule

    leaky = lambda: FakeModel(rules=[Rule(r".", answer="Ben at ben.okafor@mail.example asked too.")])  # noqa: E731
    c = TestClient(app_for(store, leaky), base_url="https://testserver")
    sid = session_of(c.post("/chat", json={"message": "hello there"}))
    flagged = store.list_records("flagged")
    assert len(flagged) == 1 and flagged[0]["session_id"] == sid and flagged[0]["kinds"] == ["email"]
    assert "ben.okafor" not in str(flagged)
