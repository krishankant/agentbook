import sqlite3

import pytest

from kestrel.storage import SessionCorrupt, SQLiteStore, messages_from_json, messages_to_json
from kestrel.types import Message, ToolCall, ToolResult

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
    store.save_session("s-1", TRANSCRIPT)
    assert SQLiteStore(tmp_path / "sub" / "k.db").load_session("s-1") == TRANSCRIPT


def test_save_replaces_previous(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    store.save_session("s-1", TRANSCRIPT[:1])
    store.save_session("s-1", TRANSCRIPT)
    assert store.load_session("s-1") == TRANSCRIPT


def test_unknown_session_is_empty(tmp_path):
    assert SQLiteStore(tmp_path / "k.db").load_session("nope") == []


def _write_raw(path, session_id, raw):
    with sqlite3.connect(path) as db:
        db.execute("insert or replace into sessions (session_id, messages, updated_at) values (?, ?, 'x')",
                   (session_id, raw))


def test_corrupt_json_raises_session_corrupt(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    _write_raw(tmp_path / "k.db", "s-bad", "{not json")
    with pytest.raises(SessionCorrupt, match="s-bad"):
        store.load_session("s-bad")


def test_wrong_version_raises_session_corrupt(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    _write_raw(tmp_path / "k.db", "s-old", '{"v": 0, "messages": []}')
    with pytest.raises(SessionCorrupt, match="s-old"):
        store.load_session("s-old")


def test_malformed_message_raises_session_corrupt():
    with pytest.raises(SessionCorrupt, match="s-x"):
        messages_from_json('{"v": 1, "messages": [{"role": "robot"}]}', "s-x")


def test_return_and_handoff_ids_increment(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    assert store.add_return("K-1002", "strap broke") == "R-0001"
    assert store.add_return("K-1001", "too small") == "R-0002"
    assert store.add_handoff("s-1", "wants a person") == "H-0001"
