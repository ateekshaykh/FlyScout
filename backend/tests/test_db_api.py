"""The REST routes end to end against a real database: auth (including
revocation), chat history and preferences. Uses an in-process ASGI client on
the test's own event loop, so the asyncpg pools work without threads."""
import uuid

import httpx
import pytest
from fastapi import FastAPI

import auth
import auth_routes
import chats_routes
import preferences_routes
import rate_limit

PW = "correct-horse-battery"


@pytest.fixture
async def api(db, monkeypatch):
    for module, name, store in (
        (auth, "user_store", db.users),
        (auth_routes, "user_store", db.users),
        (chats_routes, "chat_store", db.chats),
        (preferences_routes, "preference_store", db.prefs),
    ):
        monkeypatch.setattr(module, name, store)
    for limiter in (rate_limit.login_per_ip, rate_limit.login_failures, rate_limit.register_per_ip, rate_limit.ws_ticket_per_user):
        limiter.clear()

    app = FastAPI()
    for router in (auth_routes.router, chats_routes.router, preferences_routes.router):
        app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.db = db
        yield client


async def register(api, email="ada@example.com", name="Ada"):
    r = await api.post("/api/auth/register", json={"name": name, "email": email, "password": PW})
    assert r.status_code == 201, r.text
    body = r.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


# --- auth --------------------------------------------------------------------


async def test_register_then_me(api):
    user_id, headers = await register(api)
    me = (await api.get("/api/auth/me", headers=headers)).json()
    assert me == {"id": user_id, "name": "Ada", "email": "ada@example.com"}


async def test_register_duplicate_email_is_a_409(api):
    await register(api)
    r = await api.post("/api/auth/register", json={"name": "Dup", "email": "ADA@example.com", "password": PW})
    assert r.status_code == 409


async def test_register_validates_input(api):
    assert (await api.post("/api/auth/register", json={"name": "A", "email": "not-an-email", "password": PW})).status_code == 422
    assert (await api.post("/api/auth/register", json={"name": "A", "email": "a@example.com", "password": "short"})).status_code == 422


async def test_login_wrong_and_right_password(api):
    await register(api)
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": "nope"})).status_code == 401
    ok = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})
    assert ok.status_code == 200
    me = await api.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"})
    assert me.json()["email"] == "ada@example.com"


async def test_protected_routes_need_a_valid_token(api):
    for method, path in (("GET", "/api/auth/me"), ("GET", "/api/chats"), ("GET", "/api/preferences"), ("POST", "/api/auth/ws-ticket")):
        assert (await api.request(method, path)).status_code == 401
        bad = await api.request(method, path, headers={"Authorization": "Bearer garbage"})
        assert bad.status_code == 401


async def test_rename_shows_up_immediately_on_old_tokens(api):
    _, headers = await register(api)
    r = await api.patch("/api/auth/me", headers=headers, json={"name": "  Ada B.  "})
    assert r.status_code == 200 and r.json()["user"]["name"] == "Ada B."
    assert (await api.get("/api/auth/me", headers=headers)).json()["name"] == "Ada B."  # old token, fresh name


async def test_logout_all_revokes_every_existing_token_but_not_new_logins(api):
    _, first = await register(api)
    second_token = (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).json()["access_token"]
    second = {"Authorization": f"Bearer {second_token}"}

    assert (await api.post("/api/auth/logout-all", headers=first)).status_code == 204
    assert (await api.get("/api/auth/me", headers=first)).status_code == 401
    assert (await api.get("/api/auth/me", headers=second)).status_code == 401  # the other "device" too
    assert (await api.post("/api/auth/ws-ticket", headers=second)).status_code == 401

    fresh = (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).json()["access_token"]
    assert (await api.get("/api/auth/me", headers={"Authorization": f"Bearer {fresh}"})).status_code == 200


async def test_a_deleted_users_token_stops_working(api):
    user_id, headers = await register(api)
    await api.db.pool.execute("DELETE FROM users WHERE id = $1", user_id)
    assert (await api.get("/api/auth/me", headers=headers)).status_code == 401


async def test_ws_ticket_redeems_once_for_the_right_user(api):
    user_id, headers = await register(api)
    ticket = (await api.post("/api/auth/ws-ticket", headers=headers)).json()["ticket"]

    class FakeWS:
        query_params = {"ticket": ticket}

    assert (await auth.get_user_from_websocket(FakeWS())).id == user_id
    assert await auth.get_user_from_websocket(FakeWS()) is None  # single use


# --- chats -------------------------------------------------------------------


async def test_chat_list_messages_and_delete_flow(api):
    user_id, headers = await register(api)
    chat = await api.db.chats.create_chat(user_id, "Trip to Delhi")
    await api.db.chats.append_message(chat.id, "user", text="hi")
    await api.db.chats.append_message(chat.id, "assistant", text="hello")

    listed = (await api.get("/api/chats", headers=headers)).json()
    assert [(c["id"], c["title"]) for c in listed] == [(chat.id, "Trip to Delhi")]

    msgs = (await api.get(f"/api/chats/{chat.id}/messages", headers=headers)).json()
    assert [(m["kind"], m["text"]) for m in msgs] == [("user", "hi"), ("assistant", "hello")]

    assert (await api.delete(f"/api/chats/{chat.id}", headers=headers)).status_code == 204
    assert (await api.get(f"/api/chats/{chat.id}/messages", headers=headers)).status_code == 404
    assert (await api.delete(f"/api/chats/{chat.id}", headers=headers)).status_code == 404
    assert (await api.get("/api/chats", headers=headers)).json() == []


async def test_other_users_chats_are_invisible(api):
    ada_id, ada = await register(api)
    _, grace = await register(api, "grace@example.com", "Grace")
    chat = await api.db.chats.create_chat(ada_id, "Private")
    await api.db.chats.append_message(chat.id, "user", text="secret")

    assert (await api.get("/api/chats", headers=grace)).json() == []
    assert (await api.get(f"/api/chats/{chat.id}/messages", headers=grace)).status_code == 404
    assert (await api.delete(f"/api/chats/{chat.id}", headers=grace)).status_code == 404
    assert (await api.get(f"/api/chats/{chat.id}/messages", headers=ada)).status_code == 200  # still there for the owner
    assert (await api.get(f"/api/chats/{uuid.uuid4()}/messages", headers=ada)).status_code == 404


# --- preferences -------------------------------------------------------------


EMPTY = {"max_stops": None, "preferred_cabin": None, "preferred_airlines": [], "avoided_airlines": [], "max_price": None, "notes": None}


async def test_preferences_get_put_and_full_replace(api):
    _, headers = await register(api)
    assert (await api.get("/api/preferences", headers=headers)).json() == EMPTY

    full = {"max_stops": 1, "preferred_cabin": "business", "preferred_airlines": ["6E"], "avoided_airlines": ["SG"], "max_price": 40000, "notes": "window seat"}
    assert (await api.put("/api/preferences", headers=headers, json=full)).json() == full
    assert (await api.get("/api/preferences", headers=headers)).json() == full

    # The settings dialog always sends every field, so a blank field clears it.
    assert (await api.put("/api/preferences", headers=headers, json={**full, "max_stops": None, "notes": None, "preferred_airlines": []})).json() == {
        **full,
        "max_stops": None,
        "notes": None,
        "preferred_airlines": [],
    }
    assert (await api.put("/api/preferences", headers=headers, json={})).json() == EMPTY


async def test_preferences_are_per_user(api):
    _, ada = await register(api)
    _, grace = await register(api, "grace@example.com", "Grace")
    await api.put("/api/preferences", headers=ada, json={**EMPTY, "max_stops": 1})
    assert (await api.get("/api/preferences", headers=grace)).json() == EMPTY
