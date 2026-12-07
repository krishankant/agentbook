"""A small retrieval test set: questions, and the chunks that answer them."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from kestrel.knowledge.keyword import Retriever

EVALSET = Path(__file__).resolve().parent.parent / "data" / "retrieval_eval.jsonl"


@dataclass(frozen=True)
class EvalCase:
    question: str
    expected: list[str]  # chunk ids that answer it; empty = the documents don't answer it


def load_evalset(path: Path | None = None) -> list[EvalCase]:
    lines = Path(path or EVALSET).read_text(encoding="utf-8").splitlines()
    return [EvalCase(**json.loads(line)) for line in lines if line.strip()]


def _found(got: str, wanted: str) -> bool:
    # A whole document ("returns.md") counts as finding any of its chunks ("returns#used-items"):
    # generous to chapter 7's retriever, so the comparison is fair to it.
    return got == wanted or got.removesuffix(".md") == wanted.split("#")[0]


def _ok(case: EvalCase, got: list[str]) -> bool:
    if not case.expected:
        return not got  # nothing to find: the honest answer is nothing
    return any(_found(g, w) for g in got for w in case.expected)


def recall_at_k(retriever: Retriever, cases: list[EvalCase], k: int = 3) -> float:
    """Share of answerable questions with at least one right chunk in the top k."""
    answerable = [c for c in cases if c.expected]
    hits = sum(_ok(c, [h.id for h in retriever.search(c.question, k)]) for c in answerable)
    return hits / len(answerable) if answerable else 0.0


def report(retriever: Retriever, cases: list[EvalCase], k: int = 3) -> list[tuple[str, bool, list[str]]]:
    rows = []
    for case in cases:
        got = [h.id for h in retriever.search(case.question, k)]
        rows.append((case.question, _ok(case, got), got))
    return rows
