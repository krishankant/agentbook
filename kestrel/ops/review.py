"""Sampling production conversations for a person to review (chapter 29).

`kestrel prod sample --since 1d --n 20` collects the answers customers rated down and the answers the
output guard had to change, redacts them, and writes them to evals/prod-review/<date>.jsonl, ready
to be labelled like chapter 12's cases. Email addresses and protected secrets are removed; names, order
ids and anything else a customer typed can remain, so the folder is git-ignored and stays on the
reviewer's machine.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from kestrel.security.guards import OutputGuard

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
REVIEW_DIR = Path("evals/prod-review")


def _redact(text: str) -> str:
    from kestrel.cli import SECRETS  # the same secrets the output guard protects

    guard = OutputGuard(SECRETS, lambda: set(), set())
    text, _ = guard.redact(text)
    return EMAIL.sub("[email]", text)  # every address: the reviewer doesn't need to know whose


def _turn(store, record: dict) -> tuple[str, str] | None:
    messages = store.load_session(record["owner"], record["session_id"])
    question, answers = "", []
    for m in messages:
        if m.role == "user" and m.text:
            question = m.text
        elif m.role == "assistant" and m.text:
            answers.append((question, m.text))
    return answers[record["turn"]] if record["turn"] < len(answers) else None


def sample(store, since_s: float, n: int, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    picked = [("rated down", r) for r in store.list_records("feedback") if r.get("rating") == "down"]
    picked += [("guard removed something", r) for r in store.list_records("flagged")]
    rows = []
    for why, record in sorted(picked, key=lambda p: -p[1].get("at", 0)):
        if record.get("at", 0) < now - since_s or len(rows) >= n:
            continue
        turn = _turn(store, record)
        if turn is None:
            continue
        rows.append({"why": why, "question": _redact(turn[0]), "answer": _redact(turn[1]),
                     "note": _redact(record.get("note", "")),
                     "when": datetime.fromtimestamp(record["at"], timezone.utc).strftime("%Y-%m-%d %H:%M"),
                     "label": None})  # for the reviewer: good, bad, and why (chapter 12)
    return rows


def parse_since(text: str) -> float:
    match = re.fullmatch(r"(\d+)([hd])", text.strip())
    if not match:
        raise ValueError(f"--since must look like 12h or 1d, not {text!r}")
    return int(match.group(1)) * (3600 if match.group(2) == "h" else 86_400)


def write_sample(rows: list[dict], folder: Path = REVIEW_DIR, now: float | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    day = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).strftime("%Y-%m-%d")
    path = folder / f"{day}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path
