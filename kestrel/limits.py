"""Rate limits: how often one person may ask (chapter 26).

A token bucket per person: it holds up to `burst` tokens and refills at `rate_per_min`.
Each request takes a token; with none left, the request waits (HTTP 429, Retry-After).

The buckets live in one instance's memory. With `max-instances` instances, someone whose requests
land on different instances gets up to that many times the limit: the real ceiling is
limit × max-instances. The daily spend cap (gateway.py) is the shared, hard limit.
"""

from __future__ import annotations

import threading
from collections.abc import Callable


class TokenBucket:
    def __init__(self, rate_per_min: float, burst: int, clock: Callable[[], float]) -> None:
        self.rate = rate_per_min / 60.0  # tokens per second
        self.burst = burst
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, when)
        self._lock = threading.Lock()

    def take(self, key: str) -> float:
        """0 if the request may go ahead (a token is used); else the seconds until one is free."""
        with self._lock:
            now = self.clock()
            self._forget_full(now)
            tokens, when = self._buckets.get(key, (float(self.burst), now))
            tokens = min(float(self.burst), tokens + (now - when) * self.rate)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                return 0
            self._buckets[key] = (tokens, now)
            return (1 - tokens) / self.rate

    def _forget_full(self, now: float) -> None:
        # A bucket that has refilled completely is the same as no bucket: drop it, so memory
        # holds only people who asked recently, not every visitor since the instance started.
        if len(self._buckets) < 256:
            return
        full_after = self.burst / self.rate
        self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < full_after}


def client_ip(forwarded_for: str | None, peer: str) -> str:
    """The address to rate-limit an anonymous visitor by.

    Anyone can send an X-Forwarded-For header with any addresses in it. Google's front end
    appends the address it actually saw, so only the LAST entry can be trusted. Without the
    header (running locally), the direct peer is the client.
    """
    hops = [h.strip() for h in (forwarded_for or "").split(",") if h.strip()]
    return hops[-1] if hops else peer
