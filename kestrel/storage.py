"""Where conversations and actions are kept between runs.

The rest of Kestrel talks to the `Store` interface. This chapter implements it
with SQLite in a local file; Part V adds a Firestore implementation for Cloud
Run without changing anything that uses it.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from kestrel.types import Message, ToolCall, ToolResult

SCHEMA_VERSION = 1


class SessionCorrupt(Exception):
    """A stored session cannot be read back as a conversation."""


class Store(Protocol):
    def load_session(self, session_id: str) -> list[Message]: ...
    def save_session(self, session_id: str, messages: list[Message]) -> None: ...
    def add_return(self, order_id: str, reason: str) -> str: ...
    def add_handoff(self, session_id: str, summary: str) -> str: ...


def messages_to_json(messages: list[Message]) -> str:
    return json.dumps({
        "v": SCHEMA_VERSION,
        "messages": [
            {
                "role": m.role,
                "text": m.text,
                "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in m.tool_calls],
                "tool_results": [
                    {"tool_call_id": r.tool_call_id, "content": r.content, "is_error": r.is_error}
                    for r in m.tool_results
                ],
            }
            for m in messages
        ],
    })


def messages_from_json(raw: str, session_id: str) -> list[Message]:
    """Parse a stored session. Anything unexpected raises SessionCorrupt naming the session."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("v") != SCHEMA_VERSION:
            found = data.get("v") if isinstance(data, dict) else None
            raise ValueError(f"schema version {found!r}, expected {SCHEMA_VERSION}")
        messages = []
        for m in data["messages"]:
            if m["role"] not in ("user", "assistant"):
                raise ValueError(f"unknown role {m['role']!r}")
            messages.append(Message(
                role=m["role"],
                text=m.get("text", ""),
                tool_calls=tuple(ToolCall(c["id"], c["name"], c["arguments"]) for c in m.get("tool_calls", [])),
                tool_results=tuple(ToolResult(r["tool_call_id"], r["content"], r.get("is_error", False))
                                   for r in m.get("tool_results", [])),
            ))
        return messages
    except (ValueError, KeyError, TypeError) as exc:
        raise SessionCorrupt(f"session {session_id} cannot be read: {exc}") from exc


class SQLiteStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                create table if not exists sessions (
                    session_id text primary key, messages text not null, updated_at text not null);
                create table if not exists returns (
                    n integer primary key autoincrement, order_id text not null, reason text not null,
                    created_at text not null);
                create table if not exists handoffs (
                    n integer primary key autoincrement, session_id text not null, summary text not null,
                    created_at text not null);
            """)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """One short-lived connection per operation: committed, then closed."""
        db = sqlite3.connect(self.path)
        try:
            with db:  # commits on success, rolls back on error
                yield db
        finally:
            db.close()

    def load_session(self, session_id: str) -> list[Message]:
        with self._db() as db:
            row = db.execute("select messages from sessions where session_id = ?", (session_id,)).fetchone()
        return [] if row is None else messages_from_json(row[0], session_id)

    def save_session(self, session_id: str, messages: list[Message]) -> None:
        with self._db() as db:
            db.execute("insert or replace into sessions (session_id, messages, updated_at) values (?, ?, ?)",
                       (session_id, messages_to_json(messages), _now()))

    def add_return(self, order_id: str, reason: str) -> str:
        with self._db() as db:
            n = db.execute("insert into returns (order_id, reason, created_at) values (?, ?, ?)",
                           (order_id, reason, _now())).lastrowid
        return f"R-{n:04d}"

    def add_handoff(self, session_id: str, summary: str) -> str:
        with self._db() as db:
            n = db.execute("insert into handoffs (session_id, summary, created_at) values (?, ?, ?)",
                           (session_id, summary, _now())).lastrowid
        return f"H-{n:04d}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
