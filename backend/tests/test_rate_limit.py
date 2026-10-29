import pytest
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.testclient import TestClient
from starlette.requests import Request

import auth
import auth_routes
import main
import rate_limit
import shared_state
from preferences import Preferences
from rate_limit import SlidingWindowLimiter
from users import User

USER = User(id="u-1", name="Ada", email="ada@example.com")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def limiter(limit, window, clock=None):
    """A limiter pinned to its own in-memory store (with a fake clock)."""
    return SlidingWindowLimiter("t", limit, window, store=shared_state.MemoryLimiterStore(clock or Clock()))


# --- the limiter API (the store behaviours themselves are in test_shared_state.py) ---


async def test_allows_up_to_limit_then_blocks_with_retry_after():
    clock = Clock()
    lim = limiter(3, 60, clock)
    assert [await lim.hit("k") for _ in range(3)] == [None, None, None]
    clock.now += 20
    assert await lim.hit("k") == pytest.approx(40)  # oldest hit (t=0) expires at t=60


async def test_blocked_does_not_count_and_reset_clears():
    lim = limiter(2, 60)
    for _ in range(10):
        assert await lim.blocked("k") is None  # checking never consumes
    await lim.record("k")
    await lim.record("k")
    assert await lim.blocked("k") is not None
    await lim.reset("k")
    assert await lim.blocked("k") is None


async def test_limiters_with_different_names_do_not_share_counters():
    store = shared_state.MemoryLimiterStore(Clock())
    a, b = SlidingWindowLimiter("a", 1, 60, store=store), SlidingWindowLimiter("b", 1, 60, store=store)
    assert await a.hit("k") is None
    assert await b.hit("k") is None  # same key, different limiter
    assert await a.hit("k") is not None
    await a.clear()
    assert await a.hit("k") is None and await b.hit("k") is not None  # clear() only touches its own


async def test_unpinned_limiters_follow_whatever_backend_is_configured():
    lim = SlidingWindowLimiter("follow", 1, 60)
    assert await lim.hit("k") is None and await lim.hit("k") is not None
    shared_state.reset()  # a new backend is picked up at call time, not import time
    assert await lim.hit("k") is None


def test_human_wait():
    assert rate_limit.human_wait(0.2) == "1 second"
    assert rate_limit.human_wait(42.1) == "43 seconds"
    assert rate_limit.human_wait(300) == "5 minutes"
    assert rate_limit.human_wait(3 * 3600) == "3 hours"


def _request(headers=None, host="9.9.9.9"):
    return Request(
        {"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()], "client": (host, 1)}
    )


def test_client_ip_ignores_forwarded_header_unless_trusted(monkeypatch):
    req = _request({"X-Forwarded-For": "1.2.3.4, 5.6.7.8"})
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    assert rate_limit.client_ip(req) == "9.9.9.9"
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "1")
    assert rate_limit.client_ip(req) == "1.2.3.4"
    assert rate_limit.client_ip(_request()) == "9.9.9.9"


# --- auth routes ---------------------------------------------------------------


@pytest.fixture(autouse=True)
def fresh_sockets():
    main._open_sockets.clear()


@pytest.fixture
def api(monkeypatch):
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.dependency_overrides[auth.get_current_user] = lambda: USER
    app.dependency_overrides[auth.get_current_session] = lambda: auth.Session(user=USER, jti="j-1")

    async def verify(email, password):
        return USER if password == "right-password" else None

    async def create(name, email, password):
        return USER

    monkeypatch.setattr(auth_routes.user_store, "verify_credentials", verify)
    async def no_email(user):
        pass

    monkeypatch.setattr(auth_routes.user_store, "create_user", create)
    monkeypatch.setattr(auth_routes, "_send_verification_email", no_email)  # these tests are about the limits
    return TestClient(app)


def _login(api, email="ada@example.com", password="wrong"):
    return api.post("/api/auth/login", json={"email": email, "password": password})


def test_login_locks_after_five_failures_for_that_account_only(api):
    assert [_login(api).status_code for _ in range(5)] == [401] * 5
    locked = _login(api)
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    assert "Too many failed sign-in attempts" in locked.json()["detail"]
    # Even the right password is refused while locked...
    assert _login(api, password="right-password").status_code == 429
    # ...but a different account from the same IP is unaffected.
    assert _login(api, email="grace@example.com").status_code == 401


def test_successful_login_clears_the_failure_count(api):
    for _ in range(4):
        _login(api)
    assert _login(api, password="right-password").status_code == 200
    assert [_login(api).status_code for _ in range(5)] == [401] * 5  # a fresh budget


def test_login_per_ip_cap_covers_many_accounts(api):
    codes = [_login(api, email=f"user{i}@example.com").status_code for i in range(12)]
    assert codes[:10] == [401] * 10
    assert codes[10:] == [429, 429]


def test_register_per_ip_cap(api):
    body = {"name": "Ada", "email": "ada@example.com", "password": "password123"}
    assert [api.post("/api/auth/register", json=body).status_code for _ in range(5)] == [201] * 5
    blocked = api.post("/api/auth/register", json=body)
    assert blocked.status_code == 429
    assert "Too many sign-ups" in blocked.json()["detail"]


def test_ws_ticket_per_user_cap(api):
    assert [api.post("/api/auth/ws-ticket").status_code for _ in range(30)] == [200] * 30
    assert api.post("/api/auth/ws-ticket").status_code == 429


# --- chat ---------------------------------------------------------------------


class FakeWebSocket:
    def __init__(self, incoming):
        self.incoming = list(incoming)
        self.sent: list[dict] = []

    async def receive_text(self):
        if not self.incoming:
            raise WebSocketDisconnect()
        return self.incoming.pop(0)

    async def send_json(self, data):
        self.sent.append(data)


class _Result:
    async def stream_events(self):
        return
        yield


@pytest.fixture
def chat(monkeypatch):
    runs = []

    async def still_valid(user, jti):
        return True

    monkeypatch.setattr(main, "session_is_valid", still_valid)

    async def get_prefs(user_id):
        return Preferences()

    async def append(*a, **k):
        pass

    def run_streamed(agent, text, **kw):
        runs.append(text)
        return _Result()

    monkeypatch.setattr(main.preference_store, "get", get_prefs)
    monkeypatch.setattr(main, "build_agent", lambda prefs: object())
    monkeypatch.setattr(main, "_safe_append_message", append)
    monkeypatch.setattr(main.Runner, "run_streamed", staticmethod(run_streamed))
    return runs


async def test_chat_messages_over_the_minute_cap_are_refused_not_run(chat, monkeypatch):
    monkeypatch.setattr(rate_limit, "chat_per_minute", SlidingWindowLimiter("chat_minute", 2, 60))
    ws = FakeWebSocket(["one", "two", "three", "four"])
    await main._run_chat_loop(ws, USER, chat_id="c1")

    assert chat == ["one", "two"]  # no agent run (no OpenAI/SerpAPI spend) for the refused ones
    types = [m["type"] for m in ws.sent]
    assert types == ["done", "done", "error", "error"]
    assert "too quickly" in ws.sent[2]["text"]


async def test_daily_cap_message_wins_and_connection_survives(chat, monkeypatch):
    monkeypatch.setattr(rate_limit, "chat_per_day", SlidingWindowLimiter("chat_day", 1, 86400))
    ws = FakeWebSocket(["one", "two"])
    await main._run_chat_loop(ws, USER, chat_id="c1")
    assert chat == ["one"]
    assert "today's message limit" in ws.sent[-1]["text"]


async def test_oversized_message_is_refused_and_not_counted(chat):
    ws = FakeWebSocket(["x" * (rate_limit.MAX_MESSAGE_CHARS + 1), "ok"])
    await main._run_chat_loop(ws, USER, chat_id="c1")
    assert chat == ["ok"]
    assert "too long" in ws.sent[0]["text"]
    assert await rate_limit.chat_per_minute.blocked(USER.id) is None  # only the real message counted


def test_socket_cap_rejects_extra_connections_and_frees_slots(monkeypatch):
    async def get_user(websocket):
        return auth.Session(user=USER, jti=None)

    async def hold_open(websocket, user, chat_id, jti=None):
        try:
            await websocket.receive_text()
        except WebSocketDisconnect:
            pass  # the real loop also treats a client disconnect as a normal end

    monkeypatch.setattr(main, "get_user_from_websocket", get_user)
    monkeypatch.setattr(main, "_run_chat_loop", hold_open)
    monkeypatch.setattr(rate_limit, "MAX_SOCKETS_PER_USER", 1)
    client = TestClient(main.app)  # no `with`: skips lifespan, so no database needed

    with client.websocket_connect("/api/ws/chat?ticket=t"):
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/api/ws/chat?ticket=t"):
                pass
        assert exc.value.code == 4429

    # The first socket closed, so its slot is free again.
    assert main._open_sockets == {}
    with client.websocket_connect("/api/ws/chat?ticket=t"):
        assert main._open_sockets == {USER.id: 1}


def test_limits_read_from_the_environment_and_fall_back_when_the_value_is_garbage(monkeypatch):
    monkeypatch.setenv("SOME_LIMIT", "7")
    assert rate_limit._int_env("SOME_LIMIT", 15) == 7
    monkeypatch.setenv("SOME_LIMIT", "lots")
    assert rate_limit._int_env("SOME_LIMIT", 15) == 15  # a typo in .env must not stop the app from booting
    monkeypatch.delenv("SOME_LIMIT")
    assert rate_limit._int_env("SOME_LIMIT", 15) == 15
