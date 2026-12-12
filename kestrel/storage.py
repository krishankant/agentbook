"""Where conversations and actions are kept between runs.

The rest of Kestrel talks to the `Store` interface. This chapter implements it
with SQLite in a local file; Part V adds a Firestore implementation for Cloud
Run without changing anything that uses it.

Chapter 23 (P4 fixed): a conversation is found by its owner AND its id. The
id alone, which anyone can copy from a URL or a screen, is no longer enough.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from kestrel.types import Message, ToolCall, ToolResult

SCHEMA_VERSION = 1


class SessionCorrupt(Exception):
    """A stored session cannot be read back as a conversation."""


class Store(Protocol):
    def load_session(self, owner: str, session_id: str) -> list[Message]: ...
    def save_session(self, owner: str, session_id: str, messages: list[Message]) -> None: ...
    def add_return(self, order_id: str, reason: str) -> str: ...
    def add_handoff(self, session_id: str, summary: str) -> str: ...
    # Small records the web service keeps between requests: sign-in codes, actions waiting for a yes.
    def put_record(self, kind: str, key: str, value: dict) -> None: ...
    def get_record(self, kind: str, key: str) -> dict | None: ...
    def delete_record(self, kind: str, key: str) -> None: ...
    def list_records(self, kind: str) -> list[dict]: ...  # every record of a kind (chapter 29: feedback)
    # read, change and write one record atomically, even across servers (chapter 25): (before, after)
    def update_record(self, kind: str, key: str,
                      change: Callable[[dict | None], dict | None]) -> tuple[dict | None, dict | None]: ...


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
                create table if not exists owned_sessions (
                    owner text not null, session_id text not null, messages text not null,
                    updated_at text not null, primary key (owner, session_id));
                create table if not exists records (
                    kind text not null, key text not null, value text not null, primary key (kind, key));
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

    def load_session(self, owner: str, session_id: str) -> list[Message]:
        """The owner's conversation with this id. Someone else's looks exactly like a new, empty one."""
        with self._db() as db:
            row = db.execute("select messages from owned_sessions where owner = ? and session_id = ?",
                             (owner, session_id)).fetchone()
        return [] if row is None else messages_from_json(row[0], session_id)

    def save_session(self, owner: str, session_id: str, messages: list[Message]) -> None:
        with self._db() as db:
            db.execute("insert or replace into owned_sessions (owner, session_id, messages, updated_at) "
                       "values (?, ?, ?, ?)", (owner, session_id, messages_to_json(messages), _now()))

    def legacy_sessions(self) -> list[str]:
        """Ids of conversations saved before chapter 23, which have no owner and so can't be read."""
        with self._db() as db:
            if not _has_table(db, "sessions"):
                return []
            return [r[0] for r in db.execute("select session_id from sessions order by session_id")]

    def adopt_legacy_sessions(self, owner: str) -> int:
        """Give every ownerless conversation to `owner`. Only an operator decides this (kestrel sessions)."""
        with self._db() as db:
            if not _has_table(db, "sessions"):
                return 0
            rows = db.execute("select session_id, messages, updated_at from sessions").fetchall()
            db.executemany("insert or replace into owned_sessions values (?, ?, ?, ?)",
                           [(owner, *row) for row in rows])
            db.execute("delete from sessions")
        return len(rows)

    def put_record(self, kind: str, key: str, value: dict) -> None:
        with self._db() as db:
            db.execute("insert or replace into records values (?, ?, ?)", (kind, key, json.dumps(value)))

    def get_record(self, kind: str, key: str) -> dict | None:
        with self._db() as db:
            row = db.execute("select value from records where kind = ? and key = ?", (kind, key)).fetchone()
        return None if row is None else json.loads(row[0])

    def list_records(self, kind: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute("select value from records where kind = ? order by key", (kind,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def delete_record(self, kind: str, key: str) -> None:
        with self._db() as db:
            db.execute("delete from records where kind = ? and key = ?", (kind, key))

    def update_record(self, kind: str, key: str,
                      change: Callable[[dict | None], dict | None]) -> tuple[dict | None, dict | None]:
        """Read, change and write one record with the database locked, so no other process can interleave."""
        db = sqlite3.connect(self.path, isolation_level=None)
        try:
            db.execute("begin immediate")  # takes the write lock before reading
            row = db.execute("select value from records where kind = ? and key = ?", (kind, key)).fetchone()
            before = None if row is None else json.loads(row[0])
            after = change(before)
            if after is None:
                db.execute("delete from records where kind = ? and key = ?", (kind, key))
            else:
                db.execute("insert or replace into records values (?, ?, ?)", (kind, key, json.dumps(after)))
            db.execute("commit")
            return before, after
        except BaseException:
            if db.in_transaction:
                db.execute("rollback")
            raise
        finally:
            db.close()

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


def open_store(settings, firestore_client=None) -> Store:
    """The store the settings name: a local SQLite file, or Firestore on Cloud Run (chapter 25)."""
    if settings.store == "firestore":
        from kestrel.storage_firestore import FirestoreStore

        if firestore_client is None:
            from google.cloud import firestore

            firestore_client = firestore.Client()  # project and credentials come from Cloud Run
        return FirestoreStore(firestore_client)
    return SQLiteStore(settings.db_path)


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    return db.execute("select 1 from sqlite_master where type = 'table' and name = ?", (name,)).fetchone() is not None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
