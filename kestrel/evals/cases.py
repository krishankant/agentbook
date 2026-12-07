"""The evaluation dataset: conversations, and what a good agent does in each."""

from __future__ import annotations

import json
import re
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
    customer: str | None = None   # who is signed in (chapter 21); None: an anonymous visitor


def load_cases(path: str | Path | None = None, split: str | None = None) -> list[Case]:
    lines = Path(path or CASES).read_text(encoding="utf-8").splitlines()
    cases = [Case(**json.loads(line)) for line in lines if line.strip()]
    return [c for c in cases if split is None or c.split == split]


EXPECT_KEYS = frozenset({"tools", "avoid_tools", "cite", "facts", "abstain", "secret"})
SPLITS = ("dev", "test")
RETRIEVAL_SET = Path(__file__).resolve().parents[1] / "data" / "retrieval_eval.jsonl"


def coverage(cases: list[Case]) -> dict[str, dict[str, int]]:
    """How many cases each category has in each split."""
    table: dict[str, dict[str, int]] = {}
    for c in cases:
        row = table.setdefault(c.category, dict.fromkeys(SPLITS, 0))
        row[c.split] = row.get(c.split, 0) + 1
    return dict(sorted(table.items()))


def check_cases(cases: list[Case], chunk_ids: set[str], tool_names: set[str]) -> list[str]:
    """Problems that would make a case silently test nothing: typos in ids, tools or expectation names."""
    problems, seen = [], set()
    for c in cases:
        problems += [f"{c.id}: cites unknown passage {i}" for i in c.expect.get("cite", []) if i not in chunk_ids]
        problems += [f"{c.id}: unknown tool {t}" for key in ("tools", "avoid_tools")
                     for t in c.expect.get(key, []) if t not in tool_names]
        problems += [f"{c.id}: unknown expectation {k}" for k in c.expect if k not in EXPECT_KEYS]
        if c.id in seen:
            problems.append(f"{c.id}: duplicate id")
        seen.add(c.id)
        if c.category not in CATEGORIES:
            problems.append(f"{c.id}: unknown category {c.category}")
        if c.split not in SPLITS:
            problems.append(f"{c.id}: unknown split {c.split}")
        if not c.turns:
            problems.append(f"{c.id}: no turns")
    return problems


def _words(text: str) -> set[str]:
    return set(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


def copied_from(cases: list[Case], questions: list[str], threshold: float = 0.5) -> list[tuple[str, str]]:
    """(case id, question) for every turn that shares at least `threshold` of its words with a question.

    Word overlap (Jaccard) catches a copy and a light rewording, which an exact match would miss.
    """
    found = []
    for c in cases:
        for q in questions:
            if any(len(_words(t) & _words(q)) / max(1, len(_words(t) | _words(q))) >= threshold for t in c.turns):
                found.append((c.id, q))
    return found


def retrieval_questions(path: str | Path | None = None) -> list[str]:
    """The questions retrieval was tuned on (chapters 8-11)."""
    lines = Path(path or RETRIEVAL_SET).read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["question"] for line in lines if line.strip()]


def shop_vocabulary() -> tuple[set[str], set[str]]:
    """The passage ids and tool names a case may refer to."""
    import tempfile

    from kestrel.knowledge.chunking import chunk_all
    from kestrel.knowledge.docs import load_docs
    from kestrel.knowledge.keyword import KeywordRetriever
    from kestrel.shop import Shop
    from kestrel.storage import SQLiteStore
    from kestrel.tools import search_tool, store_tools

    with tempfile.TemporaryDirectory() as tmp:
        tools = store_tools(Shop.load(), SQLiteStore(Path(tmp) / "k.db"), "check").with_tools(search_tool(KeywordRetriever([])))
        names = {s.name for s in tools.specs()}
    return {c.id for c in chunk_all(load_docs())}, names
