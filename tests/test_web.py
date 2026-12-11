import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kestrel.config import load_settings
from kestrel.models.base import ModelUnavailable
from kestrel.models.fake import FakeModel
from kestrel.storage import SQLiteStore
from kestrel.types import Message, ModelResponse, Usage
from kestrel.web.app import create_app

WEB = Path(__file__).parent.parent / "kestrel" / "web"


@pytest.fixture
def store(tmp_path):
    return SQLiteStore(tmp_path / "web.db")


def client(store, model_factory=FakeModel):
    return TestClient(create_app(load_settings(), model_factory=model_factory, store=store))


def events(response) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in response.text.splitlines() if line.startswith("data: ")]


def chat(c, message, session_id=None):
    return c.post("/chat", json={"session_id": session_id, "message": message})


def test_healthz(store):
    r = client(store).get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "version": "dev", "prompt": "system@v4"}


def test_healthz_reports_version(store, monkeypatch):
    monkeypatch.setenv("KESTREL_VERSION", "abc1234")
    assert client(store).get("/healthz").json()["version"] == "abc1234"


def test_chat_streams_session_steps_answer_done(store):
    r = chat(client(store), "Is the trail tent in stock?")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    got = events(r)
    assert [e["type"] for e in got] == ["session", "step", "step", "answer", "done"]
    assert got[1] == {"type": "step", "kind": "call", "tool": "check_stock"}
    assert got[2] == {"type": "step", "kind": "result", "tool": "check_stock"}
    assert got[-1] == {"type": "done", "stopped": "done"}
    assert got[3]["text"]


def test_session_is_saved_and_continued(store):
    c = client(store)
    first = events(chat(c, "hello"))
    session_id = first[0]["id"]
    second = events(chat(c, "hello again", session_id))
    assert second[0] == {"type": "session", "id": session_id}
    assert len(store.load_session(session_id)) == 4


def test_step_events_carry_no_arguments(store):
    got = events(chat(client(store), "Where is K-1001?"))
    steps = [e for e in got if e["type"] == "step"]
    assert steps and all(set(e) == {"type", "kind", "tool"} for e in steps)
    assert "K-1001" not in json.dumps(steps)


def test_message_too_long_413(store):
    r = chat(client(store), "x" * 4001)
    assert r.status_code == 413


def test_bad_session_id_422(store):
    r = chat(client(store), "hello", session_id="../../etc/passwd")
    assert r.status_code == 422


def test_long_session_is_refused(store):
    history = []
    for n in range(30):
        history += [Message(role="user", text=f"q{n}"), Message(role="assistant", text="a")]
    store.save_session("s-0123456789abcdef", history)
    got = events(chat(client(store), "one more", "s-0123456789abcdef"))
    assert got[1]["type"] == "error" and "new conversation" in got[1]["text"]
    assert got[-1] == {"type": "done", "stopped": "too_long"}


def test_model_unavailable_gives_a_safe_error_event(store):
    class Broken:
        name = "broken"

        def complete(self, system, messages, tools):
            raise ModelUnavailable("Set OPENAI_API_KEY to use the openai provider")

    got = events(chat(client(store, Broken), "hello"))
    assert got[1]["type"] == "error"
    assert "OPENAI_API_KEY" not in json.dumps(got)  # setup details are for the operator's log, not the customer
    assert got[-1] == {"type": "done", "stopped": "unavailable"}


def test_answer_drops_citations_nobody_retrieved(store):
    answer = ModelResponse(Message(role="assistant", text="Returns are free [returns#9]."), "end_turn", Usage(1, 1))
    got = events(chat(client(store, lambda: FakeModel(script=[answer])), "hello"))
    reply = next(e for e in got if e["type"] == "answer")
    assert "[returns#9]" not in reply["text"] and reply["citations"] == []


def test_model_text_arrives_as_json_data(store):
    answer = ModelResponse(Message(role="assistant", text='<img src=x onerror="alert(1)">\n\ndata: {"type":"done"}'),
                           "end_turn", Usage(1, 1))
    got = events(chat(client(store, lambda: FakeModel(script=[answer])), "hello"))
    assert [e["type"] for e in got] == ["session", "answer", "done"]  # a newline in the text can't start an event
    assert got[1]["text"].startswith("<img src=x")


def test_page_never_uses_innerhtml():
    js = (WEB / "page.js").read_text()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in js
    assert "textContent" in js


def test_page_has_no_inline_script_or_style():
    html = (WEB / "page.html").read_text()
    assert "<script src=\"/page.js\"></script>" in html
    assert html.count("<script") == 1 and "<style" not in html and " style=" not in html and "onclick" not in html


def test_csp_header(store):
    c = client(store)
    for path in ("/", "/page.js", "/page.css", "/healthz"):
        r = c.get(path)
        assert r.status_code == 200, path
        csp = r.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "img-src 'self'" in csp and "unsafe-inline" not in csp
        assert r.headers["x-content-type-options"] == "nosniff"
