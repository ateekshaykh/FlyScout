"""
In-memory sliding-window rate limiting - no extra dependency.

Why it exists: every chat message can cost real money (OpenAI tokens plus up
to ~6 SerpAPI calls), and login/register would otherwise allow unthrottled
password guessing. Limits are held in this process's memory, like the
WebSocket tickets in auth.py, so with several backend workers each one
counts separately - move to Redis before scaling out.

Two ways to use a limiter:
- hit(key): check-and-count in one step (a request that is allowed counts).
- blocked(key) / record(key) / reset(key): check without counting, count
  separately - for "N FAILED attempts" style limits, where only failures
  should count and a success clears the slate.
"""

from __future__ import annotations

import math
import os
import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class SlidingWindowLimiter:
    """Allows at most `limit` events per `window_seconds` for each key."""

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._ops = 0

    def _live(self, key: str) -> deque[float] | None:
        """The key's timestamps with expired ones dropped (None if it has none)."""
        hits = self._hits.get(key)
        if hits is None:
            return None
        cutoff = self._clock() - self.window
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if not hits:
            del self._hits[key]
            return None
        return hits

    def blocked(self, key: str) -> float | None:
        """Seconds until `key` may act again, or None if it may act now. Doesn't count."""
        hits = self._live(key)
        if hits is None or len(hits) < self.limit:
            return None
        return max(0.0, hits[0] + self.window - self._clock())

    def record(self, key: str) -> None:
        self._hits.setdefault(key, deque()).append(self._clock())
        self._ops += 1
        if self._ops % 500 == 0:
            self._sweep()

    def hit(self, key: str) -> float | None:
        """Counts one event. Returns None if allowed, else seconds to wait (and doesn't count)."""
        retry_after = self.blocked(key)
        if retry_after is None:
            self.record(key)
        return retry_after

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)

    def clear(self) -> None:
        self._hits.clear()

    def _sweep(self) -> None:
        # Keys that are never touched again would otherwise live forever
        # (e.g. one-off IPs) - drop the fully expired ones now and then.
        for key in list(self._hits):
            self._live(key)


def client_ip(request: Request) -> str:
    """The caller's IP. Behind a reverse proxy set TRUST_PROXY_HEADERS=1 so the
    left-most X-Forwarded-For entry is used - only do that when the proxy
    overwrites that header, or anyone could spoof their way past the limits."""
    if os.environ.get("TRUST_PROXY_HEADERS") == "1":
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def human_wait(seconds: float) -> str:
    seconds = max(1, math.ceil(seconds))
    if seconds < 90:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    if seconds < 5400:
        return f"{math.ceil(seconds / 60)} minutes"
    return f"{math.ceil(seconds / 3600)} hours"


def too_many_requests(retry_after: float, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"{message} Please try again in {human_wait(retry_after)}.",
        headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
    )


# --- The app's limits (module-level singletons, like the stores) ---------------

# Auth: per client IP. Failed logins are counted per (IP, email) rather than per
# email alone, so a stranger can't lock a victim out of their own account just
# by guessing at it; the per-IP cap covers one machine spraying many accounts.
login_per_ip = SlidingWindowLimiter(limit=10, window_seconds=5 * 60)
login_failures = SlidingWindowLimiter(limit=5, window_seconds=15 * 60)
register_per_ip = SlidingWindowLimiter(limit=5, window_seconds=60 * 60)
ws_ticket_per_user = SlidingWindowLimiter(limit=30, window_seconds=60)

# Chat: per user, since each message can spend OpenAI + SerpAPI quota.
# Tunable via env without a code change.
CHAT_MESSAGES_PER_MINUTE = _int_env("CHAT_MESSAGES_PER_MINUTE", 15)
CHAT_MESSAGES_PER_DAY = _int_env("CHAT_MESSAGES_PER_DAY", 200)
chat_per_minute = SlidingWindowLimiter(limit=CHAT_MESSAGES_PER_MINUTE, window_seconds=60)
chat_per_day = SlidingWindowLimiter(limit=CHAT_MESSAGES_PER_DAY, window_seconds=24 * 60 * 60)
MAX_MESSAGE_CHARS = _int_env("CHAT_MAX_MESSAGE_CHARS", 2000)
MAX_SOCKETS_PER_USER = _int_env("CHAT_MAX_SOCKETS_PER_USER", 5)
