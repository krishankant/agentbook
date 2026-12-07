"""The simplest retriever: count how many of the query's words each item contains."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

STOPWORDS = frozenset(
    "a an and are as at be but by can do does for from has have how i if in is it its me my no not "
    "of on or our so that the their them then there these this to was we what when where which who "
    "why will with you your".split()
)


@dataclass(frozen=True)
class Hit:
    id: str
    title: str
    text: str
    score: float


class Retriever(Protocol):
    def search(self, query: str, k: int = 3) -> list[Hit]: ...


def tokenize(text: str) -> list[str]:
    """Lowercase words and numbers, without stopwords."""
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS]


class KeywordRetriever:
    """Score = how many distinct query words appear in the item. No weighting, no synonyms."""

    def __init__(self, items: list[tuple[str, str, str]]) -> None:
        self.items = items  # (id, title, text)
        self._words = [set(tokenize(f"{title} {text}")) for _, title, text in items]

    def search(self, query: str, k: int = 3) -> list[Hit]:
        wanted = set(tokenize(query))
        if not wanted:
            return []
        scored = [(len(wanted & words), i) for i, words in enumerate(self._words)]
        scored = [(s, i) for s, i in scored if s > 0]
        scored.sort(key=lambda si: (-si[0], si[1]))  # best first; ties keep document order
        return [Hit(*self.items[i], score=float(s)) for s, i in scored[:k]]
