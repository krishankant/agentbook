"""Cut documents into chunks: small, self-describing passages that retrieval can return."""

from __future__ import annotations

import re
from dataclasses import dataclass

from kestrel.knowledge.docs import Doc


@dataclass(frozen=True)
class Chunk:
    id: str       # "<file stem>#<heading slug>", with -2, -3... when a section is split
    doc: str      # the file it came from, e.g. "returns.md"
    heading: str  # the section heading (the document title for text before the first heading)
    text: str     # "Title > Heading: words..." so the chunk makes sense on its own


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def split_sections(doc: Doc) -> list[tuple[str, str]]:
    """(heading, body) for each Markdown section; sections with no body are dropped."""
    sections: list[tuple[str, list[str]]] = [(doc.title, [])]
    for line in doc.text.splitlines():
        heading = re.match(r"^#{1,2}\s+(.+?)\s*$", line)
        if heading:
            sections.append((heading.group(1), []))
        else:
            sections[-1][1].append(line)
    out = []
    for heading, lines in sections:
        body = "\n".join(lines).strip()
        if body:
            out.append((heading, body))
    return out


def chunk_doc(doc: Doc, max_words: int = 120, overlap_words: int = 20) -> list[Chunk]:
    if not 0 <= overlap_words < max_words:
        raise ValueError("overlap_words must be smaller than max_words")
    stem = doc.path.removesuffix(".md")
    chunks = []
    for heading, body in split_sections(doc):
        prefix = doc.title if heading == doc.title else f"{doc.title} > {heading}"
        words = body.split()
        step = max_words - overlap_words
        starts = [0]
        while starts[-1] + max_words < len(words):  # another window is needed only if words remain
            starts.append(starts[-1] + step)
        for n, start in enumerate(starts, 1):
            part = words[start:start + max_words]
            chunk_id = f"{stem}#{slug(heading)}" + (f"-{n}" if n > 1 else "")
            chunks.append(Chunk(chunk_id, doc.path, heading, f"{prefix}: {' '.join(part)}"))
    return chunks


def chunk_all(docs: list[Doc], max_words: int = 120, overlap_words: int = 20) -> list[Chunk]:
    return [c for d in docs for c in chunk_doc(d, max_words, overlap_words)]
