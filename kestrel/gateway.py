"""The model gateway: every model call goes through here (chapter 26).

It knows what each call cost, keeps a daily total that every instance shares, refuses to start
a call once today's total has reached the cap, and can switch to a fallback model when the
main one is down.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from kestrel.models.base import ChatModel, ModelUnavailable
from kestrel.telemetry import log_event
from kestrel.types import Message, ModelResponse, ToolSpec, Usage


WARN_AT = 0.8  # share of the daily cap at which a warning is logged


class BudgetExhausted(ModelUnavailable):
    """Today's model spending has reached the cap; no more calls until tomorrow (UTC).

    A kind of "unavailable": the agent loop passes it up instead of apologising for it.
    """


@dataclass(frozen=True)
class Prices:
    input_per_mtok: float   # dollars per million input tokens
    output_per_mtok: float  # dollars per million output tokens

    def cost(self, usage: Usage) -> float:
        return (usage.input_tokens * self.input_per_mtok + usage.output_tokens * self.output_per_mtok) / 1_000_000


def utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class SpendMeter:
    """Today's spending, kept in the store so every instance adds to the same total."""

    def __init__(self, store, today: Callable[[], str] = utc_day) -> None:
        self.store, self.today = store, today

    def spent(self) -> float:
        record = self.store.get_record("spend", self.today())
        return record["usd"] if record else 0.0

    def add(self, usd: float) -> float:
        _, after = self.store.update_record(
            "spend", self.today(), lambda r: {"usd": (r["usd"] if r else 0.0) + usd})
        return after["usd"]


class GatewayModel:
    def __init__(self, inner: ChatModel, meter: SpendMeter, prices: Prices, cap_usd: float,
                 fallback: ChatModel | None = None) -> None:
        self.inner, self.meter, self.prices, self.cap = inner, meter, prices, cap_usd
        self.fallback = fallback

    @property
    def name(self) -> str:
        return self.inner.name

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        # Checked BEFORE the call: a call that has started can't be stopped halfway, so the
        # total can pass the cap by at most one call's cost, never by more.
        if self.meter.spent() >= self.cap:
            raise BudgetExhausted(f"today's model spending has reached the ${self.cap:.2f} cap")
        try:
            response = self.inner.complete(system, messages, tools)
        except ModelUnavailable:
            if self.fallback is None:
                raise
            response = self.fallback.complete(system, messages, tools)  # priced the same: a safe overestimate
        cost = self.prices.cost(response.usage)
        total = self.meter.add(cost)
        # Chapter 27: one warning when today's total first passes 80% of the cap; an alert watches for it.
        if total - cost < WARN_AT * self.cap <= total:
            log_event("spend_warning", severity="WARNING", cost_usd=round(total, 6))
        return response
