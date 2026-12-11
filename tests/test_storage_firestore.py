"""FirestoreStore against an in-memory double (chapter 25). The live run in chapter 25 checks the real thing."""

import threading

import pytest

from kestrel.storage_firestore import FirestoreStore
from kestrel.types import Message
from tests.fakes.firestore import FakeClient, fake_transactional


@pytest.fixture
def fs():
    return FirestoreStore(FakeClient(), transactional=fake_transactional)


def test_firestore_store_roundtrip(fs):
    msgs = [Message(role="user", text="hi"), Message(role="assistant", text="hello")]
    fs.save_session("ana@x.example", "s-1234abcd", msgs)
    assert fs.load_session("ana@x.example", "s-1234abcd") == msgs


def test_firestore_foreign_session_is_empty(fs):
    fs.save_session("chen@x.example", "s-7f3a91c2", [Message(role="user", text="my order K-1003")])
    assert fs.load_session("ben@x.example", "s-7f3a91c2") == []
    assert fs.load_session("anon:" + "0" * 24, "s-7f3a91c2") == []


def test_firestore_owner_is_hashed_in_document_id(fs):
    fs.save_session("chen@x.example", "s-7f3a91c2", [])
    (collection, doc_id), = fs.client.docs
    assert collection == "sessions" and "chen" not in doc_id and doc_id.endswith(":s-7f3a91c2")


def test_firestore_records(fs):
    assert fs.get_record("codes", "k") is None
    fs.put_record("codes", "k", {"attempts": 0})
    assert fs.get_record("codes", "k") == {"attempts": 0}
    fs.delete_record("codes", "k")
    assert fs.get_record("codes", "k") is None


def test_firestore_update_record(fs):
    before, after = fs.update_record("actions", "A-1", lambda v: {"n": 1} if v is None else {"n": v["n"] + 1})
    assert (before, after) == (None, {"n": 1})
    assert fs.update_record("actions", "A-1", lambda v: {"n": v["n"] + 1}) == ({"n": 1}, {"n": 2})
    assert fs.update_record("actions", "A-1", lambda v: None) == ({"n": 2}, None)
    assert fs.get_record("actions", "A-1") is None


def test_firestore_return_numbers_unique_under_concurrency(fs):
    got, start = [], threading.Barrier(20)

    def one(i):
        start.wait()
        got.append(fs.add_return(f"K-{i}", "too small"))

    threads = [threading.Thread(target=one, args=(i,)) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(got) == [f"R-{n:04d}" for n in range(1, 21)]


def test_firestore_handoffs_numbered(fs):
    assert fs.add_handoff("s-1", "wants a human") == "H-0001"
    assert fs.add_handoff("s-2", "again") == "H-0002"
    assert fs.add_return("K-1001", "x") == "R-0001"  # separate counters
