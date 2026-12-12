"""Conversations, returns and records in Google Cloud Firestore (chapter 25).

On Cloud Run each instance is a separate process, so SQLite on one instance's disk can't be shared, and the
disk is lost when the instance stops. Firestore is one database that every instance reads and writes.

Documents:
    sessions/{sha256(owner)}:{session_id}   the conversation, under its owner (P4 stays fixed)
    returns/R-0001, handoffs/H-0001         numbered by a counter in counters/returns, counters/handoffs
    codes/{key}, actions/{key}              put_record / get_record / update_record
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime, timezone

from kestrel.storage import messages_from_json, messages_to_json
from kestrel.types import Message


class FirestoreStore:
    def __init__(self, client, transactional: Callable | None = None) -> None:
        if transactional is None:
            from google.cloud import firestore

            transactional = firestore.transactional
        self.client = client
        self._transactional = transactional

    def _session(self, owner: str, session_id: str):
        # The owner is hashed: document ids show up in the console and in logs, emails shouldn't.
        return self.client.collection("sessions").document(
            f"{hashlib.sha256(owner.encode()).hexdigest()}:{session_id}")

    def load_session(self, owner: str, session_id: str) -> list[Message]:
        """The owner's conversation with this id. Someone else's looks exactly like a new, empty one."""
        snap = self._session(owner, session_id).get()
        return messages_from_json(snap.to_dict()["messages"], session_id) if snap.exists else []

    def save_session(self, owner: str, session_id: str, messages: list[Message]) -> None:
        self._session(owner, session_id).set({"messages": messages_to_json(messages), "updated_at": _now()})

    def put_record(self, kind: str, key: str, value: dict) -> None:
        self.client.collection(kind).document(key).set(value)

    def get_record(self, kind: str, key: str) -> dict | None:
        snap = self.client.collection(kind).document(key).get()
        return snap.to_dict() if snap.exists else None

    def list_records(self, kind: str) -> list[dict]:
        return [snap.to_dict() for snap in self.client.collection(kind).stream()]

    def delete_record(self, kind: str, key: str) -> None:
        self.client.collection(kind).document(key).delete()

    def update_record(self, kind: str, key: str,
                      change: Callable[[dict | None], dict | None]) -> tuple[dict | None, dict | None]:
        """Read, change and write one record in a transaction: (before, after). None after deletes it.

        Firestore may run `change` more than once if another instance wrote the record meanwhile,
        so `change` must only compute, never act.
        """
        ref = self.client.collection(kind).document(key)

        def body(transaction):
            snap = ref.get(transaction=transaction)
            before = snap.to_dict() if snap.exists else None
            after = change(before)
            if after is None:
                transaction.delete(ref)
            else:
                transaction.set(ref, after)
            return before, after

        return self._transactional(body)(self.client.transaction())

    def _next(self, counter: str) -> int:
        _, after = self.update_record("counters", counter, lambda v: {"n": (v or {"n": 0})["n"] + 1})
        return after["n"]

    def add_return(self, order_id: str, reason: str) -> str:
        return_id = f"R-{self._next('returns'):04d}"
        self.put_record("returns", return_id, {"order_id": order_id, "reason": reason, "created_at": _now()})
        return return_id

    def add_handoff(self, session_id: str, summary: str) -> str:
        handoff_id = f"H-{self._next('handoffs'):04d}"
        self.put_record("handoffs", handoff_id, {"session_id": session_id, "summary": summary, "created_at": _now()})
        return handoff_id


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
