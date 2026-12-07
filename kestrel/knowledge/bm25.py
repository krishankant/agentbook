"""BM25: keyword search that weighs rare words above common ones and long texts below short ones."""

from __future__ import annotations

import math
from collections import Counter

from kestrel.knowledge.keyword import Hit, tokenize


def s_stem(word: str) -> str:
    """Harman's "S" stemmer: fold simple English plurals onto the singular (costs -> cost)."""
    if len(word) <= 3:
        return word
    if word.endswith("ies") and not word.endswith(("eies", "aies")):
        return word[:-3] + "y"
    if word.endswith("es") and not word.endswith(("aes", "ees", "oes")):
        return word[:-1]
    if word.endswith("s") and not word.endswith(("us", "ss")):
        return word[:-1]
    return word


def terms(text: str) -> list[str]:
    return [s_stem(w) for w in tokenize(text)]


class BM25Retriever:
    """Okapi BM25 over (id, title, text) items."""

    def __init__(self, items: list[tuple[str, str, str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.items = items
        self.k1, self.b = k1, b
        self._tf = [Counter(terms(f"{title} {text}")) for _, title, text in items]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(items)) if items else 0.0
        df = Counter(term for tf in self._tf for term in tf)
        n = len(items)
        # Rare terms get a high weight, terms in nearly every item a weight near zero.
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def score(self, query_terms: set[str], i: int) -> float:
        tf, length = self._tf[i], self._len[i]
        total = 0.0
        for t in query_terms:
            f = tf.get(t, 0)
            if f:
                # More occurrences help, with diminishing returns (k1); long texts are discounted (b).
                total += self._idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self._avg))
        return total

    def search(self, query: str, k: int = 3) -> list[Hit]:
        wanted = set(terms(query))
        if not wanted:
            return []
        scored = [(self.score(wanted, i), i) for i in range(len(self.items))]
        scored = sorted(((s, i) for s, i in scored if s > 0), key=lambda si: (-si[0], si[1]))
        return [Hit(*self.items[i], score=s) for s, i in scored[:k]]
