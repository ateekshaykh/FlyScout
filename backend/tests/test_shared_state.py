"""The two backends for rate-limit counters and WebSocket tickets.

The limiter behaviour suite runs against BOTH the in-memory store and the
Redis store (against fakeredis, and against a real Redis too when REDIS_URL
is set - as in CI), so they can't drift apart. The Redis-only properties
that matter for a multi-worker deployment follow: shared between workers,
survives a restart, no plaintext IPs/emails, single-use tickets under a race,
and graceful fallback when Redis is down."""
import asyncio
import json
import os

import pytest
import redis.exceptions
from fakeredis import FakeAsyncRedis

import shared_state
from shared_state import (
    MemoryLimiterStore,
    MemoryTicketStore,
    RedisLimiterStore,
    RedisTicketStore,
    ResilientLimiterStore,
    ResilientTicketStore,
    TicketClaim,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# --- one behaviour suite, every backend -----------------------------------------------


def _real_redis_url():
    return os.environ.get("REDIS_URL")


@pytest.fixture(params=["memory", "redis-fake"] + (["redis-real"] if _real_redis_url() else []))
async def backend(request):
    """(limiter store, fake clock) for each backend, all driven by one clock."""
    clock = Clock()
    if request.param == "memory":
        yield MemoryLimiterStore(clock), clock
        return
    if request.param == "redis-fake":
        client = FakeAsyncRedis()
    else:
        import redis.asyncio as aioredis

        client = aioredis.from_url(_real_redis_url())
        try:
            await client.ping()
        except Exception:
            pytest.skip("REDIS_URL set but Redis isn't reachable")
    store = RedisLimiterStore(client, clock=clock)
    await store.clear()
    yield store, clock
    await store.clear()
    await client.aclose()


async def test_allows_up_to_the_limit_then_reports_the_wait(backend):
    store, clock = backend
    assert [await store.hit("t", "k", 3, 60) for _ in range(3)] == [None, None, None]
    clock.now += 20
    assert await store.hit("t", "k", 3, 60) == pytest.approx(40, abs=0.01)  # first hit (t=0) expires at t=60


async def test_the_window_slides(backend):
    store, clock = backend
    await store.hit("t", "k", 2, 60)
    clock.now += 30
    await store.hit("t", "k", 2, 60)
    assert await store.hit("t", "k", 2, 60) is not None
    clock.now += 31  # the first hit is 61s old, the second 31s
    assert await store.hit("t", "k", 2, 60) is None
    assert await store.hit("t", "k", 2, 60) is not None


async def test_rejected_attempts_do_not_extend_the_block(backend):
    store, clock = backend
    await store.hit("t", "k", 1, 60)
    for _ in range(5):
        clock.now += 10
        assert await store.hit("t", "k", 1, 60) is not None
    clock.now += 11  # 61s after the one counted hit
    assert await store.hit("t", "k", 1, 60) is None


async def test_keys_and_names_are_independent(backend):
    store, _ = backend
    assert await store.hit("a", "k", 1, 60) is None
    assert await store.hit("a", "other", 1, 60) is None
    assert await store.hit("b", "k", 1, 60) is None
    assert await store.hit("a", "k", 1, 60) is not None


async def test_blocked_never_counts_and_reset_clears(backend):
    store, _ = backend
    for _ in range(10):
        assert await store.blocked("t", "k", 2, 60) is None
    await store.record("t", "k", 60)
    await store.record("t", "k", 60)
    assert await store.blocked("t", "k", 2, 60) is not None
    await store.reset("t", "k")
    assert await store.blocked("t", "k", 2, 60) is None


async def test_clear_by_name_leaves_other_limiters_alone(backend):
    store, _ = backend
    await store.hit("a", "k", 1, 60)
    await store.hit("b", "k", 1, 60)
    await store.clear("a")
    assert await store.hit("a", "k", 1, 60) is None
    assert await store.hit("b", "k", 1, 60) is not None
    await store.clear()
    assert await store.hit("b", "k", 1, 60) is None


async def test_concurrent_hits_never_exceed_the_limit(backend):
    store, _ = backend
    results = await asyncio.gather(*(store.hit("t", "k", 5, 60) for _ in range(40)))
    assert sum(r is None for r in results) == 5  # exactly the limit got through


# --- Redis-only properties ------------------------------------------------------------


async def test_two_workers_share_one_count_and_a_restart_does_not_reset_it():
    server = FakeAsyncRedis()
    clock = Clock()
    worker_a, worker_b = RedisLimiterStore(server, clock=clock), RedisLimiterStore(server, clock=clock)
    assert await worker_a.hit("login", "1.2.3.4", 2, 300) is None
    assert await worker_b.hit("login", "1.2.3.4", 2, 300) is None  # a different worker sees worker A's hit
    assert await worker_a.hit("login", "1.2.3.4", 2, 300) is not None

    restarted = RedisLimiterStore(server, clock=clock)  # a brand-new process, same Redis
    assert await restarted.hit("login", "1.2.3.4", 2, 300) is not None


async def test_redis_never_sees_plaintext_ips_or_emails():
    server = FakeAsyncRedis()
    store = RedisLimiterStore(server, clock=Clock())
    await store.hit("login_fail", "203.0.113.7|ada@example.com", 5, 900)
    keys = [k.decode() async for k in server.scan_iter(match="*")]
    assert len(keys) == 1 and keys[0].startswith("flyscout:rl:login_fail:")
    assert "203.0.113.7" not in keys[0] and "ada@example.com" not in keys[0]


async def test_counters_expire_on_their_own():
    server = FakeAsyncRedis()
    store = RedisLimiterStore(server, clock=Clock())
    await store.hit("t", "k", 5, 60)
    [key] = [k async for k in server.scan_iter(match="*")]
    assert 0 < await server.pttl(key) <= 60_000  # no key lives forever, so nothing needs sweeping


# --- tickets ---------------------------------------------------------------------------


CLAIM = TicketClaim(user_id="u-1", token_version=3)


@pytest.fixture(params=["memory", "redis-fake"])
def tickets(request):
    return MemoryTicketStore() if request.param == "memory" else RedisTicketStore(FakeAsyncRedis())


async def test_a_ticket_redeems_once_with_its_claim(tickets):
    ticket = await tickets.issue(CLAIM, 30)
    assert len(ticket) >= 40  # unguessable
    assert await tickets.redeem(ticket) == CLAIM
    assert await tickets.redeem(ticket) is None  # single use


async def test_a_ticket_carries_the_sign_in_it_was_minted_from(tickets):
    claim = TicketClaim(user_id="u-1", token_version=3, jti="abc123")
    assert await tickets.redeem(await tickets.issue(claim, 30)) == claim


async def test_unknown_tickets_are_refused(tickets):
    assert await tickets.redeem("nope") is None
    assert await tickets.redeem("") is None


async def test_tickets_are_distinct(tickets):
    assert len({await tickets.issue(CLAIM, 30) for _ in range(20)}) == 20


async def test_memory_tickets_expire():
    now = [100.0]
    store = MemoryTicketStore(clock=lambda: now[0])
    ticket = await store.issue(CLAIM, 30)
    now[0] += 31
    assert await store.redeem(ticket) is None


async def test_redis_tickets_expire():
    server = FakeAsyncRedis()
    store = RedisTicketStore(server)
    ticket = await store.issue(CLAIM, 1)
    [key] = [k async for k in server.scan_iter(match="*")]
    assert 0 < await server.ttl(key) <= 1
    await asyncio.sleep(1.1)
    assert await store.redeem(ticket) is None


async def test_redis_ticket_is_single_use_even_when_two_workers_race_for_it():
    server = FakeAsyncRedis()
    issuing = RedisTicketStore(server)
    ticket = await issuing.issue(CLAIM, 30)
    racers = [RedisTicketStore(server) for _ in range(10)]  # ten workers redeem simultaneously
    results = await asyncio.gather(*(r.redeem(ticket) for r in racers))
    assert [r for r in results if r is not None] == [CLAIM]  # exactly one wins


async def test_redis_stores_only_a_hash_of_the_ticket_and_no_email():
    server = FakeAsyncRedis()
    ticket = await RedisTicketStore(server).issue(CLAIM, 30)
    [key] = [k.decode() async for k in server.scan_iter(match="*")]
    assert ticket not in key
    stored = json.loads(await server.get(key))
    assert stored == {"user_id": "u-1", "token_version": 3, "jti": None}  # no name/email in Redis


# --- fallback when Redis is down ------------------------------------------------------


class DownRedis:
    """Every operation fails the way a dead connection does."""

    def register_script(self, script):
        async def run(*a, **k):
            raise redis.exceptions.ConnectionError("connection refused")

        return run

    def scan_iter(self, *a, **k):
        async def gen():
            raise redis.exceptions.ConnectionError("connection refused")
            yield  # pragma: no cover - makes this an async generator

        return gen()

    def __getattr__(self, name):
        async def fail(*a, **k):
            raise redis.exceptions.ConnectionError("connection refused")

        return fail


async def test_limiter_falls_back_to_memory_when_redis_errors():
    store = ResilientLimiterStore(RedisLimiterStore(DownRedis()), MemoryLimiterStore(Clock()))
    assert await store.hit("t", "k", 1, 60) is None
    assert await store.hit("t", "k", 1, 60) is not None  # still limited (per process), not silently unlimited
    await store.reset("t", "k")
    assert await store.hit("t", "k", 1, 60) is None
    await store.clear()  # must not raise either


async def test_limiter_uses_redis_again_once_it_recovers():
    clock = Clock()
    flaky = RedisLimiterStore(FakeAsyncRedis(), clock=clock)
    store = ResilientLimiterStore(flaky, MemoryLimiterStore(clock))
    assert await store.hit("t", "k", 1, 60) is None
    assert await store.hit("t", "k", 1, 60) is not None
    assert await flaky.hit("t", "k", 1, 60) is not None  # that count really lives in Redis


async def test_tickets_fall_back_to_memory_when_redis_errors():
    store = ResilientTicketStore(RedisTicketStore(DownRedis()), MemoryTicketStore())
    ticket = await store.issue(CLAIM, 30)  # issued while Redis is down...
    assert await store.redeem(ticket) == CLAIM  # ...and still redeemable
    assert await store.redeem(ticket) is None
    assert await store.redeem("never-issued") is None  # a Redis error on redeem is a refusal, not a crash


async def test_a_ticket_issued_in_redis_redeems_through_the_resilient_store():
    server = FakeAsyncRedis()
    store = ResilientTicketStore(RedisTicketStore(server), MemoryTicketStore())
    ticket = await store.issue(CLAIM, 30)
    assert await store.redeem(ticket) == CLAIM
    assert await store.redeem(ticket) is None


# --- wiring -----------------------------------------------------------------------------


async def test_configure_without_a_url_stays_in_memory():
    assert await shared_state.configure(None) == "memory"
    assert isinstance(shared_state.backends.limiter, MemoryLimiterStore)


async def test_configure_with_an_unreachable_redis_still_starts_and_keeps_limiting(caplog):
    kind = await shared_state.configure("redis://127.0.0.1:1/0")  # nothing listens on port 1
    try:
        assert kind == "redis"  # wired for Redis, degraded to memory per call while it's down
        assert any("isn't reachable" in r.message for r in caplog.records)
        assert await shared_state.backends.limiter.hit("t", "k", 1, 60) is None
        assert await shared_state.backends.limiter.hit("t", "k", 1, 60) is not None
        ticket = await shared_state.backends.tickets.issue(CLAIM, 30)
        assert await shared_state.backends.tickets.redeem(ticket) == CLAIM
    finally:
        await shared_state.close()
    assert shared_state.backends.kind == "memory"


async def test_use_client_and_close_switch_backends():
    shared_state.use_client(FakeAsyncRedis())
    assert shared_state.backends.kind == "redis"
    assert isinstance(shared_state.backends.limiter, ResilientLimiterStore)
    await shared_state.close()
    assert shared_state.backends.kind == "memory"
    assert isinstance(shared_state.backends.tickets, MemoryTicketStore)


async def test_the_apps_limiters_and_tickets_really_use_redis_when_configured():
    """End to end through rate_limit and auth, not just the stores."""
    import auth
    import rate_limit
    from users import User

    server = FakeAsyncRedis()
    shared_state.use_client(server)
    await rate_limit.login_per_ip.hit("9.9.9.9")
    ticket = await auth.issue_ws_ticket(User(id="u-1", name="A", email="a@example.com", token_version=2))
    keys = sorted([k.decode() async for k in server.scan_iter(match="*")])
    assert any(k.startswith("flyscout:rl:login_ip:") for k in keys)
    assert any(k.startswith("flyscout:ticket:") for k in keys)
    assert ticket not in "".join(keys)


# --- housekeeping and the remaining fallback paths ---------------------------------------------


async def test_memory_limiter_sweeps_keys_that_are_never_seen_again():
    clock = Clock()
    store = MemoryLimiterStore(clock)
    for i in range(499):
        await store.record("t", f"one-off-ip-{i}", 60)  # visitors who never come back
    clock.now += 61
    await store.record("t", "fresh", 60)  # the 500th write triggers the sweep
    assert set(store._hits) == {("t", "fresh")}  # memory doesn't grow without bound


async def test_memory_tickets_purge_expired_ones_when_new_ones_are_issued():
    now = [100.0]
    store = MemoryTicketStore(clock=lambda: now[0])
    stale = await store.issue(CLAIM, 30)
    now[0] += 31
    await store.issue(CLAIM, 30)
    assert len(store._tickets) == 1 and await store.redeem(stale) is None


async def test_clearing_ticket_stores():
    memory = MemoryTicketStore()
    ticket = await memory.issue(CLAIM, 30)
    await memory.clear()
    assert await memory.redeem(ticket) is None

    server = FakeAsyncRedis()
    redis_store = RedisTicketStore(server)
    ticket = await redis_store.issue(CLAIM, 30)
    await redis_store.clear()
    assert await redis_store.redeem(ticket) is None


async def test_resilient_stores_survive_every_operation_while_redis_is_down():
    limiter = ResilientLimiterStore(RedisLimiterStore(DownRedis()), MemoryLimiterStore(Clock()))
    assert await limiter.blocked("t", "k", 1, 60) is None
    await limiter.record("t", "k", 60)
    assert await limiter.blocked("t", "k", 1, 60) is not None  # counted in the fallback

    tickets = ResilientTicketStore(RedisTicketStore(DownRedis()), MemoryTicketStore())
    ticket = await tickets.issue(CLAIM, 30)
    await tickets.clear()  # Redis is dead: clearing must still work, and not raise
    assert await tickets.redeem(ticket) is None
