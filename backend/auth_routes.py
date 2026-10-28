"""
Registration/login HTTP endpoints, mounted on the main FastAPI app.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field

from auth import Session, create_access_token, get_current_session, get_current_user, issue_ws_ticket
import rate_limit
from users import EmailAlreadyRegistered, User, user_store

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UpdateProfileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class WsTicketResponse(BaseModel):
    ticket: str


class UserOut(BaseModel):
    id: str
    name: str
    email: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user),
        user=UserOut(id=user.id, name=user.name, email=user.email),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request) -> TokenResponse:
    if (wait := await rate_limit.register_per_ip.hit(rate_limit.client_ip(request))) is not None:
        raise rate_limit.too_many_requests(wait, "Too many sign-ups from this network.")
    try:
        user = await user_store.create_user(body.name, body.email, body.password)
    except EmailAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists."
        ) from None
    return _token_response(user)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request) -> TokenResponse:
    ip = rate_limit.client_ip(request)
    if (wait := await rate_limit.login_per_ip.hit(ip)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many sign-in attempts.")
    # Failures are counted per (IP, email): see rate_limit.py for why not per email alone.
    failure_key = f"{ip}|{body.email.strip().lower()}"
    if (wait := await rate_limit.login_failures.blocked(failure_key)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many failed sign-in attempts for this account.")
    user = await user_store.verify_credentials(body.email, body.password)
    if user is None:
        await rate_limit.login_failures.record(failure_key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password.")
    await rate_limit.login_failures.reset(failure_key)
    return _token_response(user)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(id=current_user.id, name=current_user.name, email=current_user.email)


@router.patch("/me", response_model=TokenResponse)
async def update_profile(
    body: UpdateProfileRequest, current_user: User = Depends(get_current_user)
) -> TokenResponse:
    # Tokens no longer carry the name (it's read from the DB per request),
    # but the frontend stores the response's token+user pair as-is, so keep
    # returning a fresh one.
    updated = await user_store.update_name(current_user.id, body.name)
    return _token_response(updated)


@router.post("/ws-ticket", response_model=WsTicketResponse)
async def ws_ticket(session: Session = Depends(get_current_session)) -> WsTicketResponse:
    """Short-lived, single-use credential for opening the chat WebSocket -
    see auth.py for why the JWT itself never goes in the WS URL. It remembers
    which sign-in it came from, so signing out invalidates it too."""
    if (wait := await rate_limit.ws_ticket_per_user.hit(session.user.id)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many connection attempts.")
    return WsTicketResponse(ticket=await issue_ws_ticket(session.user, session.jti))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(session: Session = Depends(get_current_session)) -> None:
    """Signs out THIS sign-in only: its token stops working server-side right
    away (other devices are untouched - see /logout-all for those). A second
    call just gets a 401, since the token is already dead. A token issued
    before jti existed can't be revoked one by one, so for it this is a
    no-op until it expires."""
    if session.jti and session.expires_at:
        await user_store.revoke_token(session.user.id, session.jti, session.expires_at)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(current_user: User = Depends(get_current_user)) -> None:
    """Revokes every token issued to this user (all devices, this one too)."""
    await user_store.revoke_all_tokens(current_user.id)
