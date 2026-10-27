import pytest
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.testclient import TestClient
from starlette.requests import Request

import auth
import auth_routes
import main
import rate_limit
from rate_limit import SlidingWindowLimiter
from preferences import Preferences
from users import User

USER = User(id="u-1", name="Ada", email="ada@example.com")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# --- the limiter itself --------------------------------------------------------


def test_allows_up_to_limit_then_blocks_with_retry_after():
    clock = Clock()
    limiter = SlidingWindowLimiter(3, 60, clock)
    assert [limiter.hit("k") for _ in range(3)] == [None, None, None]
    clock.now += 20
    assert limiter.hit("k") == pytest.approx(40)  # oldest hit (t=0) expires at t=60


def test_window_slides():
    clock = Clock()
    limiter = SlidingWindowLimiter(2, 60, clock)
    limiter.hit("k")
    clock.now += 30
    limiter.hit("k")
    assert limiter.hit("k") is not None
    clock.now += 31  # first hit is now 61s old; second is 31s old
    assert limiter.hit("k") is None
    assert limiter.hit("k") is not None


def test_blocked_rejected_calls_do_not_extend_the_block():
    clock = Clock()
    limiter = SlidingWindowLimiter(1, 60, clock)
    limiter.hit("k")
    for _ in range(5):
        clock.now += 10
        assert limiter.hit("k") is not None
    clock.now += 11  # 61s after the one counted hit
    assert limiter.hit("k") is None


def test_keys_are_independent():
    limiter = SlidingWindowLimiter(1, 60, Clock())
    assert limiter.hit("a") is None
    assert limiter.hit("b") is None
    assert limiter.hit("a") is not None


def test_blocked_does_not_count_and_reset_clears():
    limiter = SlidingWindowLimiter(2, 60, Clock())
    for _ in range(10):
        assert limiter.blocked("k") is None  # checking never consumes
    limiter.record("k")
    limiter.record("k")
    assert limiter.blocked("k") is not None
    limiter.reset("k")
    assert limiter.blocked("k") is None


def test_sweep_drops_expired_keys():
    clock = Clock()
    limiter = SlidingWindowLimiter(5, 60, clock)
    for i in range(10):
        limiter.record(f"ip-{i}")
    clock.now += 61
    limiter._sweep()
    assert limiter._hits == {}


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
def fresh_limiters():
    for limiter in (
        rate_limit.login_per_ip,
        rate_limit.login_failures,
        rate_limit.register_per_ip,
        rate_limit.ws_ticket_per_user,
        rate_limit.chat_per_minute,
        rate_limit.chat_per_day,
    ):
        limiter.clear()
    main._open_sockets.clear()


@pytest.fixture
def api(monkeypatch):
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.dependency_overrides[auth.get_current_user] = lambda: USER

    async def verify(email, password):
        return USER if password == "right-password" else None

    async def create(name, email, password):
        return USER

    monkeypatch.setattr(auth_routes.user_store, "verify_credentials", verify)
    monkeypatch.setattr(auth_routes.user_store, "create_user", create)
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
    monkeypatch.setattr(rate_limit, "chat_per_minute", SlidingWindowLimiter(2, 60))
    ws = FakeWebSocket(["one", "two", "three", "four"])
    await main._run_chat_loop(ws, USER, chat_id="c1")

    assert chat == ["one", "two"]  # no agent run (no OpenAI/SerpAPI spend) for the refused ones
    types = [m["type"] for m in ws.sent]
    assert types == ["done", "done", "error", "error"]
    assert "too quickly" in ws.sent[2]["text"]


async def test_daily_cap_message_wins_and_connection_survives(chat, monkeypatch):
    monkeypatch.setattr(rate_limit, "chat_per_day", SlidingWindowLimiter(1, 86400))
    ws = FakeWebSocket(["one", "two"])
    await main._run_chat_loop(ws, USER, chat_id="c1")
    assert chat == ["one"]
    assert "today's message limit" in ws.sent[-1]["text"]


async def test_oversized_message_is_refused_and_not_counted(chat):
    ws = FakeWebSocket(["x" * (rate_limit.MAX_MESSAGE_CHARS + 1), "ok"])
    await main._run_chat_loop(ws, USER, chat_id="c1")
    assert chat == ["ok"]
    assert "too long" in ws.sent[0]["text"]
    assert rate_limit.chat_per_minute.blocked(USER.id) is None  # only the real message counted


def test_socket_cap_rejects_extra_connections_and_frees_slots(monkeypatch):
    async def get_user(websocket):
        return USER

    async def hold_open(websocket, user, chat_id):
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
