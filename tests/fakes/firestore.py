"""An in-memory stand-in for the parts of google-cloud-firestore that FirestoreStore uses (chapter 25).

Documents are dicts copied in and out, so a caller can't change stored data by accident. A transaction
buffers its writes and applies them on commit, under one lock: enough to test that FirestoreStore does its
read-change-write inside a transaction. It does not imitate Firestore's retries on contention.
"""

from __future__ import annotations

import copy
import threading


class FakeSnapshot:
    def __init__(self, data: dict | None) -> None:
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return copy.deepcopy(self._data)


class FakeDocument:
    def __init__(self, client: "FakeClient", collection: str, doc_id: str) -> None:
        if "/" in doc_id or not doc_id:
            raise ValueError(f"bad document id {doc_id!r}")
        self.client, self.path = client, (collection, doc_id)

    def get(self, transaction: "FakeTransaction | None" = None) -> FakeSnapshot:
        return FakeSnapshot(copy.deepcopy(self.client.docs.get(self.path)))

    def set(self, data: dict) -> None:
        self.client.docs[self.path] = copy.deepcopy(data)

    def delete(self) -> None:
        self.client.docs.pop(self.path, None)


class FakeCollection:
    def __init__(self, client: "FakeClient", name: str) -> None:
        self.client, self.name = client, name

    def document(self, doc_id: str) -> FakeDocument:
        return FakeDocument(self.client, self.name, doc_id)

    def stream(self):
        return [FakeSnapshot(copy.deepcopy(v)) for (c, _), v in sorted(self.client.docs.items()) if c == self.name]


class FakeTransaction:
    def __init__(self, client: "FakeClient") -> None:
        self.client, self.writes = client, []

    def set(self, ref: FakeDocument, data: dict) -> None:
        self.writes.append((ref, copy.deepcopy(data)))

    def delete(self, ref: FakeDocument) -> None:
        self.writes.append((ref, None))

    def commit(self) -> None:
        for ref, data in self.writes:
            ref.delete() if data is None else ref.set(data)


class FakeClient:
    def __init__(self) -> None:
        self.docs: dict[tuple[str, str], dict] = {}
        self.lock = threading.Lock()

    def collection(self, name: str) -> FakeCollection:
        return FakeCollection(self, name)

    def transaction(self) -> FakeTransaction:
        return FakeTransaction(self)


def fake_transactional(fn):
    """Like firestore.transactional: call as fn(transaction, *args); writes apply together at the end."""
    def run(transaction: FakeTransaction, *args):
        with transaction.client.lock:
            result = fn(transaction, *args)
            transaction.commit()
            return result
    return run
