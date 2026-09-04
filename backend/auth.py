"""
JWT issuance and verification for the FastAPI app.

Tokens carry the user's id/email/name as claims, so authenticated requests
don't need a DB round-trip to know who's calling - just a signature check.
That's a deliberate tradeoff: a name/email change won't take effect until
the user's token is reissued (next login), which is fine for this app.
"""

from __future__ import annotations

import datetime
import os

import jwt
from fastapi import Depends, HTTPException, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from users import User

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7

_security = HTTPBearer(auto_error=False)


def _secret_key() -> str:
    key = os.environ.get("JWT_SECRET_KEY")
    if not key:
        raise RuntimeError(
            "JWT_SECRET_KEY is not set - add it to backend/.env "
            "(generate one with: python -c \"import secrets; print(secrets.token_hex(32))\")"
        )
    return key


def create_access_token(user: User) -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.name,
        "iat": now,
        "exp": now + datetime.timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, _secret_key(), algorithm=ALGORITHM)


class InvalidToken(Exception):
    pass


def decode_access_token(token: str) -> dict:
    """Returns the token's claims, or raises InvalidToken (expired or malformed)."""
    try:
        return jwt.decode(token, _secret_key(), algorithms=[ALGORITHM])
    except jwt.PyJWTError as e:
        raise InvalidToken(str(e)) from e


def _claims_to_user(claims: dict) -> User:
    return User(id=claims["sub"], name=claims["name"], email=claims["email"])


# --- FastAPI dependency, for regular HTTP routes (Authorization: Bearer <token>) ---


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        claims = decode_access_token(credentials.credentials)
    except InvalidToken as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e)) from e
    return _claims_to_user(claims)


# --- WebSocket auth: browsers can't set custom headers on the WS handshake, ---
# --- so the token travels as a query param instead: /api/ws/chat?token=... ---


async def get_user_from_websocket(websocket: WebSocket) -> User | None:
    """Returns the User for a valid ?token=, or None (caller should close the socket)."""
    token = websocket.query_params.get("token")
    if not token:
        return None
    try:
        claims = decode_access_token(token)
    except InvalidToken:
        return None
    return _claims_to_user(claims)
