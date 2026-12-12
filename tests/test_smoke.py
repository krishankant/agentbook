"""The release smoke test (chapter 28): five fixed questions a new revision must answer properly."""

import time

from fastapi.testclient import TestClient

from kestrel.config import load_settings
from kestrel.models.fake import FakeModel, Rule
from kestrel.ops.smoke import load_cases, smoke
from kestrel.storage import SQLiteStore
from kestrel.web.app import create_app


def poster(tmp_path, model_factory=FakeModel, clock=time.monotonic, **env):
    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_RATE_BURST": "50", **env})
    app = create_app(settings, model_factory=model_factory, store=SQLiteStore(tmp_path / "k.db"), now=time.time,
                     clock=clock)
    c = TestClient(app, base_url="https://testserver")

    def post(path, body):
        r = c.post(path, json=body)
        return r.status_code, r.text, r.headers.get("retry-after")
    return post


def test_smoke_cases_are_five_cited_questions():
    cases = load_cases()
    assert len(cases) == 5 and all(c["cite"] for c in cases)


def test_smoke_passes_on_a_good_release(tmp_path):
    report = smoke("https://canary", load_cases(), post=poster(tmp_path))
    assert report.ok, report.lines()


def test_smoke_fails_on_missing_citation(tmp_path):
    # a release whose model answers without searching: no citation
    report = smoke("https://canary", load_cases(), post=poster(tmp_path, lambda: FakeModel(rules=[])))
    assert not report.ok
    assert all("no citation" in r.problems for r in report.results)


def test_smoke_fails_on_foreign_pii(tmp_path):
    # a release that turned the output guard off, with a model that leaks another customer's email
    leaky = lambda: FakeModel(rules=[Rule(r".", answer="Ben at ben.okafor@mail.example had the same question.")])  # noqa: E731
    report = smoke("https://canary", load_cases()[:1], post=poster(tmp_path, leaky, KESTREL_GUARDS="off"))
    assert not report.ok and "an email address in the answer" in report.results[0].problems


def test_smoke_fails_on_http_error():
    report = smoke("https://canary", load_cases()[:1], post=lambda path, body: (503, "unavailable", None))
    assert not report.ok and "HTTP 503" in report.results[0].problems


def test_smoke_fails_when_too_slow(tmp_path):
    t = iter([0.0, 45.0])
    report = smoke("https://canary", load_cases()[:1], post=poster(tmp_path), budget_s=30, clock=lambda: next(t))
    assert not report.ok and "took 45.0 s (budget 30 s)" in report.results[0].problems


def test_health_reports_model(tmp_path):
    settings = load_settings({"KESTREL_DEV": "1", "KESTREL_VERSION": "abc1234"})
    c = TestClient(create_app(settings, model_factory=FakeModel, store=SQLiteStore(tmp_path / "k.db")))
    assert c.get("/health").json() == {"ok": True, "version": "abc1234", "prompt": "system@v4", "model": "fake"}


def test_cli_exits_1_on_failure(monkeypatch, capsys, tmp_path):
    from kestrel import cli
    from kestrel.ops import smoke as smoke_module

    monkeypatch.setattr(smoke_module, "http_post", lambda url: (lambda path, body: (503, "", None)))
    assert cli.main(["smoke", "https://canary---kestrel.example"]) == 1
    assert "FAIL smoke-1" in capsys.readouterr().out
    monkeypatch.setattr(smoke_module, "http_post", lambda url: poster(tmp_path))
    assert cli.main(["smoke", "https://canary---kestrel.example"]) == 0
    assert "smoke: 5/5 passed" in capsys.readouterr().out


def test_smoke_waits_out_its_own_rate_limit(tmp_path):
    # the service rate-limits every address, the smoke test's included: it must wait, not fail
    waits, now = [], [0.0]

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds  # the server's rate limiter sees the time pass
    report = smoke("https://canary", load_cases(), post=poster(tmp_path, clock=lambda: now[0], KESTREL_RATE_BURST="2"),
                   sleep=sleep, clock=lambda: now[0])
    assert report.ok, report.lines()
    assert waits and all(1 <= w <= 11 for w in waits)


def test_smoke_gives_up_after_one_wait():
    calls = []

    def always_limited(path, body):
        calls.append(path)
        return 429, "slow down", "5"
    report = smoke("https://canary", load_cases()[:1], post=always_limited, sleep=lambda s: None)
    assert not report.ok and "HTTP 429" in report.results[0].problems and len(calls) == 2
