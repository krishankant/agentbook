"""A fault injector for game days (chapter 29): makes the model slow, failing, or gone, on purpose.

KESTREL_FAULT=slow|error|unavailable wraps the real model in this. Production refuses it unless the
revision's name says gameday (check_production), so it can't reach customers by accident.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from kestrel.models.base import ChatModel, ModelUnavailable, TransientModelError
from kestrel.types import Message, ModelResponse, ToolSpec

SLOW_SECONDS = 20.0


class FaultyModel:
    def __init__(self, inner: ChatModel, mode: str, sleep: Callable[[float], None] = time.sleep) -> None:
        self.inner, self.mode, self.sleep = inner, mode, sleep

    @property
    def name(self) -> str:
        return self.inner.name

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        if self.mode == "error":  # what a provider's 500 looks like after the retries give up
            raise TransientModelError("game day: injected model error")
        if self.mode == "unavailable":
            raise ModelUnavailable("game day: injected outage")
        if self.mode == "slow":
            self.sleep(SLOW_SECONDS)
        return self.inner.complete(system, messages, tools)
