"""
JWT issuance and verification for the FastAPI app.

Tokens carry the user's id as the subject plus a `tv` (token version)
claim. Every authenticated request re-reads the user row and rejects the
token if the user is gone or their stored token_version has moved on - one
cheap primary-key lookup buys real revocation ("sign out everywhere" bumps
the version) and means a name change shows up immediately.

The chat WebSocket doesn't take the JWT at all: browsers can't set headers
on a WS handshake, and a token in the URL ends up in server/proxy logs. It
takes a short-lived, single-use ticket from POST /api/auth/ws-ticket instead.
"""

from __future__ import annotations

import datetime
import os
import secrets
import time

import jwt
from fastapi import Depends, HTTPException, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from users import User, user_store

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
        "tv": user.token_version,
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


async def _user_for_token(token: str) -> User:
    """Validates signature/expiry, then checks the token against the user's
    CURRENT row. Raises InvalidToken for anything that shouldn't get in:
    bad signature, expired, deleted user, or a revoked (stale-version) token.
    Tokens issued before `tv` existed count as version 0, so they keep
    working until the first revocation."""
    claims = decode_access_token(token)
    user = await user_store.get_by_id(claims.get("sub", ""))
    if user is None or claims.get("tv", 0) != user.token_version:
        raise InvalidToken("Token is no longer valid")
    return user


# --- FastAPI dependency, for regular HTTP routes (Authorization: Bearer <token>) ---


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        return await _user_for_token(credentials.credentials)
    except InvalidToken as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e)) from e


# --- WebSocket auth: single-use tickets --------------------------------------
# Held in this process's memory, so with multiple backend workers a ticket
# must be redeemed by the worker that issued it - move this to Redis/Postgres
# before scaling out.

WS_TICKET_TTL_SECONDS = 30
_ws_tickets: dict[str, tuple[User, float]] = {}  # ticket -> (user, expires_at monotonic)


def issue_ws_ticket(user: User) -> str:
    now = time.monotonic()
    for stale in [t for t, (_, exp) in _ws_tickets.items() if exp <= now]:
        del _ws_tickets[stale]
    ticket = secrets.token_urlsafe(32)
    _ws_tickets[ticket] = (user, now + WS_TICKET_TTL_SECONDS)
    return ticket


async def get_user_from_websocket(websocket: WebSocket) -> User | None:
    """Returns the User for a valid, unused ?ticket=, or None (caller should
    close the socket). Redeeming consumes the ticket, so a URL that leaks
    into a log can't be replayed."""
    ticket = websocket.query_params.get("ticket")
    entry = _ws_tickets.pop(ticket, None) if ticket else None
    if entry is None or entry[1] <= time.monotonic():
        return None
    # The ticket was minted moments ago from a validated token, but the user
    # could have been revoked in between - re-check.
    user = await user_store.get_by_id(entry[0].id)
    if user is None or user.token_version != entry[0].token_version:
        return None
    return user
