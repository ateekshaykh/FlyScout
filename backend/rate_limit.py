"""
Sliding-window rate limiting.

Why it exists: every chat message can cost real money (OpenAI tokens plus up
to ~6 SerpAPI calls), and login/register would otherwise allow unthrottled
password guessing.

Where the counters live is shared_state.py's job: in this process's memory by
default, or in Redis when REDIS_URL is set - which makes the limits hold
across every worker and across restarts. If Redis is configured but errors,
calls fall back to in-memory counting rather than failing or going unlimited.

Two ways to use a limiter:
- hit(key): check-and-count in one atomic step (a request that is allowed counts).
- blocked(key) / record(key) / reset(key): check without counting, count
  separately - for "N FAILED attempts" style limits, where only failures
  should count and a success clears the slate.

What this can't do: a distributed attack from many IPs sails under per-IP
limits. That needs a firewall/CDN in front of the app, not app code.
"""

from __future__ import annotations

import math
import os

from fastapi import HTTPException, Request, status

import shared_state


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class SlidingWindowLimiter:
    """Allows at most `limit` events per `window_seconds` for each key.

    `name` namespaces its counters in the shared store. Pass `store` only to
    pin a specific backend (tests do); otherwise whatever shared_state has
    configured is used at call time."""

    def __init__(self, name: str, limit: int, window_seconds: float, store=None) -> None:
        self.name = name
        self.limit = limit
        self.window = window_seconds
        self._store = store

    @property
    def store(self):
        return self._store or shared_state.backends.limiter

    async def blocked(self, key: str) -> float | None:
        """Seconds until `key` may act again, or None if it may act now. Doesn't count."""
        return await self.store.blocked(self.name, key, self.limit, self.window)

    async def record(self, key: str) -> None:
        await self.store.record(self.name, key, self.window)

    async def hit(self, key: str) -> float | None:
        """Counts one event. Returns None if allowed, else seconds to wait (and doesn't count)."""
        return await self.store.hit(self.name, key, self.limit, self.window)

    async def reset(self, key: str) -> None:
        await self.store.reset(self.name, key)

    async def clear(self) -> None:
        await self.store.clear(self.name)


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
login_per_ip = SlidingWindowLimiter("login_ip", limit=10, window_seconds=5 * 60)
login_failures = SlidingWindowLimiter("login_fail", limit=5, window_seconds=15 * 60)
register_per_ip = SlidingWindowLimiter("register_ip", limit=5, window_seconds=60 * 60)
verify_email_per_ip = SlidingWindowLimiter("verify_email_ip", limit=20, window_seconds=60 * 60)
forgot_password_per_ip = SlidingWindowLimiter("forgot_ip", limit=10, window_seconds=60 * 60)
forgot_password_per_email = SlidingWindowLimiter("forgot_email", limit=3, window_seconds=60 * 60)
reset_password_per_ip = SlidingWindowLimiter("reset_ip", limit=20, window_seconds=60 * 60)
# Wrong-password attempts at deleting an account, per user: a stolen session
# token alone must not be enough to brute-force the password through this door.
delete_account_failures = SlidingWindowLimiter("delete_fail", limit=5, window_seconds=15 * 60)
change_password_failures = SlidingWindowLimiter("change_pw_fail", limit=5, window_seconds=15 * 60)
change_email_failures = SlidingWindowLimiter("change_email_fail", limit=5, window_seconds=15 * 60)
change_email_per_user = SlidingWindowLimiter("change_email", limit=5, window_seconds=60 * 60)
confirm_email_change_per_ip = SlidingWindowLimiter("confirm_email_ip", limit=20, window_seconds=60 * 60)
resend_verification_per_user = SlidingWindowLimiter("resend_verify", limit=3, window_seconds=60 * 60)
ws_ticket_per_user = SlidingWindowLimiter("ws_ticket", limit=30, window_seconds=60)

# Chat: per user, since each message can spend OpenAI + SerpAPI quota.
# Tunable via env without a code change.
CHAT_MESSAGES_PER_MINUTE = _int_env("CHAT_MESSAGES_PER_MINUTE", 15)
CHAT_MESSAGES_PER_DAY = _int_env("CHAT_MESSAGES_PER_DAY", 200)
chat_per_minute = SlidingWindowLimiter("chat_minute", limit=CHAT_MESSAGES_PER_MINUTE, window_seconds=60)
chat_per_day = SlidingWindowLimiter("chat_day", limit=CHAT_MESSAGES_PER_DAY, window_seconds=24 * 60 * 60)
MAX_MESSAGE_CHARS = _int_env("CHAT_MAX_MESSAGE_CHARS", 2000)
# Per PROCESS (each worker counts its own sockets): what actually costs money is
# messages, and those are limited globally above.
MAX_SOCKETS_PER_USER = _int_env("CHAT_MAX_SOCKETS_PER_USER", 5)
