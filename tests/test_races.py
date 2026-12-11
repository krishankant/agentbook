"""Two servers sharing one store (chapter 25): the races chapter 23 left open.

Each test gives two "instances" their own store object on one database, and makes both read before
either writes, which is the moment a real race happens.
"""

import threading

from kestrel.security.approval import PendingActions
from kestrel.shop import Shop
from kestrel.storage import SQLiteStore
from kestrel.web.auth import Codes

ANA = "ana.ruiz@mail.example"


class BothReadFirst(SQLiteStore):
    """get_record waits until the other instance has read too (or 1 s passes)."""

    def __init__(self, path, barrier):
        super().__init__(path)
        self.barrier = barrier

    def get_record(self, kind, key):
        value = super().get_record(kind, key)
        try:
            self.barrier.wait(timeout=1)
        except threading.BrokenBarrierError:
            pass
        return value


def _both(fn_a, fn_b):
    out = [None, None]
    ts = [threading.Thread(target=lambda: out.__setitem__(0, fn_a())),
          threading.Thread(target=lambda: out.__setitem__(1, fn_b()))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def test_confirm_on_two_instances_starts_one_return(tmp_path):
    import sqlite3

    path, barrier, shop = tmp_path / "k.db", threading.Barrier(2), Shop.load()
    a, b = BothReadFirst(path, barrier), BothReadFirst(path, barrier)
    a.put_record("actions", "A-1", {
        "owner": ANA, "customer": ANA, "session_id": "s-1234abcd", "status": "pending", "text": "",
        "call": {"id": "c1", "name": "start_return", "arguments": {"order_id": "K-1001", "reason": "too small"}}})
    first, second = _both(lambda: PendingActions(a, shop).confirm("A-1", ANA),
                          lambda: PendingActions(b, shop).confirm("A-1", ANA))
    with sqlite3.connect(path) as db:
        assert db.execute("select count(*) from returns").fetchone()[0] == 1
    assert "R-0001" in (first["text"] + second["text"])


def test_wrong_codes_on_two_instances_both_count(tmp_path):
    path, barrier = tmp_path / "k.db", threading.Barrier(2)
    a, b = BothReadFirst(path, barrier), BothReadFirst(path, barrier)
    sent = []
    secret, now = b"s" * 32, (lambda: 1000.0)
    Codes(a, secret, {ANA}, now=now, outbox=lambda e, c: sent.append(c)).issue(ANA)
    wrong = "000000" if sent[0] != "000000" else "111111"
    _both(lambda: Codes(a, secret, {ANA}, now=now).verify(ANA, wrong),
          lambda: Codes(b, secret, {ANA}, now=now).verify(ANA, wrong))
    key = Codes(a, secret, {ANA}, now=now)._key(ANA)
    assert SQLiteStore(path).get_record("codes", key)["attempts"] == 2
