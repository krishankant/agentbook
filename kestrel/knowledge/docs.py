"""The shop's documents: Markdown files the support agent can search."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "docs"


@dataclass(frozen=True)
class Doc:
    path: str   # file name, e.g. "returns.md"
    title: str  # the first "# " heading, or the file name without .md
    text: str


def load_docs(folder: Path | None = None, extra: str | Path | None = None) -> list[Doc]:
    """The shop's documents, then any in `extra` (a folder of more .md files, e.g. from KESTREL_EXTRA_DOCS)."""
    folder = Path(folder) if folder else DOCS_DIR
    files = sorted(folder.glob("*.md")) + (sorted(Path(extra).glob("*.md")) if extra else [])
    docs = []
    for file in files:
        text = file.read_text(encoding="utf-8")
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), file.stem)
        docs.append(Doc(file.name, title, text))
    return docs
