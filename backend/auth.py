"""
JWT issuance and verification for the FastAPI app.

Tokens carry the user's id as the subject, a `tv` (token version) and a
`jti` (unique id). Every authenticated request re-reads the user row and
rejects the token if the user is gone, their stored token_version has moved
on ("sign out of all devices" bumps it), or this token's jti was revoked by a
plain "Sign out" - one primary-key lookup buys real revocation, and means a
name change shows up immediately.

The chat WebSocket doesn't take the JWT at all: browsers can't set headers
on a WS handshake, and a token in the URL ends up in server/proxy logs. It
takes a short-lived, single-use ticket from POST /api/auth/ws-ticket instead.
"""

from __future__ import annotations

import datetime
import os
import secrets
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import shared_state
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
        "jti": secrets.token_hex(16),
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


@dataclass(frozen=True)
class Session:
    """One validated sign-in: who, which token (`jti`, None for tokens issued
    before jti existed), and when it expires (None for a WebSocket session,
    which borrows the sign-in it was ticketed from)."""

    user: User
    jti: str | None
    expires_at: datetime.datetime | None = None


async def _session_for_token(token: str) -> Session:
    """Validates signature/expiry, then checks the token against the user's
    CURRENT row. Raises InvalidToken for anything that shouldn't get in:
    bad signature, expired, deleted user, a stale token version, or a token
    revoked by a plain sign-out. Tokens issued before `tv` existed count as
    version 0 and tokens before `jti` can't be individually revoked, so both
    keep working until their expiry or the first sign-out-everywhere."""
    claims = decode_access_token(token)
    jti = claims.get("jti")
    user = await user_store.get_by_id_checking_revocation(claims.get("sub", ""), jti)
    if user is None or claims.get("tv", 0) != user.token_version:
        raise InvalidToken("Token is no longer valid")
    expires_at = datetime.datetime.fromtimestamp(claims["exp"], tz=datetime.timezone.utc)
    return Session(user=user, jti=jti, expires_at=expires_at)


async def _user_for_token(token: str) -> User:
    return (await _session_for_token(token)).user


async def session_is_valid(user: User, jti: str | None) -> bool:
    """Is this already-authenticated sign-in STILL valid? The chat loop asks
    before every message, so a sign-out or revocation takes effect on an
    open WebSocket at its next message without waiting for it to disconnect."""
    fresh = await user_store.get_by_id_checking_revocation(user.id, jti)
    return fresh is not None and fresh.token_version == user.token_version


# --- FastAPI dependencies, for regular HTTP routes (Authorization: Bearer <token>) ---


async def get_current_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> Session:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        return await _session_for_token(credentials.credentials)
    except InvalidToken as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e)) from e


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> User:
    return (await get_current_session(credentials)).user


# --- WebSocket auth: single-use tickets --------------------------------------
# Where tickets live (this process, or Redis shared by every worker) is
# shared_state's concern - see there.

WS_TICKET_TTL_SECONDS = 30


async def issue_ws_ticket(user: User, jti: str | None = None) -> str:
    claim = shared_state.TicketClaim(user_id=user.id, token_version=user.token_version, jti=jti)
    return await shared_state.backends.tickets.issue(claim, WS_TICKET_TTL_SECONDS)


async def get_user_from_websocket(websocket: WebSocket) -> Session | None:
    """Returns the Session (user + the sign-in's jti) for a valid, unused
    ?ticket=, or None (caller should close the socket). Redeeming consumes
    the ticket, so a URL that leaks into a log can't be replayed."""
    ticket = websocket.query_params.get("ticket")
    if not ticket:
        return None
    claim = await shared_state.backends.tickets.redeem(ticket)
    if claim is None:
        return None
    # The ticket was minted moments ago from a validated token, but the user
    # could have been revoked in between - re-check.
    user = await user_store.get_by_id_checking_revocation(claim.user_id, claim.jti)
    if user is None or user.token_version != claim.token_version:
        return None
    return Session(user=user, jti=claim.jti)
