"""In-memory sliding-window rate limiting for authentication endpoints.

Process-local: every worker limits independently. That is adequate for this
single-process deployment; a shared store (e.g. Redis) would be required to
enforce a global limit across replicas.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import get_settings


class SlidingWindowLimiter:
    """Allow at most ``max_requests`` per key within ``window_seconds``."""

    def __init__(self, max_requests: int, window_seconds: float, clock=time.monotonic):
        if max_requests < 1 or window_seconds <= 0:
            raise ValueError("max_requests and window_seconds must be positive")
        self._max = max_requests
        self._window = float(window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)`` and record the hit."""
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self._window:
                hits.popleft()
            if len(hits) >= self._max:
                return False, max(0.0, self._window - (now - hits[0]))
            hits.append(now)
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_LIMITER: SlidingWindowLimiter | None = None


def get_auth_limiter() -> SlidingWindowLimiter:
    global _LIMITER
    if _LIMITER is None:
        settings = get_settings()
        _LIMITER = SlidingWindowLimiter(
            settings.auth_rate_limit_max, settings.auth_rate_limit_window_seconds
        )
    return _LIMITER


def reset_auth_limiter() -> None:
    """Drop the limiter (used by tests)."""
    global _LIMITER
    _LIMITER = None


def auth_rate_limit(request: Request) -> None:
    limiter = get_auth_limiter()
    key = request.client.host if request.client is not None else "unknown"
    allowed, retry_after = limiter.check(key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Try again later.",
            headers={"Retry-After": str(max(1, int(retry_after) + 1))},
        )
