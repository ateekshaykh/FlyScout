"""The REST routes end to end against a real database: auth (including
revocation), chat history and preferences. Uses an in-process ASGI client on
the test's own event loop, so the asyncpg pools work without threads."""
import uuid

import httpx
import pytest
from fastapi import FastAPI

import auth
import auth_routes
import email_service
import rate_limit
import chats_routes
import preferences_routes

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

    # Emails the app "sends" land here as (kind, address, token) instead of going out.
    sent = []

    async def capture_verification(email, name, token, valid_for):
        sent.append(("verify", email, token))

    async def capture_reset(email, name, token, valid_for):
        sent.append(("reset", email, token))

    async def capture_change_link(email, name, token, valid_for):
        sent.append(("email-change", email, token))

    async def capture_change_notice(old, name, new):
        sent.append(("email-changed", old, new))

    monkeypatch.setattr(email_service, "send_email_change_email", capture_change_link)
    monkeypatch.setattr(email_service, "send_email_changed_notice", capture_change_notice)

    async def capture_changed(email, name):
        sent.append(("pw-changed", email, name))

    monkeypatch.setattr(email_service, "send_password_changed_email", capture_changed)

    async def capture_deleted(email, name):
        sent.append(("deleted", email, name))

    monkeypatch.setattr(email_service, "send_account_deleted_email", capture_deleted)
    monkeypatch.setattr(email_service, "send_verification_email", capture_verification)
    monkeypatch.setattr(email_service, "send_password_reset_email", capture_reset)

    app = FastAPI()
    for router in (auth_routes.router, chats_routes.router, preferences_routes.router):
        app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.db = db
        client.sent = sent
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
    assert me == {"id": user_id, "name": "Ada", "email": "ada@example.com", "email_verified": False}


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

    session = await auth.get_user_from_websocket(FakeWS())
    assert session.user.id == user_id and session.jti  # remembers which sign-in it came from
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


# --- plain sign-out: this sign-in only -----------------------------------------------------


async def second_sign_in(api, email="ada@example.com"):
    r = await api.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_logout_ends_this_sign_in_immediately_and_leaves_other_devices_alone(api):
    _, phone = await register(api)
    laptop = await second_sign_in(api)

    assert (await api.post("/api/auth/logout", headers=phone)).status_code == 204
    assert (await api.get("/api/auth/me", headers=phone)).status_code == 401  # revoked server-side, not just forgotten by the browser
    assert (await api.get("/api/auth/me", headers=laptop)).status_code == 200  # the other device is untouched
    assert (await api.post("/api/auth/ws-ticket", headers=laptop)).status_code == 200


async def test_logging_out_twice_gets_a_401_the_second_time(api):
    _, headers = await register(api)
    assert (await api.post("/api/auth/logout", headers=headers)).status_code == 204
    assert (await api.post("/api/auth/logout", headers=headers)).status_code == 401  # already dead


async def test_logout_needs_a_valid_token(api):
    assert (await api.post("/api/auth/logout")).status_code == 401
    assert (await api.post("/api/auth/logout", headers={"Authorization": "Bearer junk"})).status_code == 401


async def test_signing_in_again_after_logout_works(api):
    _, headers = await register(api)
    await api.post("/api/auth/logout", headers=headers)
    fresh = await second_sign_in(api)
    assert (await api.get("/api/auth/me", headers=fresh)).status_code == 200


async def test_the_revoked_jti_is_recorded_until_the_token_would_have_expired(api):
    user_id, headers = await register(api)
    await api.post("/api/auth/logout", headers=headers)
    row = await api.db.pool.fetchrow("SELECT jti, expires_at FROM revoked_tokens WHERE user_id = $1", user_id)
    claims = auth.decode_access_token(headers["Authorization"].split()[1])
    assert row["jti"] == claims["jti"]
    assert abs(row["expires_at"].timestamp() - claims["exp"]) < 2


async def test_a_ws_ticket_minted_before_logout_is_dead_after_it(api):
    _, phone = await register(api)
    laptop = await second_sign_in(api)
    phone_ticket = (await api.post("/api/auth/ws-ticket", headers=phone)).json()["ticket"]
    laptop_ticket = (await api.post("/api/auth/ws-ticket", headers=laptop)).json()["ticket"]
    await api.post("/api/auth/logout", headers=phone)

    class FakeWS:
        def __init__(self, ticket):
            self.query_params = {"ticket": ticket}

    assert await auth.get_user_from_websocket(FakeWS(phone_ticket)) is None  # its sign-in is gone
    assert (await auth.get_user_from_websocket(FakeWS(laptop_ticket))).user.email == "ada@example.com"


async def test_an_open_chat_notices_the_sign_out_through_the_real_session_check(api):
    user_id, headers = await register(api)
    user = await api.db.users.get_by_id(user_id)
    jti = auth.decode_access_token(headers["Authorization"].split()[1])["jti"]
    assert await auth.session_is_valid(user, jti) is True
    await api.post("/api/auth/logout", headers=headers)
    assert await auth.session_is_valid(user, jti) is False
    other = await api.db.users.get_by_id(user_id)
    assert await auth.session_is_valid(other, "some-other-sign-in") is True


async def test_logout_all_still_revokes_everything_including_future_checks(api):
    user_id, phone = await register(api)
    laptop = await second_sign_in(api)
    await api.post("/api/auth/logout-all", headers=laptop)
    assert (await api.get("/api/auth/me", headers=phone)).status_code == 401
    assert (await api.get("/api/auth/me", headers=laptop)).status_code == 401


# --- email verification ------------------------------------------------------


async def test_registering_sends_a_verification_email_and_the_link_verifies(api):
    _, headers = await register(api)
    assert [(kind, to) for kind, to, _ in api.sent] == [("verify", "ada@example.com")]
    token = api.sent[0][2]

    assert (await api.get("/api/auth/me", headers=headers)).json()["email_verified"] is False
    r = await api.post("/api/auth/verify-email", json={"token": token})  # no sign-in needed
    assert r.status_code == 200 and r.json()["email_verified"] is True
    assert (await api.get("/api/auth/me", headers=headers)).json()["email_verified"] is True


async def test_a_verification_link_works_once(api):
    await register(api)
    token = api.sent[0][2]
    assert (await api.post("/api/auth/verify-email", json={"token": token})).status_code == 200
    again = await api.post("/api/auth/verify-email", json={"token": token})
    assert again.status_code == 400 and "invalid or has expired" in again.json()["detail"]


async def test_garbage_and_expired_verification_links_are_refused(api):
    await register(api)
    assert (await api.post("/api/auth/verify-email", json={"token": "nonsense"})).status_code == 400
    assert (await api.post("/api/auth/verify-email", json={"token": ""})).status_code == 422
    await api.db.pool.execute("UPDATE email_tokens SET expires_at = now() - interval '1 minute'")
    assert (await api.post("/api/auth/verify-email", json={"token": api.sent[0][2]})).status_code == 400


async def test_resending_replaces_the_old_link(api):
    _, headers = await register(api)
    assert (await api.post("/api/auth/resend-verification", headers=headers)).status_code == 204
    old, new = api.sent[0][2], api.sent[1][2]
    assert old != new
    assert (await api.post("/api/auth/verify-email", json={"token": old})).status_code == 400
    assert (await api.post("/api/auth/verify-email", json={"token": new})).status_code == 200


async def test_resend_is_a_quiet_no_op_once_verified_and_needs_a_sign_in(api):
    _, headers = await register(api)
    await api.post("/api/auth/verify-email", json={"token": api.sent[0][2]})
    assert (await api.post("/api/auth/resend-verification", headers=headers)).status_code == 204
    assert len(api.sent) == 1
    assert (await api.post("/api/auth/resend-verification")).status_code == 401


async def test_resend_is_rate_limited(api):
    _, headers = await register(api)
    codes = [(await api.post("/api/auth/resend-verification", headers=headers)).status_code for _ in range(4)]
    assert codes == [204, 204, 204, 429]


async def test_verify_attempts_are_rate_limited_per_ip(api):
    codes = [(await api.post("/api/auth/verify-email", json={"token": "x"})).status_code for _ in range(21)]
    assert codes[:20] == [400] * 20 and codes[20] == 429


# --- password reset ------------------------------------------------------------

NEW_PW = "a-brand-new-passphrase"


def reset_tokens(api):
    return [token for kind, _, token in api.sent if kind == "reset"]


async def forgot(api, email="ada@example.com"):
    return await api.post("/api/auth/forgot-password", json={"email": email})


async def test_forgot_password_emails_a_link_that_sets_a_new_password(api):
    await register(api)
    assert (await forgot(api)).status_code == 204
    assert [(k, to) for k, to, _ in api.sent if k == "reset"] == [("reset", "ada@example.com")]

    r = await api.post("/api/auth/reset-password", json={"token": reset_tokens(api)[0], "password": NEW_PW})
    assert r.status_code == 204
    old = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})
    new = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": NEW_PW})
    assert (old.status_code, new.status_code) == (401, 200)


async def test_forgot_password_looks_the_same_for_an_unknown_address(api):
    known = await forgot(api, "nobody@example.com")
    assert known.status_code == 204 and known.content == b"" and reset_tokens(api) == []  # nothing sent, nothing said


async def test_forgot_password_finds_the_account_whatever_the_casing(api):
    await register(api)
    await forgot(api, "ADA@Example.com")
    assert len(reset_tokens(api)) == 1


async def test_forgot_password_validates_the_address(api):
    assert (await forgot(api, "not-an-email")).status_code == 422


async def test_a_reset_link_works_once(api):
    await register(api)
    await forgot(api)
    token = reset_tokens(api)[0]
    assert (await api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})).status_code == 204
    again = await api.post("/api/auth/reset-password", json={"token": token, "password": "another-passphrase"})
    assert again.status_code == 400 and "invalid or has expired" in again.json()["detail"]
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": NEW_PW})).status_code == 200


async def test_expired_garbage_and_wrong_purpose_links_cannot_reset(api):
    await register(api)  # leaves a verification token behind, which must not double as a reset token
    verification = api.sent[0][2]
    await forgot(api)
    reset = reset_tokens(api)[0]
    attempts = [verification, "nonsense"]
    for token in attempts:
        assert (await api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})).status_code == 400
    await api.db.pool.execute("UPDATE email_tokens SET expires_at = now() - interval '1 minute' WHERE purpose = 'reset_password'")
    assert (await api.post("/api/auth/reset-password", json={"token": reset, "password": NEW_PW})).status_code == 400
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).status_code == 200


async def test_the_new_password_is_validated_before_the_link_is_spent(api):
    await register(api)
    await forgot(api)
    token = reset_tokens(api)[0]
    assert (await api.post("/api/auth/reset-password", json={"token": token, "password": "short"})).status_code == 422
    assert (await api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})).status_code == 204


async def test_resetting_signs_out_every_existing_session(api):
    _, headers = await register(api)
    await forgot(api)
    await api.post("/api/auth/reset-password", json={"token": reset_tokens(api)[0], "password": NEW_PW})
    assert (await api.get("/api/auth/me", headers=headers)).status_code == 401
    fresh = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": NEW_PW})
    assert (await api.get("/api/auth/me", headers={"Authorization": f"Bearer {fresh.json()['access_token']}"})).status_code == 200


async def test_resetting_also_verifies_the_email_because_the_user_read_the_message(api):
    await register(api)
    await forgot(api)
    await api.post("/api/auth/reset-password", json={"token": reset_tokens(api)[0], "password": NEW_PW})
    fresh = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": NEW_PW})
    assert fresh.json()["user"]["email_verified"] is True


async def test_a_second_request_replaces_the_first_link(api):
    await register(api)
    await forgot(api)
    await forgot(api)
    first, second = reset_tokens(api)
    assert (await api.post("/api/auth/reset-password", json={"token": first, "password": NEW_PW})).status_code == 400
    assert (await api.post("/api/auth/reset-password", json={"token": second, "password": NEW_PW})).status_code == 204


async def test_forgot_password_is_limited_per_address_even_for_unknown_ones(api):
    codes = [(await forgot(api, "nobody@example.com")).status_code for _ in range(4)]
    assert codes == [204, 204, 204, 429]
    assert (await forgot(api, "someone-else@example.com")).status_code == 204  # a different address is unaffected


async def test_forgot_password_is_limited_per_ip(api):
    codes = [(await forgot(api, f"user{i}@example.com")).status_code for i in range(11)]
    assert codes[:10] == [204] * 10 and codes[10] == 429


async def test_reset_attempts_are_limited_per_ip(api):
    body = {"token": "x", "password": NEW_PW}
    codes = [(await api.post("/api/auth/reset-password", json=body)).status_code for _ in range(21)]
    assert codes[:20] == [400] * 20 and codes[20] == 429


# --- account deletion ----------------------------------------------------------


async def delete_account(api, headers, password=PW):
    return await api.post("/api/auth/delete-account", headers=headers, json={"password": password})


async def test_deleting_an_account_removes_the_user_and_everything_they_own(api):
    user_id, headers = await register(api)
    chat = await api.db.chats.create_chat(user_id, "Trip to Delhi")
    await api.db.chats.append_message(chat.id, "user", text="hi")
    await api.put("/api/preferences", headers=headers, json={"max_stops": 1, "preferred_airlines": [], "avoided_airlines": []})

    assert (await delete_account(api, headers)).status_code == 204
    pool = api.db.pool
    for table in ("users", "chats", "chat_messages", "user_preferences", "email_tokens"):
        assert await pool.fetchval(f"SELECT count(*) FROM {table}") == 0, table


async def test_after_deleting_every_token_is_dead_and_the_login_is_gone(api):
    _, phone = await register(api)
    laptop = await second_sign_in(api)
    await delete_account(api, phone)
    assert (await api.get("/api/auth/me", headers=phone)).status_code == 401
    assert (await api.get("/api/auth/me", headers=laptop)).status_code == 401  # other devices too
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).status_code == 401


async def test_the_email_can_be_registered_again_afterwards(api):
    _, headers = await register(api)
    await delete_account(api, headers)
    new_id, _ = await register(api)
    assert new_id


async def test_a_wrong_password_deletes_nothing_and_does_not_look_like_an_expired_session(api):
    _, headers = await register(api)
    r = await delete_account(api, headers, "not-my-password")
    assert r.status_code == 403 and r.json()["detail"] == "Incorrect password."  # a 401 would sign the browser out
    assert (await api.get("/api/auth/me", headers=headers)).status_code == 200


async def test_deleting_needs_a_sign_in_and_a_password(api):
    assert (await api.post("/api/auth/delete-account", json={"password": PW})).status_code == 401
    _, headers = await register(api)
    assert (await api.post("/api/auth/delete-account", headers=headers, json={})).status_code == 422
    assert (await api.post("/api/auth/delete-account", headers=headers, json={"password": ""})).status_code == 422


async def test_wrong_passwords_lock_the_delete_door_for_that_user_only(api):
    _, ada = await register(api)
    _, grace = await register(api, "grace@example.com", "Grace")
    codes = [(await delete_account(api, ada, "wrong")).status_code for _ in range(6)]
    assert codes == [403] * 5 + [429]
    assert (await delete_account(api, ada)).status_code == 429  # even the right password waits out the lock
    assert (await delete_account(api, grace)).status_code == 204


async def test_a_good_delete_clears_the_failure_count(api):
    _, ada = await register(api)
    for _ in range(4):
        await delete_account(api, ada, "wrong")
    assert await rate_limit.delete_account_failures.blocked(auth.decode_access_token(ada["Authorization"].split()[1])["sub"]) is None
    assert (await delete_account(api, ada)).status_code == 204


async def test_a_goodbye_email_goes_to_the_address_on_file(api):
    _, headers = await register(api)
    await delete_account(api, headers)
    assert ("deleted", "ada@example.com", "Ada") in api.sent


# --- changing the password while signed in ----------------------------------------


async def change_password(api, headers, current=PW, new=NEW_PW):
    return await api.post("/api/auth/change-password", headers=headers, json={"current_password": current, "new_password": new})


async def test_changing_the_password_keeps_this_device_and_signs_out_the_others(api):
    _, phone = await register(api)
    laptop = await second_sign_in(api)
    r = await change_password(api, phone)
    assert r.status_code == 200
    fresh = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await api.get("/api/auth/me", headers=fresh)).status_code == 200  # this device carries on
    assert (await api.get("/api/auth/me", headers=phone)).status_code == 401  # the old token and...
    assert (await api.get("/api/auth/me", headers=laptop)).status_code == 401  # ...every other device are out


async def test_the_new_password_works_and_the_old_one_does_not(api):
    _, headers = await register(api)
    await change_password(api, headers)
    old = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})
    new = await api.post("/api/auth/login", json={"email": "ada@example.com", "password": NEW_PW})
    assert (old.status_code, new.status_code) == (401, 200)


async def test_a_wrong_current_password_changes_nothing_and_is_not_a_401(api):
    _, headers = await register(api)
    r = await change_password(api, headers, current="not-my-password")
    assert r.status_code == 403 and r.json()["detail"] == "Incorrect current password."
    assert (await api.get("/api/auth/me", headers=headers)).status_code == 200
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).status_code == 200


async def test_change_password_validates_and_needs_a_sign_in(api):
    assert (await api.post("/api/auth/change-password", json={"current_password": PW, "new_password": NEW_PW})).status_code == 401
    _, headers = await register(api)
    assert (await change_password(api, headers, new="short")).status_code == 422
    assert (await change_password(api, headers, current="")).status_code == 422


async def test_wrong_current_passwords_lock_that_user_out_of_changing_it(api):
    _, ada = await register(api)
    codes = [(await change_password(api, ada, current="wrong")).status_code for _ in range(6)]
    assert codes == [403] * 5 + [429]
    assert (await change_password(api, ada)).status_code == 429  # the right one waits out the lock too


async def test_a_good_change_clears_earlier_failures_and_warns_the_address_on_file(api):
    _, ada = await register(api)
    for _ in range(4):
        await change_password(api, ada, current="wrong")
    assert (await change_password(api, ada)).status_code == 200
    assert ("pw-changed", "ada@example.com", "Ada") in api.sent


# --- changing the email address -----------------------------------------------------


async def change_email(api, headers, new="grace@example.com", password=PW):
    return await api.post("/api/auth/change-email", headers=headers, json={"new_email": new, "password": password})


def change_links(api):
    return [(to, token) for kind, to, token in api.sent if kind == "email-change"]


async def test_the_link_goes_to_the_new_address_and_the_account_keeps_the_old_one_until_it_is_used(api):
    _, headers = await register(api)
    assert (await change_email(api, headers)).status_code == 204
    assert [to for to, _ in change_links(api)] == ["grace@example.com"]
    assert (await api.get("/api/auth/me", headers=headers)).json()["email"] == "ada@example.com"  # unchanged so far
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).status_code == 200


async def test_opening_the_link_swaps_the_email_verifies_it_and_tells_the_old_address(api):
    _, headers = await register(api)
    await change_email(api, headers, new="Grace@Example.com")
    token = change_links(api)[0][1]
    r = await api.post("/api/auth/confirm-email-change", json={"token": token})  # no sign-in needed
    assert r.status_code == 200 and r.json()["email"] == "grace@example.com" and r.json()["email_verified"] is True
    me = (await api.get("/api/auth/me", headers=headers)).json()  # the old session carries on
    assert me["email"] == "grace@example.com" and me["email_verified"] is True
    assert ("email-changed", "ada@example.com", "grace@example.com") in api.sent
    assert (await api.post("/api/auth/login", json={"email": "grace@example.com", "password": PW})).status_code == 200
    assert (await api.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})).status_code == 401


async def test_the_change_link_works_once_and_junk_or_expired_links_do_not(api):
    _, headers = await register(api)
    await change_email(api, headers)
    token = change_links(api)[0][1]
    assert (await api.post("/api/auth/confirm-email-change", json={"token": "nonsense"})).status_code == 400
    assert (await api.post("/api/auth/confirm-email-change", json={"token": api.sent[0][2]})).status_code == 400  # a verification link isn't one
    await api.db.pool.execute("UPDATE email_tokens SET expires_at = now() - interval '1 minute' WHERE purpose = 'change_email'")
    assert (await api.post("/api/auth/confirm-email-change", json={"token": token})).status_code == 400


async def test_a_second_request_replaces_the_first_link(api):
    _, headers = await register(api)
    await change_email(api, headers, new="grace@example.com")
    await change_email(api, headers, new="hopper@example.com")
    (_, first), (_, second) = change_links(api)
    assert (await api.post("/api/auth/confirm-email-change", json={"token": first})).status_code == 400
    assert (await api.post("/api/auth/confirm-email-change", json={"token": second})).json()["email"] == "hopper@example.com"


async def test_a_wrong_password_sends_nothing_and_is_not_a_401(api):
    _, headers = await register(api)
    r = await change_email(api, headers, password="not-my-password")
    assert r.status_code == 403 and r.json()["detail"] == "Incorrect password."
    assert change_links(api) == [] and (await api.get("/api/auth/me", headers=headers)).status_code == 200


async def test_an_address_that_already_has_an_account_looks_the_same_and_sends_nothing(api):
    await register(api, "grace@example.com", "Grace")
    _, headers = await register(api)
    r = await change_email(api, headers, new="GRACE@example.com")
    assert r.status_code == 204 and r.content == b"" and change_links(api) == []


async def test_changing_to_your_own_address_is_refused_and_input_is_validated(api):
    _, headers = await register(api)
    assert (await change_email(api, headers, new="ADA@example.com")).status_code == 400
    assert (await change_email(api, headers, new="not-an-email")).status_code == 422
    assert (await api.post("/api/auth/change-email", json={"new_email": "g@example.com", "password": PW})).status_code == 401


async def test_if_the_address_is_taken_before_the_link_is_used_the_change_fails_cleanly(api):
    _, headers = await register(api)
    await change_email(api, headers)
    token = change_links(api)[0][1]
    await register(api, "grace@example.com", "Grace")  # grabs it in the meantime
    r = await api.post("/api/auth/confirm-email-change", json={"token": token})
    assert r.status_code == 409 and "another account" in r.json()["detail"]
    assert (await api.get("/api/auth/me", headers=headers)).json()["email"] == "ada@example.com"


async def test_changing_the_email_drops_a_pending_verification_link_for_the_old_address(api):
    _, headers = await register(api)  # leaves a verification link for ada@
    old_verification = api.sent[0][2]
    await change_email(api, headers)
    await api.post("/api/auth/confirm-email-change", json={"token": change_links(api)[0][1]})
    assert (await api.post("/api/auth/verify-email", json={"token": old_verification})).status_code == 400


async def test_wrong_passwords_lock_email_changes_for_that_user_and_requests_are_capped(api):
    _, ada = await register(api)
    codes = [(await change_email(api, ada, password="wrong")).status_code for _ in range(6)]
    assert codes[:5] == [403] * 5 and codes[5] == 429
    _, grace = await register(api, "grace@example.com", "Grace")
    codes = [(await change_email(api, grace, new=f"g{i}@example.com")).status_code for i in range(6)]
    assert codes == [204] * 5 + [429]


async def test_confirming_is_rate_limited_per_ip(api):
    codes = [(await api.post("/api/auth/confirm-email-change", json={"token": "x"})).status_code for _ in range(21)]
    assert codes[:20] == [400] * 20 and codes[20] == 429
