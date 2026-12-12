"""The model gateway: a daily spend cap, cost per call, fallback (chapter 26)."""

import pytest

from kestrel.gateway import BudgetExhausted, GatewayModel, Prices, SpendMeter
from kestrel.models.base import ModelUnavailable, TransientModelError
from kestrel.storage import SQLiteStore
from kestrel.types import Message, ModelResponse, Usage

PRICES = Prices(input_per_mtok=0.15, output_per_mtok=0.60)


class Fixed:
    name = "fixed"

    def __init__(self, usage=Usage(1000, 200), error=None):
        self.usage, self.error, self.calls = usage, error, 0

    def complete(self, system, messages, tools):
        self.calls += 1
        if self.error:
            raise self.error
        return ModelResponse(Message(role="assistant", text="ok"), "end_turn", self.usage)


def meter(tmp_path, day="2026-12-12"):
    return SpendMeter(SQLiteStore(tmp_path / "k.db"), today=lambda: day)


def test_cost_of_a_call():
    # 1,000 input tokens at $0.15 per million, plus 200 output at $0.60 per million
    assert PRICES.cost(Usage(1000, 200)) == pytest.approx(0.00015 + 0.00012)


def test_spend_is_added_after_each_call(tmp_path):
    m = meter(tmp_path)
    g = GatewayModel(Fixed(), m, PRICES, cap_usd=1.0)
    g.complete("s", [], [])
    g.complete("s", [], [])
    assert m.spent() == pytest.approx(2 * 0.00027)


def test_spend_cap_stops_calls_before_not_after(tmp_path):
    m = meter(tmp_path)
    inner = Fixed()
    g = GatewayModel(inner, m, PRICES, cap_usd=0.0005)
    g.complete("s", [], [])           # 0.00027 spent: under the cap
    g.complete("s", [], [])           # starts under the cap, ends over it: 0.00054
    with pytest.raises(BudgetExhausted):
        g.complete("s", [], [])       # refused before calling
    assert inner.calls == 2
    assert m.spent() - 0.0005 <= PRICES.cost(Usage(1000, 200))  # overshoot: at most one call


def test_spend_resets_each_day(tmp_path):
    day = ["2026-12-12"]
    store = SQLiteStore(tmp_path / "k.db")
    m = SpendMeter(store, today=lambda: day[0])
    g = GatewayModel(Fixed(), m, PRICES, cap_usd=0.0002)
    g.complete("s", [], [])           # starts at 0, ends at 0.00027: over the cap
    with pytest.raises(BudgetExhausted):
        g.complete("s", [], [])
    day[0] = "2026-12-13"
    g.complete("s", [], [])


def test_spend_shared_across_two_meters_on_one_store(tmp_path):
    store = SQLiteStore(tmp_path / "k.db")
    a, b = SpendMeter(store, today=lambda: "d"), SpendMeter(store, today=lambda: "d")
    GatewayModel(Fixed(), a, PRICES, cap_usd=1).complete("s", [], [])
    GatewayModel(Fixed(), b, PRICES, cap_usd=1).complete("s", [], [])
    assert a.spent() == b.spent() == pytest.approx(2 * 0.00027)


def test_fallback_on_unavailable_only(tmp_path):
    m = meter(tmp_path)
    backup = Fixed(usage=Usage(10, 10))
    down = GatewayModel(Fixed(error=ModelUnavailable("down")), m, PRICES, cap_usd=1, fallback=backup)
    assert down.complete("s", [], []).message.text == "ok" and backup.calls == 1
    busy = GatewayModel(Fixed(error=TransientModelError("429")), m, PRICES, cap_usd=1, fallback=backup)
    with pytest.raises(TransientModelError):  # left to the retry layer, not switched
        busy.complete("s", [], [])
    assert backup.calls == 1


def test_gateway_keeps_inner_name(tmp_path):
    assert GatewayModel(Fixed(), meter(tmp_path), PRICES, cap_usd=1).name == "fixed"


def test_one_warning_when_spend_passes_80_percent(tmp_path, capsys):
    import json

    m = meter(tmp_path)
    g = GatewayModel(Fixed(), m, PRICES, cap_usd=0.001)   # each call 0.00027: 80% (0.0008) is passed on call 3
    for _ in range(3):
        g.complete("s", [], [])
    warnings = [json.loads(l) for l in capsys.readouterr().out.splitlines() if "spend_warning" in l]
    assert len(warnings) == 1 and warnings[0]["severity"] == "WARNING"
    assert warnings[0]["cost_usd"] == pytest.approx(0.00081)
