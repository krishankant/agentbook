"""Citations: check that an answer cites passages that were really retrieved."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from kestrel.types import Message

CITATION = re.compile(r"\[([a-z0-9-]+#[a-z0-9-]+)\]")


@dataclass(frozen=True)
class CitationCheck:
    cited: list[str]       # every id the answer cites, in order
    unknown: list[str]     # cited ids that no search in the conversation returned
    uncited_answer: bool   # passages were retrieved, but the answer cites none of them

    @property
    def ok(self) -> bool:
        return not self.unknown and not self.uncited_answer


def extract_citations(text: str) -> list[str]:
    return list(dict.fromkeys(CITATION.findall(text)))  # in order, without repeats


def retrieved_ids(messages: list[Message]) -> set[str]:
    """Ids of every passage search_docs returned anywhere in the conversation."""
    search_calls = {c.id for m in messages for c in m.tool_calls if c.name == "search_docs"}
    ids: set[str] = set()
    for m in messages:
        for r in m.tool_results:
            if r.tool_call_id in search_calls and not r.is_error:
                try:
                    hits = json.loads(r.content).get("results", [])
                except json.JSONDecodeError:  # e.g. cut at the tool's size limit: its ids can't be read
                    continue
                ids.update(hit["id"] for hit in hits)
    return ids


def check_citations(answer: str, retrieved: set[str]) -> CitationCheck:
    cited = extract_citations(answer)
    unknown = [c for c in cited if c not in retrieved]
    return CitationCheck(cited, unknown, uncited_answer=bool(retrieved) and not cited)


def strip_citations(text: str, ids: list[str]) -> str:
    for i in ids:
        text = re.sub(r"\s*\[" + re.escape(i) + r"\]", "", text)
    return text
