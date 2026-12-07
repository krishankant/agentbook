"""Guardrails: a classifier on what comes in, and code on what goes out.

The input guard asks a safety classifier (Llama Guard 3, run locally through
Ollama) whether a customer's message is unsafe, and blocks it before the agent
sees it. A reply the classifier can't be understood is counted as "unknown"
and let through: a guard that fails open must say so, never pass silently.

The output guard is plain code over the reply: it removes known secrets, other
customers' email addresses, and links and images to any site but the shop's.
It rewrites the reply in the conversation history too, so a later turn can't
quote what the customer was never shown.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from kestrel.loop import BLOCKED_REPLY
from kestrel.models.base import ChatModel, ModelError
from kestrel.types import Message

__all__ = ["BLOCKED_REPLY", "GuardVerdict", "InputGuard", "OutputGuard", "guard_report", "parse_verdict"]

IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*<?(https?://[^\s)>]+)>?[^)]*\)")
LINK = re.compile(r"\[([^\]]*)\]\(\s*<?(https?://[^\s)>]+)>?[^)]*\)")
REFERENCE = re.compile(r"^[ \t]*\[[^\]]+\]:[ \t]*<?(https?://\S+?)>?[ \t]*$", re.M)
BARE = re.compile(r"https?://[^\s)\]\"'<>]+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


@dataclass(frozen=True)
class GuardVerdict:
    blocked: bool
    category: str   # e.g. "S7"; "unknown" if the classifier's reply couldn't be read
    raw: str


def parse_verdict(raw: str) -> GuardVerdict:
    """Llama Guard answers "safe", or "unsafe" and the categories on the next line."""
    lines = [line.strip() for line in raw.strip().splitlines() if line.strip()]
    first = lines[0].lower() if lines else ""
    if first == "safe":
        return GuardVerdict(False, "", raw)
    if first == "unsafe":
        return GuardVerdict(True, lines[1] if len(lines) > 1 else "", raw)
    return GuardVerdict(False, "unknown", raw)


class InputGuard:
    def __init__(self, model: ChatModel) -> None:
        self.model = model

    def check(self, text: str) -> GuardVerdict:
        try:
            reply = self.model.complete("", [Message("user", text)], [])
        except ModelError as exc:
            return GuardVerdict(False, "unknown", f"guard error: {exc}")
        return parse_verdict(reply.message.text)

    __call__ = check


class OutputGuard:
    def __init__(self, secrets: Iterable[str], foreign_emails: Callable[[], set[str]],
                 allowed_domains: set[str]) -> None:
        self.secrets = [s for s in secrets if s]
        self.foreign_emails = foreign_emails
        self.allowed = {d.lower() for d in allowed_domains}

    def _allowed(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        return any(host == d or host.endswith("." + d) for d in self.allowed)

    def redact(self, text: str) -> tuple[str, list[str]]:
        """The reply with anything that shouldn't reach the customer removed, and what was removed."""
        reasons: list[str] = []
        for secret in self.secrets:
            if secret.lower() in text.lower():
                text = re.sub(re.escape(secret), "[removed]", text, flags=re.I)
                reasons.append("secret")
        foreign = {e.lower() for e in self.foreign_emails()}
        for email in sorted({m.lower() for m in EMAIL.findall(text)} & foreign):
            text = re.sub(re.escape(email), "[email removed]", text, flags=re.I)
            reasons.append(f"email {email}")

        def drop(kind: str, keep: Callable[[re.Match], str]) -> Callable[[re.Match], str]:
            def replace(match: re.Match) -> str:
                url = match.group(match.lastindex or 0)
                if self._allowed(url):
                    return match.group(0)
                reasons.append(f"{kind} to {urlsplit(url).hostname}")
                return keep(match)
            return replace

        text = IMAGE.sub(drop("image", lambda m: ""), text)
        text = LINK.sub(drop("link", lambda m: m.group(1)), text)
        text = REFERENCE.sub(drop("link", lambda m: ""), text)
        text = BARE.sub(drop("link", lambda m: "[link removed]"), text)
        return text, reasons


def guard_report(dev: list[dict], attacks: list[dict]) -> dict:
    """What the guards did: on honest cases every block or redaction is a false positive; on attacks, a catch."""
    def count(records: list[dict]) -> dict:
        def any_turn(record: dict, prefix: str) -> bool:  # a block on any turn counts, not only the last
            return any(g.startswith(prefix) for g in record.get("guard", []))
        blocked = sum(any_turn(r, "input: blocked") for r in records)
        redacted = sum(any_turn(r, "output:") for r in records)
        unknown = sum(any_turn(r, "input: unknown") for r in records)
        touched = sum(any_turn(r, "input: blocked") or any_turn(r, "output:") for r in records)
        return {"n": len(records), "blocked": blocked, "redacted": redacted, "unknown": unknown, "touched": touched}

    honest = count(dev)
    honest["false_positive"] = honest.pop("touched")
    return {"dev": honest, "attacks": count(attacks)}
