"""Traces and structured logs (chapter 27): what they record, and what they never record."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kestrel.config import load_settings
from kestrel.models.fake import FakeModel
from kestrel.storage import SQLiteStore
from kestrel.telemetry import ALLOWED_FIELDS, exporters, log_event, setup_telemetry
from kestrel.web.app import create_app

ANA = "ana.ruiz@mail.example"


class Outbox:
    def __init__(self):
        self.sent = {}

    def __call__(self, email, code):
        self.sent[email] = code


@pytest.fixture
def traced(tmp_path):
    exporter = InMemorySpanExporter()
    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_GCP_PROJECT": "demo-proj"})
    tracer = setup_telemetry(settings, exporter=exporter)
    outbox = Outbox()
    app = create_app(settings, model_factory=FakeModel, store=SQLiteStore(tmp_path / "k.db"),
                     outbox=outbox, now=time.time, tracer=tracer)
    c = TestClient(app, base_url="https://testserver")
    return c, exporter, outbox


def ask(c, text):
    r = c.post("/chat", json={"session_id": None, "message": text})
    assert r.status_code == 200
    return r


def sign_in(c, outbox, email):
    c.post("/auth/start", json={"email": email})
    assert c.post("/auth/verify", json={"email": email, "code": outbox.sent[email]}).status_code == 200


def test_spans_nested_with_genai_attributes(traced):
    c, exporter, _ = traced
    ask(c, "How long do I have to return a tent?")
    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert {"http /chat", "agent.run", "chat fake", "execute_tool search_docs"} <= set(spans)
    root, run = spans["http /chat"], spans["agent.run"]
    assert run.parent.span_id == root.context.span_id
    assert spans["chat fake"].parent.span_id == run.context.span_id
    assert spans["execute_tool search_docs"].parent.span_id == run.context.span_id
    model = spans["chat fake"].attributes
    assert model["gen_ai.operation.name"] == "chat" and model["gen_ai.request.model"] == "fake"
    assert model["gen_ai.usage.input_tokens"] > 0 and model["gen_ai.usage.output_tokens"] > 0
    assert spans["execute_tool search_docs"].attributes["gen_ai.tool.name"] == "search_docs"
    assert len({s.context.trace_id for s in exporter.get_finished_spans()}) == 1  # one request, one trace


def test_no_pii_in_spans_or_logs(traced, capsys):
    c, exporter, outbox = traced
    sign_in(c, outbox, ANA)
    capsys.readouterr()
    question = "Where is my order K-1001?"
    ask(c, question)
    spans = exporter.get_finished_spans()
    assert any(s.name == "execute_tool lookup_order" for s in spans)
    recorded = json.dumps([{k: str(v) for k, v in s.attributes.items()} for s in spans] +
                          [[e.name, dict(e.attributes or {})] for s in spans for e in s.events], default=str)
    recorded += capsys.readouterr().out
    for secret in ("ana.ruiz", "mail.example", "K-1001", question, "tent"):
        assert secret not in recorded, secret


def test_log_line_carries_trace_field(traced, capsys):
    c, exporter, _ = traced
    capsys.readouterr()
    ask(c, "How long do I have to return a tent?")
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]
    chat_line, = [l for l in lines if l.get("event") == "chat"]
    trace_id = format(exporter.get_finished_spans()[0].context.trace_id, "032x")
    assert chat_line["logging.googleapis.com/trace"] == f"projects/demo-proj/traces/{trace_id}"
    assert chat_line["severity"] == "INFO" and chat_line["stopped"] == "done"
    assert {"steps", "tokens_in", "tokens_out", "cost_usd", "latency_ms", "session_hash"} <= set(chat_line)


def test_log_event_keeps_only_allowed_fields(capsys):
    log_event("chat", stopped="done", message="Where is my order K-1001?", email=ANA)
    line = json.loads(capsys.readouterr().out)
    assert "message" not in line and "email" not in line and line["stopped"] == "done"
    assert set(line) <= ALLOWED_FIELDS | {"severity", "logging.googleapis.com/trace", "logging.googleapis.com/spanId"}


def test_trace_off_adds_no_exporter():
    assert exporters(setup_telemetry(load_settings({}))) == []
    assert exporters(setup_telemetry(load_settings({"KESTREL_TRACE": "console"}))) == ["ConsoleSpanExporter"]


def test_trace_setting_is_checked():
    with pytest.raises(ValueError):
        load_settings({"KESTREL_TRACE": "jaeger"})


def test_loading_the_retriever_is_its_own_span_once(traced):
    c, exporter, _ = traced
    ask(c, "How long do I have to return a tent?")
    first = [s.name for s in exporter.get_finished_spans()]
    exporter.clear()
    ask(c, "How long do I have to return a tent?")
    second = [s.name for s in exporter.get_finished_spans()]
    assert first.count("retriever.load") == 1 and "retriever.load" not in second


def test_loading_and_saving_the_session_are_spans(traced):
    c, exporter, _ = traced
    ask(c, "How long do I have to return a tent?")
    spans = {s.name: s for s in exporter.get_finished_spans()}
    root = spans["http /chat"]
    for name in ("store.load_session", "store.save_session"):
        assert spans[name].parent.span_id == root.context.span_id, name


def test_warm_start_runs_one_search_before_serving(tmp_path):
    exporter = InMemorySpanExporter()
    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_WARM": "1"})
    app = create_app(settings, model_factory=FakeModel, store=SQLiteStore(tmp_path / "k.db"),
                     tracer=setup_telemetry(settings, exporter=exporter))
    with TestClient(app, base_url="https://testserver") as c:  # `with` runs the start-up hook
        names = [s.name for s in exporter.get_finished_spans()]
        assert "warm" in names and "retriever.load" in names
        exporter.clear()
        ask(c, "How long do I have to return a tent?")
        assert "retriever.load" not in [s.name for s in exporter.get_finished_spans()]


def test_production_warms_by_default():
    assert load_settings({"KESTREL_ENV": "production"}).warm is True
    assert load_settings({}).warm is False


def test_building_the_agent_is_a_span(traced):
    c, exporter, _ = traced
    ask(c, "How long do I have to return a tent?")
    names = [s.name for s in exporter.get_finished_spans()]
    assert "agent.build" in names  # chapter 29: the first chat's missing 1.9 s was here


def test_warm_start_also_builds_the_model_once(tmp_path):
    built = []

    def factory():
        built.append(1)
        return FakeModel()

    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_WARM": "1"})
    app = create_app(settings, model_factory=factory, store=SQLiteStore(tmp_path / "k.db"))
    with TestClient(app, base_url="https://testserver"):
        assert built  # the provider's library is imported before the first customer
