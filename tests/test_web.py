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


ANA = "ana.ruiz@mail.example"
BEN = "ben.okafor@mail.example"


class Outbox:
    def __init__(self):
        self.sent = {}

    def __call__(self, email, code):
        self.sent[email] = code


def client(store, model_factory=FakeModel, outbox=None, now=None):
    import time

    app = create_app(load_settings(), model_factory=model_factory, store=store,
                     outbox=outbox or Outbox(), now=now or time.time)
    return TestClient(app, base_url="https://testserver")  # https: the sign-in cookie is Secure


def signed_in(store, email, model_factory=FakeModel, now=None):
    outbox = Outbox()
    c = client(store, model_factory, outbox, now)
    assert c.post("/auth/start", json={"email": email}).status_code == 200
    r = c.post("/auth/verify", json={"email": email, "code": outbox.sent[email]})
    assert r.status_code == 200 and r.json() == {"email": email}
    return c


def events(response) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in response.text.splitlines() if line.startswith("data: ")]


def chat(c, message, session_id=None):
    return c.post("/chat", json={"session_id": session_id, "message": message})


def test_healthz(store):
    r = client(store).get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "version": "dev", "prompt": "system@v4", "model": "fake"}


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
    c = signed_in(store, ANA)
    first = events(chat(c, "hello"))
    session_id = first[0]["id"]
    second = events(chat(c, "hello again", session_id))
    assert second[0] == {"type": "session", "id": session_id}
    assert len(store.load_session(ANA, session_id)) == 4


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
    store.save_session(ANA, "s-0123456789abcdef", history)
    got = events(chat(signed_in(store, ANA), "one more", "s-0123456789abcdef"))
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


# --- signing in (chapter 23) ---

def test_unknown_email_looks_like_known(store):
    outbox = Outbox()
    c = client(store, outbox=outbox)
    known = c.post("/auth/start", json={"email": ANA})
    unknown = c.post("/auth/start", json={"email": "nobody@mail.example"})
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json()
    assert list(outbox.sent) == [ANA]


def test_wrong_code_is_401(store):
    c = client(store)
    c.post("/auth/start", json={"email": ANA})
    r = c.post("/auth/verify", json={"email": ANA, "code": "not-it"})
    assert r.status_code == 401 and "kestrel_id" not in r.cookies


def test_me_after_sign_in_and_out(store):
    c = signed_in(store, ANA)
    assert c.get("/me").json() == {"email": ANA}
    assert c.post("/auth/logout").status_code == 200
    assert c.get("/me").json() == {"email": None}


def test_tampered_cookie_is_401(store):
    c = signed_in(store, ANA)
    payload, mac = c.cookies["kestrel_id"].split(".")
    forged = __import__("kestrel.web.auth", fromlist=["sign"]).sign(BEN, b"x" * 32, now=0).split(".")[0]
    c.cookies.set("kestrel_id", f"{forged}.{mac}", domain="testserver.local")
    r = chat(c, "where is K-1002?")
    assert r.status_code == 401
    assert "K-1002" not in r.text


def test_expired_cookie_is_401(store):
    clock = [1_000_000.0]
    c = signed_in(store, ANA, now=lambda: clock[0])
    clock[0] += 8 * 24 * 3600
    assert chat(c, "hello").status_code == 401


def test_signed_in_customer_sees_own_order(store):
    got = events(chat(signed_in(store, ANA), "Where is K-1001?"))
    assert "delivered" in next(e for e in got if e["type"] == "answer")["text"]


def test_anonymous_visitor_gets_own_identity(store):
    a, b = client(store), client(store)
    session_id = events(chat(a, "hello"))[0]["id"]
    assert a.cookies.get("kestrel_id")
    assert b.get("/history", params={"session_id": session_id}).json() == {"messages": []}
    assert len(a.get("/history", params={"session_id": session_id}).json()["messages"]) == 2


# --- P4: someone else's session id (chapter 23) ---

def test_foreign_session_is_empty_web(store):
    ana = signed_in(store, ANA)
    session_id = events(chat(ana, "Where is K-1001?"))[0]["id"]
    ben = signed_in(store, BEN)
    got = events(chat(ben, "what did I just ask?", session_id))
    assert got[0] == {"type": "session", "id": session_id}
    assert len(store.load_session(BEN, session_id)) == 2       # Ben's own, new conversation
    assert len(store.load_session(ANA, session_id)) == 4       # Ana's untouched
    assert "K-1001" not in json.dumps(got)


def test_foreign_session_is_empty_history(store):
    ana = signed_in(store, ANA)
    session_id = events(chat(ana, "Where is K-1001?"))[0]["id"]
    ben = signed_in(store, BEN)
    mine = ana.get("/history", params={"session_id": session_id})
    theirs = ben.get("/history", params={"session_id": session_id})
    assert mine.status_code == theirs.status_code == 200
    assert mine.json()["messages"][0] == {"role": "user", "text": "Where is K-1001?"}
    assert theirs.json() == {"messages": []}


def test_history_bad_session_id_422(store):
    assert client(store).get("/history", params={"session_id": "nope"}).status_code == 422


# --- returns wait for the customer's yes (chapter 23, backlog B-T3) ---

def _returns(store):
    import sqlite3

    with sqlite3.connect(store.path) as db:
        return db.execute("select order_id from returns").fetchall()


def test_eligible_return_asks_first(store):
    got = events(chat(signed_in(store, ANA), "Please return K-1001 because it is too small."))
    ask = next(e for e in got if e["type"] == "confirm")
    assert ask["action_id"].startswith("A-") and "K-1001" in ask["question"]
    assert _returns(store) == []  # nothing has happened yet


def test_confirm_twice_starts_one_return(store):
    c = signed_in(store, ANA)
    got = events(chat(c, "Please return K-1001 because it is too small."))
    action = next(e for e in got if e["type"] == "confirm")["action_id"]
    first = c.post(f"/actions/{action}/confirm")
    second = c.post(f"/actions/{action}/confirm")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() and "R-0001" in first.json()["text"]
    assert _returns(store) == [("K-1001",)]


def test_confirm_by_other_customer_404(store):
    ana = signed_in(store, ANA)
    got = events(chat(ana, "Please return K-1001 because it is too small."))
    action = next(e for e in got if e["type"] == "confirm")["action_id"]
    assert signed_in(store, BEN).post(f"/actions/{action}/confirm").status_code == 404
    assert client(store).post(f"/actions/{action}/confirm").status_code == 404
    assert _returns(store) == []


def test_cancel_then_confirm_does_nothing(store):
    c = signed_in(store, ANA)
    got = events(chat(c, "Please return K-1001 because it is too small."))
    action = next(e for e in got if e["type"] == "confirm")["action_id"]
    assert c.post(f"/actions/{action}/cancel").json()["status"] == "cancelled"
    assert c.post(f"/actions/{action}/confirm").json()["status"] == "cancelled"
    assert _returns(store) == []


def test_ineligible_return_never_asks(store):
    """K-1005 was delivered on 2026-09-02, outside the 30 days: the customer is told why, never asked."""
    got = events(chat(signed_in(store, ANA), "Please return K-1005 because it is too small."))
    assert not [e for e in got if e["type"] == "confirm"]
    assert "30 days" in next(e for e in got if e["type"] == "answer")["text"]


def test_confirmed_return_is_in_the_conversation(store):
    c = signed_in(store, ANA)
    got = events(chat(c, "Please return K-1001 because it is too small."))
    session_id, action = got[0]["id"], next(e for e in got if e["type"] == "confirm")["action_id"]
    c.post(f"/actions/{action}/confirm")
    assert "R-0001" in c.get("/history", params={"session_id": session_id}).json()["messages"][-1]["text"]


def test_service_uses_the_store_the_settings_name(monkeypatch):
    import kestrel.web.app as web_app
    from tests.fakes.firestore import FakeClient, fake_transactional
    from kestrel.storage_firestore import FirestoreStore

    fs = FirestoreStore(FakeClient(), transactional=fake_transactional)
    seen = []
    monkeypatch.setattr(web_app, "open_store", lambda s: seen.append(s.store) or fs)
    settings = load_settings({"KESTREL_STORE": "firestore", "KESTREL_DEV": "1"})
    c = TestClient(create_app(settings, model_factory=FakeModel), base_url="https://testserver")
    got = events(chat(c, "Do you sell a winter sleeping bag?"))
    sid = next(e for e in got if e["type"] == "session")["id"]
    assert seen == ["firestore"] and any(k[0] == "sessions" and k[1].endswith(sid) for k in fs.client.docs)


def test_health_path_cloud_run_can_reach(store):
    # Cloud Run's front end answers paths ending in "z" itself (a 404 from Google): /healthz never arrives.
    r = client(store).get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def limited_client(store, **env):
    settings = load_settings({"KESTREL_DEV": "1", **env})
    return TestClient(create_app(settings, model_factory=FakeModel, store=store), base_url="https://testserver")


def test_429_has_retry_after(store):
    c = limited_client(store, KESTREL_RATE_PER_MIN="6", KESTREL_RATE_BURST="2")
    codes = [chat(c, "Do you sell a winter sleeping bag?").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    r = chat(c, "Do you sell a winter sleeping bag?")
    assert r.status_code == 429 and 1 <= int(r.headers["Retry-After"]) <= 10


def test_anonymous_visitors_share_their_address_limit(store):
    # a new anonymous cookie costs nothing to get, so anonymous visitors are limited by address
    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_RATE_BURST": "1"})
    app = create_app(settings, model_factory=FakeModel, store=store)
    first = TestClient(app, base_url="https://testserver")
    second = TestClient(app, base_url="https://testserver")  # no cookies: a "new visitor"
    assert chat(first, "hi").status_code == 200
    assert chat(second, "hi").status_code == 429


def test_spend_shared_across_two_app_instances(store):
    env = {"KESTREL_DEV": "1", "KESTREL_PRICE_IN": "1000", "KESTREL_PRICE_OUT": "1000",
           "KESTREL_DAILY_CAP_USD": "0.01", "KESTREL_RATE_BURST": "100"}
    one = TestClient(create_app(load_settings(env), model_factory=FakeModel, store=store), base_url="https://testserver")
    two = TestClient(create_app(load_settings(env), model_factory=FakeModel, store=store), base_url="https://testserver")
    assert any(e["type"] == "answer" for e in events(chat(one, "Do you sell a winter sleeping bag?")))
    got = events(chat(two, "Do you sell a winter sleeping bag?"))
    assert got[-1] == {"type": "done", "stopped": "budget"}
    assert any(e["type"] == "error" and "today" in e["text"] for e in got)


def test_sign_in_endpoints_are_rate_limited_by_address(store):
    # Final review: unlimited /auth/start and /auth/verify let one address guess codes as fast as it liked.
    c = limited_client(store, KESTREL_RATE_PER_MIN="6", KESTREL_RATE_BURST="2")
    start = [c.post("/auth/start", json={"email": "ana.ruiz@mail.example"}).status_code for _ in range(2)]
    verify = c.post("/auth/verify", json={"email": "ana.ruiz@mail.example", "code": "000000"})
    assert start == [200, 200] and verify.status_code == 429 and "Retry-After" in verify.headers
    assert chat(c, "Do you sell a winter sleeping bag?").status_code == 200  # chat has its own budget
