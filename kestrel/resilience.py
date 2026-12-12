"""Retries for model calls: only what is safe to repeat, and never past the deadline.

A model call is safe to repeat: it reads the conversation and changes nothing.
A tool call is not (a return started twice is two returns), so retries live
here, around the model, and never around a tool.

The web service makes one RetryingModel per request. Its deadline starts at
the first call, so every retry in that request shares one time budget.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

from kestrel.models.base import ChatModel, TransientModelError
from kestrel.types import Message, ModelResponse, ToolSpec


MIN_ATTEMPT_SECONDS = 1.0  # never start a call with less time than this left


class RetryingModel:
    def __init__(self, inner: ChatModel, attempts: int = 3, base: float = 0.5, cap: float = 8.0,
                 deadline: float = 45.0, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, rand: Callable[[], float] = random.random) -> None:
        self.inner = inner
        self.attempts = attempts
        self.base = base
        self.cap = cap
        self.deadline = deadline
        self._sleep = sleep
        self._clock = clock
        self._rand = rand
        self._started: float | None = None

    @property
    def name(self) -> str:
        return self.inner.name

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        if self._started is None:
            self._started = self._clock()
        for attempt in range(self.attempts):
            if hasattr(self.inner, "call_timeout"):
                # The deadline bounds each attempt too, not just the sleeps between them (final review):
                # an adapter's own timeout (120 s) would outlast Cloud Run's 60.
                self.inner.call_timeout = max(MIN_ATTEMPT_SECONDS, self.deadline - (self._clock() - self._started))
            try:
                return self.inner.complete(system, messages, tools)
            except TransientModelError:
                # Full jitter: a random wait up to the exponential backoff, so clients
                # that failed together don't all retry at the same moment.
                wait = min(self.cap, self.base * 2 ** attempt) * self._rand()
                last_try = attempt == self.attempts - 1
                if last_try or self._clock() + wait - self._started > self.deadline - MIN_ATTEMPT_SECONDS:
                    raise
                self._sleep(wait)
        raise AssertionError("unreachable")
