"""
Where the app keeps its short-lived shared state: rate-limit counters and
single-use WebSocket tickets.

Two backends behind one interface:
- Memory (the default): per-process dicts. Fine for one worker, but a restart
  forgets everything and several workers would each count separately.
- Redis (set REDIS_URL): shared by every worker, and survives restarts, so a
  limit really is a limit for the whole deployment.

The Redis backend is wrapped in a "resilient" layer: if Redis errors at
request time, that call falls back to the in-memory store (logged), so an
outage degrades to per-process limits instead of taking sign-in and chat down
- and instead of silently switching the limits off.

Privacy: limiter keys can contain IP addresses and email addresses, so Redis
only ever sees a hash of them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger("flyscout")

try:  # redis is an optional dependency at runtime: no REDIS_URL, no import needed
    import redis.asyncio as aioredis
    from redis.exceptions import RedisError
except ImportError:  # pragma: no cover - only without the redis package installed
    aioredis = None  # type: ignore[assignment]
    RedisError = Exception  # type: ignore[assignment,misc]


# =============================================================================
# Rate-limit counters (sliding window)
# =============================================================================


class MemoryLimiterStore:
    """Per-process sliding windows. `clock` is injectable for tests."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._ops = 0

    def _live(self, ident: tuple[str, str], window: float) -> deque[float] | None:
        hits = self._hits.get(ident)
        if hits is None:
            return None
        cutoff = self._clock() - window
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if not hits:
            del self._hits[ident]
            return None
        return hits

    async def blocked(self, name: str, key: str, limit: int, window: float) -> float | None:
        hits = self._live((name, key), window)
        if hits is None or len(hits) < limit:
            return None
        return max(0.0, hits[0] + window - self._clock())

    async def record(self, name: str, key: str, window: float) -> None:
        self._hits.setdefault((name, key), deque()).append(self._clock())
        self._ops += 1
        if self._ops % 500 == 0:
            # Keys never touched again (one-off IPs) would otherwise live forever.
            for ident in list(self._hits):
                self._live(ident, window)

    async def hit(self, name: str, key: str, limit: int, window: float) -> float | None:
        retry_after = await self.blocked(name, key, limit, window)
        if retry_after is None:
            await self.record(name, key, window)
        return retry_after

    async def reset(self, name: str, key: str) -> None:
        self._hits.pop((name, key), None)

    async def clear(self, name: str | None = None) -> None:
        if name is None:
            self._hits.clear()
        else:
            for ident in [i for i in self._hits if i[0] == name]:
                del self._hits[ident]


# One atomic step per operation, so two workers can never both slip in under the
# limit. Sliding window as a sorted set: score = timestamp in ms, member unique.
# ARGV: now_ms, window_ms, limit, mode ("hit" | "blocked" | "record"), member
# Returns -1 when allowed, else the milliseconds until the oldest hit expires.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local mode = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
if mode ~= 'record' and redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local wait = tonumber(oldest[2]) + window - now
  if wait < 1 then wait = 1 end
  return math.floor(wait)
end
if mode ~= 'blocked' then
  redis.call('ZADD', key, now, ARGV[5])
  redis.call('PEXPIRE', key, window)
end
return -1
"""


def _hashed(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


class RedisLimiterStore:
    """Sliding windows in Redis, shared by every worker. Uses wall-clock time
    (`time.time`, injectable) because a monotonic clock isn't comparable
    across processes."""

    PREFIX = "flyscout:rl"

    def __init__(self, client, clock: Callable[[], float] = time.time) -> None:
        self._client = client
        self._clock = clock
        self._script = client.register_script(_SLIDING_WINDOW_LUA)

    def _key(self, name: str, key: str) -> str:
        return f"{self.PREFIX}:{name}:{_hashed(key)}"

    async def _run(self, mode: str, name: str, key: str, limit: int, window: float) -> float | None:
        now_ms = int(self._clock() * 1000)
        member = f"{now_ms}-{uuid.uuid4().hex[:10]}"
        result = await self._script(keys=[self._key(name, key)], args=[now_ms, int(window * 1000), limit, mode, member])
        return None if int(result) < 0 else int(result) / 1000

    async def blocked(self, name: str, key: str, limit: int, window: float) -> float | None:
        return await self._run("blocked", name, key, limit, window)

    async def record(self, name: str, key: str, window: float) -> None:
        await self._run("record", name, key, 0, window)

    async def hit(self, name: str, key: str, limit: int, window: float) -> float | None:
        return await self._run("hit", name, key, limit, window)

    async def reset(self, name: str, key: str) -> None:
        await self._client.delete(self._key(name, key))

    async def clear(self, name: str | None = None) -> None:
        pattern = f"{self.PREFIX}:{name}:*" if name else f"{self.PREFIX}:*"
        async for k in self._client.scan_iter(match=pattern):
            await self._client.delete(k)


class _Resilient:
    """Calls `primary`; if it raises a Redis/network error, logs it and serves
    that call from `fallback` instead. Logs at most once a minute."""

    _last_warning = 0.0

    def _degrade(self, error: Exception) -> None:
        now = time.monotonic()
        if now - _Resilient._last_warning > 60:
            _Resilient._last_warning = now
            logger.warning("Redis unavailable (%s: %s) - using in-memory state for this call", type(error).__name__, error)


class ResilientLimiterStore(_Resilient):
    def __init__(self, primary: RedisLimiterStore, fallback: MemoryLimiterStore) -> None:
        self.primary, self.fallback = primary, fallback

    async def _call(self, method: str, *args):
        try:
            return await getattr(self.primary, method)(*args)
        except (RedisError, OSError) as e:
            self._degrade(e)
            return await getattr(self.fallback, method)(*args)

    async def blocked(self, *a):
        return await self._call("blocked", *a)

    async def record(self, *a):
        return await self._call("record", *a)

    async def hit(self, *a):
        return await self._call("hit", *a)

    async def reset(self, *a):
        return await self._call("reset", *a)

    async def clear(self, *a):
        await self.fallback.clear(*a)
        return await self._call("clear", *a)


# =============================================================================
# Single-use WebSocket tickets
# =============================================================================


@dataclass(frozen=True)
class TicketClaim:
    user_id: str
    token_version: int
    jti: str | None = None  # the sign-in it was minted from, so signing out can invalidate it


class MemoryTicketStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._tickets: dict[str, tuple[TicketClaim, float]] = {}

    async def issue(self, claim: TicketClaim, ttl_seconds: int) -> str:
        now = self._clock()
        for stale in [t for t, (_, exp) in self._tickets.items() if exp <= now]:
            del self._tickets[stale]
        ticket = secrets.token_urlsafe(32)
        self._tickets[ticket] = (claim, now + ttl_seconds)
        return ticket

    async def redeem(self, ticket: str) -> TicketClaim | None:
        entry = self._tickets.pop(ticket, None)  # pop = single use
        if entry is None or entry[1] <= self._clock():
            return None
        return entry[0]

    async def clear(self) -> None:
        self._tickets.clear()


class RedisTicketStore:
    """Tickets as expiring keys. Redeeming is one atomic GETDEL, so a ticket
    can be used exactly once even when two workers race for it. Only a hash of
    the ticket is stored as the key."""

    PREFIX = "flyscout:ticket"

    def __init__(self, client) -> None:
        self._client = client

    def _key(self, ticket: str) -> str:
        return f"{self.PREFIX}:{_hashed(ticket)}"

    async def issue(self, claim: TicketClaim, ttl_seconds: int) -> str:
        ticket = secrets.token_urlsafe(32)
        value = json.dumps({"user_id": claim.user_id, "token_version": claim.token_version, "jti": claim.jti})
        await self._client.set(self._key(ticket), value, ex=ttl_seconds)
        return ticket

    async def redeem(self, ticket: str) -> TicketClaim | None:
        raw = await self._client.getdel(self._key(ticket))
        if raw is None:
            return None
        data = json.loads(raw)
        return TicketClaim(user_id=data["user_id"], token_version=int(data["token_version"]), jti=data.get("jti"))

    async def clear(self) -> None:
        async for k in self._client.scan_iter(match=f"{self.PREFIX}:*"):
            await self._client.delete(k)


class ResilientTicketStore(_Resilient):
    def __init__(self, primary: RedisTicketStore, fallback: MemoryTicketStore) -> None:
        self.primary, self.fallback = primary, fallback

    async def issue(self, claim: TicketClaim, ttl_seconds: int) -> str:
        try:
            return await self.primary.issue(claim, ttl_seconds)
        except (RedisError, OSError) as e:
            self._degrade(e)
            return await self.fallback.issue(claim, ttl_seconds)

    async def redeem(self, ticket: str) -> TicketClaim | None:
        # A ticket issued while Redis was down lives in the fallback; check it
        # first (cheap), then Redis. Each is single-use on its own.
        claim = await self.fallback.redeem(ticket)
        if claim is not None:
            return claim
        try:
            return await self.primary.redeem(ticket)
        except (RedisError, OSError) as e:
            self._degrade(e)
            return None

    async def clear(self) -> None:
        await self.fallback.clear()
        try:
            await self.primary.clear()
        except (RedisError, OSError):
            pass


# =============================================================================
# Process-wide wiring
# =============================================================================


class Backends:
    """What the rest of the app uses. Memory until configure() says otherwise."""

    def __init__(self) -> None:
        self.limiter: MemoryLimiterStore | ResilientLimiterStore = MemoryLimiterStore()
        self.tickets: MemoryTicketStore | ResilientTicketStore = MemoryTicketStore()
        self.kind = "memory"
        self._client = None


backends = Backends()


async def configure(redis_url: str | None) -> str:
    """Select the backend at startup. With no REDIS_URL: in-memory. With one:
    Redis, falling back to memory per call if it's unreachable (a failed
    startup ping is logged, not fatal - it may come up later). Returns the
    backend kind, for the startup log."""
    await close()
    if not redis_url:
        return backends.kind
    if aioredis is None:  # pragma: no cover
        logger.error("REDIS_URL is set but the 'redis' package isn't installed - using in-memory state")
        return backends.kind

    client = aioredis.from_url(redis_url)
    use_client(client)
    try:
        await client.ping()
    except (RedisError, OSError) as e:
        logger.warning("Redis at REDIS_URL isn't reachable yet (%s) - using in-memory state until it is", type(e).__name__)
    return backends.kind


def use_client(client) -> None:
    """Wire an already-built async Redis client (also how tests inject fakeredis)."""
    backends.limiter = ResilientLimiterStore(RedisLimiterStore(client), MemoryLimiterStore())
    backends.tickets = ResilientTicketStore(RedisTicketStore(client), MemoryTicketStore())
    backends.kind = "redis"
    backends._client = client


def reset() -> None:
    """Back to fresh in-memory stores, synchronously, without touching any
    Redis connection. For tests, which need a clean slate before every case."""
    backends.limiter = MemoryLimiterStore()
    backends.tickets = MemoryTicketStore()
    backends.kind = "memory"
    backends._client = None


async def close() -> None:
    client, backends._client = backends._client, None
    backends.limiter = MemoryLimiterStore()
    backends.tickets = MemoryTicketStore()
    backends.kind = "memory"
    if client is not None:
        try:
            await client.aclose()
        except Exception:  # pragma: no cover - closing a dead connection
            pass
