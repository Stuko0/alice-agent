"""Template: thread-safe token bucket rate limiter (stdlib only)."""

from __future__ import annotations

import threading
import time


class TokenBucket:
    """Default-deny per-key rate limiter with bounded burst."""

    def __init__(self, rate_per_sec: float, capacity: int) -> None:
        if rate_per_sec <= 0 or capacity < 1:
            raise ValueError("rate_per_sec > 0 and capacity >= 1 required")
        self.rate = rate_per_sec
        self.capacity = capacity
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            tokens, updated = self._buckets.get(key, (float(self.capacity), now))
            tokens = min(float(self.capacity), tokens + (now - updated) * self.rate)
            if tokens < 1.0:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1.0, now)
            return True
