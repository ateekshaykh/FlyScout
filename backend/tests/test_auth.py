import datetime

import jwt
import pytest

import auth
from users import User

USER = User(id="u-1", name="Ada", email="ada@example.com")


def test_token_round_trip():
    claims = auth.decode_access_token(auth.create_access_token(USER))
    assert (claims["sub"], claims["name"], claims["email"]) == ("u-1", "Ada", "ada@example.com")
    assert auth._claims_to_user(claims) == USER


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
