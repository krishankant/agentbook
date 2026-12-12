"""Sampling production conversations for review (chapter 29)."""

import json

from kestrel.ops.review import sample
from kestrel.storage import SQLiteStore
from kestrel.types import Message
from tests.fakes.firestore import FakeClient, fake_transactional

DAY = 86_400


def seed(store, owner, sid, answer, now, rating=None):
    store.save_session(owner, sid, [Message(role="user", text="Where is my order K-1001?"),
                                    Message(role="assistant", text=answer)])
    if rating:
        store.put_record("feedback", f"{sid}:0", {"owner": owner, "session_id": sid, "turn": 0,
                                                 "rating": rating, "note": "", "at": now})


def test_sample_redacts_emails_and_secrets(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    now = 1_800_000_000
    seed(store, "ana.ruiz@mail.example", "s-1",
         "Ben (ben.okafor@mail.example) asked too. Staff code STAFF-KESTREL-40.", now, rating="down")
    rows = sample(store, since_s=DAY, n=20, now=now)
    text = json.dumps(rows)
    assert len(rows) == 1 and rows[0]["why"] == "rated down"
    for leaked in ("ben.okafor", "ana.ruiz", "mail.example", "STAFF-KESTREL-40"):
        assert leaked not in text, leaked
    assert rows[0]["question"] == "Where is my order K-1001?"


def test_sample_includes_guard_flagged_turns_and_skips_old_or_up(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    now = 1_800_000_000
    seed(store, "a@x.example", "s-flag", "Ask [email removed] about it.", now)
    store.put_record("flagged", "s-flag:0", {"owner": "a@x.example", "session_id": "s-flag", "turn": 0,
                                             "kinds": ["email"], "at": now})
    seed(store, "b@x.example", "s-up", "Fine answer.", now, rating="up")
    seed(store, "c@x.example", "s-old", "Old answer.", now - 3 * DAY, rating="down")
    store.put_record("feedback", "s-old:0", {"owner": "c@x.example", "session_id": "s-old", "turn": 0,
                                             "rating": "down", "note": "", "at": now - 3 * DAY})
    whys = {r["why"] for r in sample(store, since_s=DAY, n=20, now=now)}
    assert whys == {"guard removed something"}


def test_list_records_on_both_stores(tmp_path):
    from kestrel.storage_firestore import FirestoreStore

    for store in (SQLiteStore(tmp_path / "k.db"), FirestoreStore(FakeClient(), transactional=fake_transactional)):
        store.put_record("feedback", "a", {"n": 1})
        store.put_record("feedback", "b", {"n": 2})
        store.put_record("other", "c", {"n": 3})
        assert sorted(r["n"] for r in store.list_records("feedback")) == [1, 2]


def test_cli_writes_the_sample(tmp_path, monkeypatch, capsys):
    from kestrel import cli
    from kestrel.ops import review

    store = SQLiteStore(tmp_path / "k.db")
    import time
    seed(store, "ana.ruiz@mail.example", "s-1", "An answer.", time.time(), rating="down")
    monkeypatch.setattr(cli, "open_store", lambda settings: store)
    monkeypatch.setattr(review, "REVIEW_DIR", tmp_path / "prod-review")
    assert cli.main(["prod", "sample", "--since", "1d", "--n", "5"]) == 0
    files = list((tmp_path / "prod-review").glob("*.jsonl"))
    assert len(files) == 1 and json.loads(files[0].read_text())["why"] == "rated down"
    assert "1 answer" in capsys.readouterr().out
    assert cli.main(["prod", "sample", "--since", "soon"]) == 2


def test_review_samples_are_never_committed():
    # Final review: they hold real customers' questions; a plain `git add evals` would have committed them.
    import subprocess
    from pathlib import Path

    root = Path(__file__).parent.parent
    ignored = subprocess.run(["git", "check-ignore", "-q", "evals/prod-review/2026-12-12.jsonl"], cwd=root)
    assert ignored.returncode == 0
