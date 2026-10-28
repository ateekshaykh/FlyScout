import datetime

import jwt
import pytest
from fastapi import HTTPException

import auth
import shared_state
from users import User

USER = User(id="u-1", name="Ada", email="ada@example.com", token_version=0)


@pytest.fixture
def db(monkeypatch):
    """Stands in for user_store.get_by_id: a dict of id -> current User row."""
    rows: dict[str, User] = {USER.id: USER}

    async def get_by_id(user_id):
        return rows.get(user_id)

    monkeypatch.setattr(auth.user_store, "get_by_id", get_by_id)
    return rows


def test_token_round_trip():
    claims = auth.decode_access_token(auth.create_access_token(USER))
    assert (claims["sub"], claims["tv"]) == ("u-1", 0)


def test_garbage_token_rejected():
    with pytest.raises(auth.InvalidToken):
        auth.decode_access_token("not-a-jwt")


def test_token_signed_with_other_key_rejected():
    forged = jwt.encode({"sub": "u-1"}, "some-other-key-of-decent-length-123456", algorithm=auth.ALGORITHM)
    with pytest.raises(auth.InvalidToken):
        auth.decode_access_token(forged)


def test_expired_token_rejected():
    past = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    expired = jwt.encode({"sub": "u-1", "exp": past}, auth._secret_key(), algorithm=auth.ALGORITHM)
    with pytest.raises(auth.InvalidToken):
        auth.decode_access_token(expired)


def test_missing_secret_raises(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        auth.create_access_token(USER)


# --- revocation ---------------------------------------------------------------


async def test_valid_token_returns_fresh_db_user(db):
    token = auth.create_access_token(USER)
    db[USER.id] = User(id="u-1", name="Ada Renamed", email="ada@example.com", token_version=0)
    assert (await auth._user_for_token(token)).name == "Ada Renamed"


async def test_revoked_token_rejected(db):
    token = auth.create_access_token(USER)
    db[USER.id] = User(id="u-1", name="Ada", email="ada@example.com", token_version=1)  # revoke_all_tokens ran
    with pytest.raises(auth.InvalidToken):
        await auth._user_for_token(token)
    # ...but a token minted after the bump works.
    assert (await auth._user_for_token(auth.create_access_token(db[USER.id]))).id == "u-1"


async def test_deleted_user_rejected(db):
    token = auth.create_access_token(USER)
    del db[USER.id]
    with pytest.raises(auth.InvalidToken):
        await auth._user_for_token(token)


async def test_legacy_token_without_tv_counts_as_version_zero(db):
    legacy = jwt.encode({"sub": "u-1", "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)},
                        auth._secret_key(), algorithm=auth.ALGORITHM)
    assert (await auth._user_for_token(legacy)).id == "u-1"
    db[USER.id] = User(id="u-1", name="Ada", email="ada@example.com", token_version=1)
    with pytest.raises(auth.InvalidToken):
        await auth._user_for_token(legacy)


async def test_get_current_user_maps_invalid_to_401(db):
    from fastapi.security import HTTPAuthorizationCredentials

    with pytest.raises(HTTPException) as exc:
        await auth.get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials="junk"))
    assert exc.value.status_code == 401
    with pytest.raises(HTTPException) as exc:
        await auth.get_current_user(None)
    assert exc.value.status_code == 401


# --- websocket tickets --------------------------------------------------------


class FakeWS:
    def __init__(self, ticket=None):
        self.query_params = {"ticket": ticket} if ticket else {}


async def test_ticket_is_single_use(db):
    ticket = await auth.issue_ws_ticket(USER)
    assert (await auth.get_user_from_websocket(FakeWS(ticket))).id == "u-1"
    assert await auth.get_user_from_websocket(FakeWS(ticket)) is None


async def test_unknown_or_missing_ticket_rejected(db):
    assert await auth.get_user_from_websocket(FakeWS("nope")) is None
    assert await auth.get_user_from_websocket(FakeWS()) is None


async def test_jwt_is_not_accepted_as_ticket(db):
    assert await auth.get_user_from_websocket(FakeWS(auth.create_access_token(USER))) is None


async def test_expired_ticket_rejected(db):
    now = [1000.0]
    shared_state.backends.tickets = shared_state.MemoryTicketStore(clock=lambda: now[0])
    ticket = await auth.issue_ws_ticket(USER)
    now[0] += auth.WS_TICKET_TTL_SECONDS + 1
    assert await auth.get_user_from_websocket(FakeWS(ticket)) is None


async def test_ticket_rejected_if_user_revoked_after_issue(db):
    ticket = await auth.issue_ws_ticket(USER)
    db[USER.id] = User(id="u-1", name="Ada", email="ada@example.com", token_version=1)
    assert await auth.get_user_from_websocket(FakeWS(ticket)) is None
