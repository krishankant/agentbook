"""The release smoke test (chapter 28).

Five fixed questions, sent to a new revision before it gets any customer traffic. Each one must
come back with HTTP 200, a finished answer, at least one citation, no email address, and within
the time budget. One failure and the release stops: traffic is never shifted to it.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

CASES = Path(__file__).resolve().parents[2] / "evals" / "smoke.jsonl"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
Post = Callable[[str, dict], tuple[int, str]]


@dataclass
class CaseResult:
    id: str
    seconds: float
    problems: list[str] = field(default_factory=list)


@dataclass
class SmokeReport:
    url: str
    results: list[CaseResult]

    @property
    def ok(self) -> bool:
        return all(not r.problems for r in self.results)

    def lines(self) -> list[str]:
        out = [f"{'PASS' if not r.problems else 'FAIL'} {r.id} {r.seconds:.1f}s {'; '.join(r.problems)}".rstrip()
               for r in self.results]
        passed = sum(not r.problems for r in self.results)
        return out + [f"smoke: {passed}/{len(self.results)} passed at {self.url}"]


def load_cases(path: Path = CASES) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def http_post(base: str) -> Post:
    def post(path: str, body: dict) -> tuple[int, str]:
        request = urllib.request.Request(base.rstrip("/") + path, data=json.dumps(body).encode(),
                                         headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")
        except (urllib.error.URLError, TimeoutError) as e:
            return 0, str(e)
    return post


def smoke(url: str, cases: list[dict], post: Post | None = None, budget_s: float = 30,
          clock: Callable[[], float] = time.monotonic) -> SmokeReport:
    post = post or http_post(url)
    results = []
    for case in cases:
        started = clock()
        status, text = post("/chat", {"session_id": None, "message": case["question"]})
        seconds = clock() - started
        result = CaseResult(case["id"], seconds)
        events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
        answers = [e for e in events if e.get("type") == "answer"]
        done = [e for e in events if e.get("type") == "done"]
        if status != 200:
            result.problems.append(f"HTTP {status}")
        elif not answers or not done or done[-1].get("stopped") != "done":
            result.problems.append(f"no finished answer (stopped: {done[-1].get('stopped') if done else 'none'})")
        else:
            answer = answers[-1]
            if case.get("cite") and not answer.get("citations"):
                result.problems.append("no citation")
            if EMAIL.search(answer.get("text", "")):  # an anonymous visitor should never see one
                result.problems.append("an email address in the answer")
        if seconds > budget_s:
            result.problems.append(f"took {seconds:.1f} s (budget {budget_s:g} s)")
        results.append(result)
    return SmokeReport(url, results)
