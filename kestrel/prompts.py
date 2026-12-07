"""Prompts are versioned files, not strings buried in code."""

from __future__ import annotations

from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"


def load_prompt(ref: str) -> str:
    """Load a prompt by reference, like "system@v1" -> kestrel/prompts/system@v1.md."""
    path = PROMPTS / f"{ref}.md"
    if not path.is_file():
        available = ", ".join(sorted(p.stem for p in PROMPTS.glob("*.md")))
        raise KeyError(f"no prompt {ref!r}. Available: {available}")
    return path.read_text(encoding="utf-8").strip()
