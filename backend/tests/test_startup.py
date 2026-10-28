"""App startup and shutdown (main.lifespan) and the optional tracing setup.

The lifespan test boots the REAL app against the throwaway test database
(see conftest.py) - the one code path every deploy runs and nothing else
exercised: it must connect every store, pick the right shared-state backend,
serve requests, shut down cleanly, and refuse to boot when it can't."""
import logging

import pytest
from fastapi.testclient import TestClient

import main
import shared_state
import tracing


@pytest.fixture
def boot(test_dsn, monkeypatch):
    """Env + stubs so lifespan runs for real, except the 75 MB semantic index
    (airport_lookup.load) which CI doesn't have. Returns the record of what
    happened."""
    record = {"airport_loads": 0, "flushes": 0}
    monkeypatch.setenv("DATABASE_URL", test_dsn)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(main.airport_lookup, "load", lambda *a, **k: record.__setitem__("airport_loads", record["airport_loads"] + 1))
    monkeypatch.setattr(main, "flush_tracing", lambda: record.__setitem__("flushes", record["flushes"] + 1))
    return record


STORES = lambda: (main.user_store, main.chat_store, main.preference_store)  # noqa: E731


def test_startup_connects_every_store_and_shutdown_closes_them(boot):
    assert all(s._pool is None for s in STORES())
    with TestClient(main.app) as client:
        assert boot["airport_loads"] == 1  # the airport index is loaded before serving
        assert all(s._pool is not None for s in STORES())
        assert client.get("/").json()["status"] == "ok"
    assert all(s._pool is None for s in STORES())  # closed again
    assert boot["flushes"] == 1  # buffered traces are flushed on the way out
    assert shared_state.backends.kind == "memory"  # shared state released too


def test_without_redis_url_rate_limits_and_tickets_stay_in_memory(boot, caplog):
    with caplog.at_level(logging.INFO, logger="flyscout"):
        with TestClient(main.app):
            assert shared_state.backends.kind == "memory"
    assert any("rate limits and tickets in memory" in r.message for r in caplog.records)


def test_with_redis_url_shared_state_switches_to_redis_and_is_released_on_shutdown(boot, monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")  # unreachable on purpose: must still boot, degraded
    with TestClient(main.app):
        assert shared_state.backends.kind == "redis"
    assert shared_state.backends.kind == "memory"


def test_the_booted_app_serves_real_database_backed_requests(boot):
    """Routers, CORS and the connected stores are all wired together."""
    with TestClient(main.app) as client:
        email = "boot-check@example.com"
        r = client.post("/api/auth/register", json={"name": "Boot", "email": email, "password": "correct-horse-battery"})
        assert r.status_code == 201
        token = r.json()["access_token"]
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["email"] == email
        assert client.get("/api/chats", headers={"Authorization": f"Bearer {token}"}).json() == []

        preflight = client.options(
            "/api/auth/login",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"},
        )
        assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"  # the dev frontend is allowed
        blocked = client.options(
            "/api/auth/login",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        assert "access-control-allow-origin" not in blocked.headers  # other origins aren't


def test_the_app_refuses_to_boot_when_the_airport_index_is_stale(boot, monkeypatch):
    def stale(*a, **k):
        raise RuntimeError("airport_index.npz is out of date - re-run scripts/build_airport_index.py")

    monkeypatch.setattr(main.airport_lookup, "load", stale)
    with pytest.raises(RuntimeError, match="out of date"):
        with TestClient(main.app):
            pass
    assert all(s._pool is None for s in STORES())  # nothing half-connected was left behind


def test_the_app_refuses_to_boot_without_a_reachable_database(boot, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/none")
    with pytest.raises(OSError):
        with TestClient(main.app):
            pass


# --- tracing -------------------------------------------------------------------------


class FakeLangfuse:
    def __init__(self, auth_ok=True):
        self.auth_ok = auth_ok
        self.flushed = 0

    def auth_check(self):
        return self.auth_ok

    def flush(self):
        self.flushed += 1


@pytest.fixture
def traced(monkeypatch):
    """Real instrumentor/langfuse modules with their side effects stubbed."""
    import langfuse
    import openinference.instrumentation.openai_agents as oia

    state = {"instrumented": 0, "client": FakeLangfuse()}
    monkeypatch.setattr(oia.OpenAIAgentsInstrumentor, "instrument", lambda self, **k: state.__setitem__("instrumented", state["instrumented"] + 1))
    monkeypatch.setattr(langfuse, "get_client", lambda: state["client"])
    monkeypatch.setattr(tracing, "_langfuse_client", None)
    return state


def test_tracing_is_off_without_keys(traced, monkeypatch, caplog):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    with caplog.at_level(logging.INFO, logger="flyscout"):
        tracing.setup_tracing()
    assert traced["instrumented"] == 0 and tracing._langfuse_client is None
    assert any("tracing disabled" in r.message for r in caplog.records)


def test_tracing_needs_both_keys(traced, monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    tracing.setup_tracing()
    assert traced["instrumented"] == 0  # one key isn't enough to turn it on


def test_tracing_turns_on_with_both_keys(traced, monkeypatch, caplog):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    with caplog.at_level(logging.INFO, logger="flyscout"):
        tracing.setup_tracing()
    assert traced["instrumented"] == 1
    assert tracing._langfuse_client is traced["client"]
    assert any("tracing enabled (auth OK)" in r.message for r in caplog.records)


def test_tracing_with_bad_credentials_warns_but_the_app_still_runs(traced, monkeypatch, caplog):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-wrong")
    traced["client"] = FakeLangfuse(auth_ok=False)
    with caplog.at_level(logging.WARNING, logger="flyscout"):
        tracing.setup_tracing()  # must not raise
    assert any("auth_check() failed" in r.message for r in caplog.records)
    assert tracing._langfuse_client is traced["client"]  # still flushed at shutdown, harmlessly


def test_flush_tracing_flushes_only_when_tracing_is_on(traced, monkeypatch):
    tracing.flush_tracing()  # tracing off: a no-op, not an error
    monkeypatch.setattr(tracing, "_langfuse_client", traced["client"])
    tracing.flush_tracing()
    assert traced["client"].flushed == 1
