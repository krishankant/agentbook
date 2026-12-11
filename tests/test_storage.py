import sqlite3

import pytest

from kestrel.storage import SessionCorrupt, SQLiteStore, messages_from_json, messages_to_json
from kestrel.types import Message, ToolCall, ToolResult

ANA = "ana.ruiz@mail.example"
BEN = "ben.okafor@mail.example"

TRANSCRIPT = [
    Message("user", text="where is K-1003?"),
    Message("assistant", tool_calls=(ToolCall("c1", "lookup_order", {"order_id": "K-1003"}),)),
    Message("user", tool_results=(ToolResult("c1", '{"status": "shipped"}', is_error=False),)),
    Message("assistant", text="It has shipped."),
]


def test_json_roundtrip():
    assert messages_from_json(messages_to_json(TRANSCRIPT), "s-1") == TRANSCRIPT


def test_roundtrip_with_tool_calls(tmp_path):
    store = SQLiteStore(tmp_path / "sub" / "k.db")
    store.save_session(ANA, "s-1", TRANSCRIPT)
    assert SQLiteStore(tmp_path / "sub" / "k.db").load_session(ANA, "s-1") == TRANSCRIPT


def test_save_replaces_previous(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    store.save_session(ANA, "s-1", TRANSCRIPT[:1])
    store.save_session(ANA, "s-1", TRANSCRIPT)
    assert store.load_session(ANA, "s-1") == TRANSCRIPT


def test_unknown_session_is_empty(tmp_path):
    assert SQLiteStore(tmp_path / "k.db").load_session(ANA, "nope") == []


def _write_raw(path, session_id, raw):
    with sqlite3.connect(path) as db:
        db.execute("insert or replace into owned_sessions (owner, session_id, messages, updated_at) "
                   "values (?, ?, ?, 'x')", (ANA, session_id, raw))


def test_corrupt_json_raises_session_corrupt(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    _write_raw(tmp_path / "k.db", "s-bad", "{not json")
    with pytest.raises(SessionCorrupt, match="s-bad"):
        store.load_session(ANA, "s-bad")


def test_wrong_version_raises_session_corrupt(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    _write_raw(tmp_path / "k.db", "s-old", '{"v": 0, "messages": []}')
    with pytest.raises(SessionCorrupt, match="s-old"):
        store.load_session(ANA, "s-old")


def test_malformed_message_raises_session_corrupt():
    with pytest.raises(SessionCorrupt, match="s-x"):
        messages_from_json('{"v": 1, "messages": [{"role": "robot"}]}', "s-x")


def test_return_and_handoff_ids_increment(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    assert store.add_return("K-1002", "strap broke") == "R-0001"
    assert store.add_return("K-1001", "too small") == "R-0002"
    assert store.add_handoff("s-1", "wants a person") == "H-0001"


def test_foreign_session_is_empty_sqlite(tmp_path):
    """P4, fixed in chapter 23: a session id is found only together with its owner."""
    store = SQLiteStore(tmp_path / "k.db")
    store.save_session(ANA, "s-1", TRANSCRIPT)
    assert store.load_session(BEN, "s-1") == []


def test_same_id_two_owners_kept_apart(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    store.save_session(ANA, "s-1", TRANSCRIPT)
    store.save_session(BEN, "s-1", TRANSCRIPT[:1])
    assert store.load_session(ANA, "s-1") == TRANSCRIPT
    assert store.load_session(BEN, "s-1") == TRANSCRIPT[:1]


def _legacy_db(path):
    """A database written before chapter 23: sessions keyed by id alone."""
    with sqlite3.connect(path) as db:
        db.execute("create table sessions (session_id text primary key, messages text not null, "
                   "updated_at text not null)")
        db.execute("insert into sessions values ('s-old', ?, 'x')", (messages_to_json(TRANSCRIPT),))


def test_v1_rows_unreadable_until_migrated(tmp_path):
    _legacy_db(tmp_path / "k.db")
    store = SQLiteStore(tmp_path / "k.db")
    assert store.load_session(ANA, "s-old") == []          # nobody owns it, so nobody reads it
    assert store.legacy_sessions() == ["s-old"]
    assert store.adopt_legacy_sessions(ANA) == 1           # an explicit decision, by the operator
    assert store.load_session(ANA, "s-old") == TRANSCRIPT
    assert store.load_session(BEN, "s-old") == []
    assert store.legacy_sessions() == []


def test_records_put_get_delete(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    assert store.get_record("codes", "k1") is None
    store.put_record("codes", "k1", {"attempts": 0})
    store.put_record("codes", "k1", {"attempts": 1})
    store.put_record("actions", "k1", {"other": True})
    assert store.get_record("codes", "k1") == {"attempts": 1}
    store.delete_record("codes", "k1")
    assert store.get_record("codes", "k1") is None
    assert store.get_record("actions", "k1") == {"other": True}


def test_sqlite_update_record(tmp_path):
    from kestrel.storage import SQLiteStore

    s = SQLiteStore(tmp_path / "k.db")
    assert s.update_record("actions", "A-1", lambda v: {"n": 1}) == (None, {"n": 1})
    assert s.update_record("actions", "A-1", lambda v: {"n": v["n"] + 1}) == ({"n": 1}, {"n": 2})
    assert s.update_record("actions", "A-1", lambda v: None) == ({"n": 2}, None)
    assert s.get_record("actions", "A-1") is None


def test_open_store_picks_by_setting(tmp_path):
    from kestrel.config import load_settings
    from kestrel.storage import SQLiteStore, open_store
    from kestrel.storage_firestore import FirestoreStore
    from tests.fakes.firestore import FakeClient

    assert isinstance(open_store(load_settings({"KESTREL_DB": str(tmp_path / "k.db")})), SQLiteStore)
    fs = open_store(load_settings({"KESTREL_STORE": "firestore"}), firestore_client=FakeClient())
    assert isinstance(fs, FirestoreStore)
