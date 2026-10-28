import os
import sys
from pathlib import Path

import pytest

# Backend modules import each other as top-level names (`from users import User`).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Never a real secret - just enough for auth.py to sign/verify test tokens.
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-not-for-real-use")


@pytest.fixture(autouse=True)
def fresh_shared_state():
    """Every test starts with empty in-memory rate-limit counters and tickets."""
    import shared_state

    shared_state.reset()
    yield
    shared_state.reset()


# --- Postgres-backed tests ------------------------------------------------------
# These run against a throwaway database (flyscout_test), created fresh from
# schema.sql for the test session and dropped afterwards - never the dev data.
# The server comes from TEST_DATABASE_URL, else DATABASE_URL (env or
# backend/.env); if no Postgres is reachable the DB tests are skipped, so the
# rest of the suite still runs anywhere.

import asyncio
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DB_NAME = "flyscout_test"


def _server_dsn() -> str | None:
    dsn = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if dsn:
        return dsn
    from dotenv import dotenv_values

    return dotenv_values(BACKEND_DIR / ".env").get("DATABASE_URL")


@pytest.fixture(scope="session")
def test_dsn():
    import asyncpg

    server = _server_dsn()
    if not server:
        pytest.skip("no DATABASE_URL / TEST_DATABASE_URL - skipping Postgres-backed tests")
    parts = urlsplit(server)
    test_dsn = urlunsplit(parts._replace(path=f"/{TEST_DB_NAME}"))
    schema = (BACKEND_DIR / "schema.sql").read_text(encoding="utf-8")

    async def setup():
        admin = await asyncpg.connect(server)
        try:
            await admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            await admin.execute(f"CREATE DATABASE {TEST_DB_NAME}")
        finally:
            await admin.close()
        conn = await asyncpg.connect(test_dsn)
        try:
            await conn.execute(schema)
            await conn.execute(schema)  # re-running must be safe (it's how existing databases get upgraded)
        finally:
            await conn.close()

    async def teardown():
        admin = await asyncpg.connect(server)
        try:
            await admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
        finally:
            await admin.close()

    try:
        asyncio.run(setup())
    except (OSError, asyncpg.PostgresError) as e:
        pytest.skip(f"Postgres not reachable ({type(e).__name__}) - skipping Postgres-backed tests")
    yield test_dsn
    asyncio.run(teardown())


@pytest.fixture
async def db(test_dsn, monkeypatch):
    """Fresh, connected user/chat/preference stores on an empty database."""
    import functools

    import asyncpg
    import bcrypt

    # Test-speed only: tiny pools (each store would otherwise open 10
    # connections per test) and cheap bcrypt rounds (default 12 costs ~0.25s a hash).
    monkeypatch.setattr(asyncpg, "create_pool", functools.partial(asyncpg.create_pool, min_size=1, max_size=2))
    monkeypatch.setattr(bcrypt, "gensalt", functools.partial(bcrypt.gensalt, rounds=4))

    from chats import ChatStore
    from preferences import PreferenceStore
    from users import UserStore

    stores = SimpleNamespace(users=UserStore(), chats=ChatStore(), prefs=PreferenceStore())
    for store in (stores.users, stores.chats, stores.prefs):
        await store.connect(test_dsn)
    await stores.users._pool.execute("TRUNCATE users CASCADE")  # cascades to chats, messages, preferences
    stores.pool = stores.users._pool
    yield stores
    for store in (stores.users, stores.chats, stores.prefs):
        await store.close()
