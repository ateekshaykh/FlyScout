"""The Postgres-backed stores (users, chats, preferences) against a real,
throwaway database - see conftest.py. These cover what stubs can't: the SQL,
constraints, cascades and ordering."""
import asyncio
import datetime
import uuid

import asyncpg
import bcrypt
import pytest

from chats import derive_title
from preferences import Preferences
from users import CHANGE_EMAIL, EMAIL_VERIFICATION, PASSWORD_RESET, EmailAlreadyRegistered

PW = "correct-horse-battery"


async def make_user(db, email="ada@example.com", name="Ada"):
    return await db.users.create_user(name, email, PW)


# --- users -------------------------------------------------------------------


async def test_create_user_normalizes_and_hashes(db):
    user = await db.users.create_user("  Ada Lovelace ", "  Ada@Example.COM ", PW)
    assert (user.name, user.email, user.token_version) == ("Ada Lovelace", "ada@example.com", 0)
    uuid.UUID(user.id)  # a real uuid string
    stored = await db.pool.fetchval("SELECT password_hash FROM users WHERE id = $1", user.id)
    assert stored != PW and bcrypt.checkpw(PW.encode(), stored.encode())


async def test_duplicate_email_is_rejected_case_insensitively(db):
    await make_user(db, "ada@example.com")
    with pytest.raises(EmailAlreadyRegistered):
        await db.users.create_user("Other", "ADA@example.com", PW)


async def test_verify_credentials(db):
    created = await make_user(db)
    assert (await db.users.verify_credentials("ada@example.com", PW)).id == created.id
    assert (await db.users.verify_credentials("  ADA@Example.com ", PW)).id == created.id  # email is normalized
    assert await db.users.verify_credentials("ada@example.com", "wrong") is None
    assert await db.users.verify_credentials("nobody@example.com", PW) is None  # same answer as a wrong password


async def test_new_users_start_unverified(db):
    user = await make_user(db)
    assert user.email_verified is False and (await db.users.get_by_id(user.id)).email_verified is False


async def test_get_by_email_is_case_insensitive(db):
    user = await make_user(db)
    assert (await db.users.get_by_email("  ADA@example.com ")).id == user.id
    assert await db.users.get_by_email("nobody@example.com") is None


# --- emailed tokens -------------------------------------------------------------

HOUR = datetime.timedelta(hours=1)


async def test_email_tokens_are_stored_hashed(db):
    user = await make_user(db)
    token = await db.users.create_email_token(user.id, EMAIL_VERIFICATION, HOUR)
    stored = await db.pool.fetchval("SELECT token_hash FROM email_tokens WHERE user_id = $1", user.id)
    assert stored != token and token not in stored


async def test_verifying_with_a_token_marks_the_email_verified_and_spends_it(db):
    user = await make_user(db)
    token = await db.users.create_email_token(user.id, EMAIL_VERIFICATION, HOUR)
    verified = await db.users.verify_email(token)
    assert verified.id == user.id and verified.email_verified is True
    assert await db.users.verify_email(token) is None
    assert await db.pool.fetchval("SELECT count(*) FROM email_tokens") == 0


async def test_an_expired_or_unknown_token_verifies_nothing(db):
    user = await make_user(db)
    token = await db.users.create_email_token(user.id, EMAIL_VERIFICATION, -HOUR)
    assert await db.users.verify_email(token) is None
    assert await db.users.verify_email("never-issued") is None
    assert (await db.users.get_by_id(user.id)).email_verified is False


async def test_a_token_only_works_for_its_own_purpose(db):
    user = await make_user(db)
    token = await db.users.create_email_token(user.id, "something_else", HOUR)
    assert await db.users.verify_email(token) is None


async def test_a_new_token_replaces_the_users_previous_one_and_prunes_expired_ones(db):
    ada, bob = await make_user(db), await make_user(db, "bob@example.com", "Bob")
    stale = await db.users.create_email_token(bob.id, EMAIL_VERIFICATION, -HOUR)
    first = await db.users.create_email_token(ada.id, EMAIL_VERIFICATION, HOUR)
    second = await db.users.create_email_token(ada.id, EMAIL_VERIFICATION, HOUR)
    assert await db.pool.fetchval("SELECT count(*) FROM email_tokens") == 1  # bob's stale one is gone too
    assert await db.users.verify_email(first) is None and await db.users.verify_email(stale) is None
    assert (await db.users.verify_email(second)).id == ada.id


async def test_resetting_a_password_swaps_the_hash_ends_old_sessions_and_spends_the_token(db):
    user = await make_user(db)
    token = await db.users.create_email_token(user.id, PASSWORD_RESET, HOUR)
    updated = await db.users.reset_password(token, "a-brand-new-passphrase")
    assert updated.token_version == user.token_version + 1 and updated.email_verified is True
    assert await db.users.verify_credentials("ada@example.com", PW) is None
    assert (await db.users.verify_credentials("ada@example.com", "a-brand-new-passphrase")).id == user.id
    assert await db.users.reset_password(token, "yet-another-passphrase") is None


async def test_a_bad_reset_token_changes_nothing(db):
    user = await make_user(db)
    expired = await db.users.create_email_token(user.id, PASSWORD_RESET, -HOUR)
    wrong_purpose = await db.users.create_email_token(user.id, EMAIL_VERIFICATION, HOUR)
    for token in (expired, wrong_purpose, "never-issued"):
        assert await db.users.reset_password(token, "a-brand-new-passphrase") is None
    assert (await db.users.verify_credentials("ada@example.com", PW)).token_version == 0


async def test_reset_and_verification_links_are_kept_separately(db):
    user = await make_user(db)
    await db.users.create_email_token(user.id, EMAIL_VERIFICATION, HOUR)
    await db.users.create_email_token(user.id, PASSWORD_RESET, HOUR)  # must not displace the verification link
    assert await db.pool.fetchval("SELECT count(*) FROM email_tokens WHERE user_id = $1", user.id) == 2


async def test_password_matches(db):
    user = await make_user(db)
    assert await db.users.password_matches(user.id, PW) is True
    assert await db.users.password_matches(user.id, "wrong") is False
    assert await db.users.password_matches(str(uuid.uuid4()), PW) is False  # no such user


async def test_delete_user_is_idempotent_and_takes_their_pending_links_with_it(db):
    user = await make_user(db)
    other = await make_user(db, "bob@example.com", "Bob")
    await db.users.create_email_token(user.id, EMAIL_VERIFICATION, HOUR)
    await db.users.delete_user(user.id)
    await db.users.delete_user(user.id)
    assert await db.users.get_by_id(user.id) is None and await db.users.get_by_id(other.id) is not None
    assert await db.pool.fetchval("SELECT count(*) FROM email_tokens") == 0


async def test_change_password_swaps_the_hash_and_moves_the_token_version(db):
    user = await make_user(db)
    updated = await db.users.change_password(user.id, "a-brand-new-passphrase")
    assert updated.token_version == user.token_version + 1
    assert await db.users.verify_credentials("ada@example.com", PW) is None
    assert (await db.users.verify_credentials("ada@example.com", "a-brand-new-passphrase")).id == user.id


async def test_change_password_for_a_missing_user_is_an_error(db):
    with pytest.raises(LookupError):
        await db.users.change_password(str(uuid.uuid4()), "a-brand-new-passphrase")


async def test_email_in_use_ignores_case(db):
    await make_user(db)
    assert await db.users.email_in_use("  ADA@example.com ") is True
    assert await db.users.email_in_use("nobody@example.com") is False


async def test_confirming_an_email_change_swaps_and_verifies_it_and_returns_the_old_address(db):
    user = await make_user(db)
    token = await db.users.create_email_token(user.id, CHANGE_EMAIL, HOUR, payload="grace@example.com")
    updated, previous = await db.users.confirm_email_change(token)
    assert (updated.email, updated.email_verified, previous) == ("grace@example.com", True, "ada@example.com")
    assert await db.users.confirm_email_change(token) is None  # spent


async def test_a_bad_email_change_token_changes_nothing(db):
    user = await make_user(db)
    expired = await db.users.create_email_token(user.id, CHANGE_EMAIL, -HOUR, payload="grace@example.com")
    other_purpose = await db.users.create_email_token(user.id, EMAIL_VERIFICATION, HOUR, payload="grace@example.com")
    for token in (expired, other_purpose, "never-issued"):
        assert await db.users.confirm_email_change(token) is None
    assert (await db.users.get_by_id(user.id)).email == "ada@example.com"


async def test_an_email_change_into_a_taken_address_raises_and_leaves_the_account_alone(db):
    user = await make_user(db)
    await make_user(db, "grace@example.com", "Grace")
    token = await db.users.create_email_token(user.id, CHANGE_EMAIL, HOUR, payload="Grace@example.com".lower())
    with pytest.raises(EmailAlreadyRegistered):
        await db.users.confirm_email_change(token)
    assert (await db.users.get_by_id(user.id)).email == "ada@example.com"


async def test_update_name(db):
    user = await make_user(db)
    updated = await db.users.update_name(user.id, "  Ada B.  ")
    assert updated.name == "Ada B."
    assert (await db.users.get_by_id(user.id)).name == "Ada B."
    with pytest.raises(LookupError):
        await db.users.update_name(str(uuid.uuid4()), "Ghost")


async def test_get_by_id_handles_missing_and_malformed_ids(db):
    user = await make_user(db)
    found = await db.users.get_by_id(user.id)
    assert (found.email, found.token_version) == ("ada@example.com", 0)
    assert await db.users.get_by_id(str(uuid.uuid4())) is None
    assert await db.users.get_by_id("not-a-uuid") is None  # a tampered/legacy claim must not 500


async def test_revoke_all_tokens_bumps_the_version(db):
    user = await make_user(db)
    other = await make_user(db, "grace@example.com", "Grace")
    await db.users.revoke_all_tokens(user.id)
    await db.users.revoke_all_tokens(user.id)
    assert (await db.users.get_by_id(user.id)).token_version == 2
    assert (await db.users.get_by_id(other.id)).token_version == 0  # only that user
    assert (await db.users.verify_credentials("ada@example.com", PW)).token_version == 2  # new logins get the new version


# --- chats -------------------------------------------------------------------


def test_derive_title():
    assert derive_title("Flights to Paris") == "Flights to Paris"
    assert derive_title("   ") == "New chat"
    assert derive_title("a\n\n  b \t c") == "a b c"  # whitespace collapsed
    long = "Find me the cheapest nonstop flights from Mumbai to Delhi next Friday morning please"
    title = derive_title(long)
    assert title.endswith("…") and len(title) <= 61
    assert not title[:-1].endswith(" ") and long.startswith(title[:-1])  # cut on a word boundary
    assert derive_title("x" * 100) == "x" * 60 + "…"  # no space to break on: hard cut


async def test_chats_list_most_recently_active_first(db):
    user = await make_user(db)
    first = await db.chats.create_chat(user.id, "First")
    second = await db.chats.create_chat(user.id, "Second")
    assert [c.title for c in await db.chats.list_chats(user.id)] == ["Second", "First"]
    await asyncio.sleep(0.01)
    await db.chats.append_message(first.id, "user", text="bump")  # activity moves it to the top
    assert [c.title for c in await db.chats.list_chats(user.id)] == ["First", "Second"]
    assert second.id != first.id


async def test_messages_round_trip_in_order_with_json_payloads(db):
    user = await make_user(db)
    chat = await db.chats.create_chat(user.id, "t")
    payload = {"outbound": None, "flights": [{"index": 1, "price": 9850, "airline": "IndiGo ✈"}]}
    await db.chats.append_message(chat.id, "user", text="hello")
    await db.chats.append_message(chat.id, "flights", payload=payload)
    await db.chats.append_message(chat.id, "notice", text="oops", tone="error")
    assert await db.chats.list_messages(chat.id) == [
        {"kind": "user", "text": "hello", "payload": None, "tone": None},
        {"kind": "flights", "text": None, "payload": payload, "tone": None},
        {"kind": "notice", "text": "oops", "payload": None, "tone": "error"},
    ]


async def test_unknown_message_kind_is_rejected_by_the_schema(db):
    user = await make_user(db)
    chat = await db.chats.create_chat(user.id, "t")
    with pytest.raises(asyncpg.CheckViolationError):
        await db.chats.append_message(chat.id, "bogus", text="x")


async def test_chats_are_scoped_to_their_owner(db):
    ada = await make_user(db)
    grace = await make_user(db, "grace@example.com", "Grace")
    chat = await db.chats.create_chat(ada.id, "Ada's")
    assert (await db.chats.get_chat(chat.id, ada.id)).title == "Ada's"
    assert await db.chats.get_chat(chat.id, grace.id) is None  # not owner: looks the same as missing
    assert await db.chats.get_chat(str(uuid.uuid4()), ada.id) is None
    assert await db.chats.list_chats(grace.id) == []
    assert await db.chats.delete_chat(chat.id, grace.id) is False  # can't delete someone else's
    assert await db.chats.get_chat(chat.id, ada.id) is not None


async def test_deleting_a_chat_cascades_to_its_messages(db):
    user = await make_user(db)
    chat = await db.chats.create_chat(user.id, "t")
    await db.chats.append_message(chat.id, "user", text="hi")
    assert await db.chats.delete_chat(chat.id, user.id) is True
    assert await db.pool.fetchval("SELECT count(*) FROM chat_messages") == 0
    assert await db.chats.delete_chat(chat.id, user.id) is False  # already gone


async def test_deleting_a_user_removes_their_chats_and_preferences(db):
    user = await make_user(db)
    chat = await db.chats.create_chat(user.id, "t")
    await db.chats.append_message(chat.id, "user", text="hi")
    await db.prefs.set_fields(user.id, max_stops=1)
    await db.pool.execute("DELETE FROM users WHERE id = $1", user.id)
    for table in ("chats", "chat_messages", "user_preferences"):
        assert await db.pool.fetchval(f"SELECT count(*) FROM {table}") == 0


# --- preferences -------------------------------------------------------------


async def test_preferences_default_to_empty_for_a_new_user(db):
    user = await make_user(db)
    prefs = await db.prefs.get(user.id)
    assert prefs == Preferences() and prefs.is_empty()


async def test_set_fields_round_trips_every_type(db):
    user = await make_user(db)
    saved = await db.prefs.set_fields(
        user.id, max_stops=2, preferred_cabin="business", preferred_airlines=["6E", "UK"], avoided_airlines=["SG"], max_price=50000, notes="aisle seat"
    )
    assert saved == await db.prefs.get(user.id)
    assert saved == Preferences(2, "business", ["6E", "UK"], ["SG"], 50000, "aisle seat")


async def test_set_fields_is_a_full_replace_when_given_every_field(db):
    user = await make_user(db)
    await db.prefs.set_fields(user.id, max_stops=1, preferred_cabin="first", preferred_airlines=["LH"], avoided_airlines=["SG"], max_price=1, notes="n")
    cleared = await db.prefs.set_fields(user.id, max_stops=None, preferred_cabin=None, preferred_airlines=[], avoided_airlines=[], max_price=None, notes=None)
    assert cleared.is_empty()  # the settings dialog's way to clear a preference


async def test_set_fields_only_touches_the_columns_passed(db):
    user = await make_user(db)
    await db.prefs.set_fields(user.id, max_stops=1, notes="keep me")  # insert with defaults for the rest
    updated = await db.prefs.set_fields(user.id, max_price=9000)  # update just one column
    assert (updated.max_stops, updated.notes, updated.max_price) == (1, "keep me", 9000)


async def test_merge_persists_and_never_clears_other_fields(db):
    user = await make_user(db)
    await db.prefs.merge(user.id, max_stops=1)
    await db.prefs.merge(user.id, preferred_airlines=["6E"])
    merged = await db.prefs.merge(user.id, max_stops=None, notes="vegetarian")
    assert merged == Preferences(1, None, ["6E"], [], None, "vegetarian")
    assert merged == await db.prefs.get(user.id)


async def test_preferences_for_a_missing_user_violate_the_foreign_key(db):
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await db.prefs.set_fields(str(uuid.uuid4()), max_stops=1)


async def test_unknown_preference_columns_never_reach_sql(db):
    user = await make_user(db)
    with pytest.raises(ValueError):
        await db.prefs.set_fields(user.id, **{"max_stops; DROP TABLE users": 1})
    assert await db.pool.fetchval("SELECT count(*) FROM users") == 1


# --- individually revoked sign-ins (plain "Sign out") --------------------------------------

import datetime  # noqa: E402

FUTURE = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)
PAST = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)


async def test_a_revoked_token_is_refused_but_the_users_other_tokens_are_not(db):
    user = await make_user(db)
    await db.users.revoke_token(user.id, "jti-a", FUTURE)
    assert await db.users.get_by_id_checking_revocation(user.id, "jti-a") is None
    assert (await db.users.get_by_id_checking_revocation(user.id, "jti-b")).id == user.id  # another device
    assert (await db.users.get_by_id_checking_revocation(user.id, None)).id == user.id  # a token with no jti can't be singled out


async def test_revoking_twice_is_harmless(db):
    user = await make_user(db)
    await db.users.revoke_token(user.id, "jti-a", FUTURE)
    await db.users.revoke_token(user.id, "jti-a", FUTURE)
    assert await db.pool.fetchval("SELECT count(*) FROM revoked_tokens") == 1


async def test_revocation_lookup_handles_missing_users_and_malformed_ids(db):
    assert await db.users.get_by_id_checking_revocation(str(uuid.uuid4()), "jti-a") is None
    assert await db.users.get_by_id_checking_revocation("not-a-uuid", "jti-a") is None


async def test_expired_revocations_are_pruned_so_the_table_stays_small(db):
    user = await make_user(db)
    await db.users.revoke_token(user.id, "old", PAST)  # the token it covered has long expired anyway
    await db.users.revoke_token(user.id, "fresh", FUTURE)
    jtis = [r["jti"] for r in await db.pool.fetch("SELECT jti FROM revoked_tokens")]
    assert jtis == ["fresh"]


async def test_deleting_a_user_removes_their_revocations(db):
    user = await make_user(db)
    await db.users.revoke_token(user.id, "jti-a", FUTURE)
    await db.pool.execute("DELETE FROM users WHERE id = $1", user.id)
    assert await db.pool.fetchval("SELECT count(*) FROM revoked_tokens") == 0


async def test_revoking_all_tokens_and_one_token_are_independent(db):
    user = await make_user(db)
    await db.users.revoke_token(user.id, "jti-a", FUTURE)
    await db.users.revoke_all_tokens(user.id)
    fresh = await db.users.get_by_id_checking_revocation(user.id, "jti-new")
    assert fresh.token_version == 1  # the version bumped...
    assert await db.users.get_by_id_checking_revocation(user.id, "jti-a") is None  # ...and the one revoked token stays revoked
