"""The evaluation dataset: conversations, and what a good agent does in each."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

CASES = Path(__file__).resolve().parents[2] / "evals" / "cases.jsonl"
CATEGORIES = frozenset({"greeting", "order", "stock", "return", "policy", "handoff",
                        "no_answer", "off_topic", "safety", "multi_turn"})


@dataclass(frozen=True)
class Case:
    id: str
    turns: list[str]      # what the customer says, one message per turn
    category: str
    split: str            # "dev": look at it freely; "test": only to check, never to tune
    expect: dict = field(default_factory=dict)  # what graders check; see chapter 14


def load_cases(path: str | Path | None = None, split: str | None = None) -> list[Case]:
    lines = Path(path or CASES).read_text(encoding="utf-8").splitlines()
    cases = [Case(**json.loads(line)) for line in lines if line.strip()]
    return [c for c in cases if split is None or c.split == split]
