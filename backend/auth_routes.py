"""
Registration/login HTTP endpoints, mounted on the main FastAPI app.
"""

from __future__ import annotations

import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field

import email_service
from auth import Session, create_access_token, get_current_session, get_current_user, issue_ws_ticket
import rate_limit
from users import CHANGE_EMAIL, EMAIL_VERIFICATION, PASSWORD_RESET, EmailAlreadyRegistered, User, user_store

VERIFICATION_TTL = datetime.timedelta(hours=24)
PASSWORD_RESET_TTL = datetime.timedelta(hours=1)
EMAIL_CHANGE_TTL = datetime.timedelta(hours=1)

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


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=200)


class ChangeEmailRequest(BaseModel):
    new_email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class WsTicketResponse(BaseModel):
    ticket: str


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    email_verified: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user),
        user=_user_out(user),
    )


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, name=user.name, email=user.email, email_verified=user.email_verified)


async def _send_verification_email(user: User) -> None:
    """Background task: mint a fresh link (replacing any earlier one) and email it."""
    token = await user_store.create_email_token(user.id, EMAIL_VERIFICATION, VERIFICATION_TTL)
    await email_service.send_verification_email(user.email, user.name, token, "24 hours")


async def _send_password_reset_email(email: str) -> None:
    """Background task. Runs after the response, so how long it takes (or
    whether the address even has an account) can't be told from the reply."""
    user = await user_store.get_by_email(email)
    if user is None:
        return
    token = await user_store.create_email_token(user.id, PASSWORD_RESET, PASSWORD_RESET_TTL)
    await email_service.send_password_reset_email(user.email, user.name, token, "1 hour")


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, background: BackgroundTasks) -> TokenResponse:
    if (wait := await rate_limit.register_per_ip.hit(rate_limit.client_ip(request))) is not None:
        raise rate_limit.too_many_requests(wait, "Too many sign-ups from this network.")
    try:
        user = await user_store.create_user(body.name, body.email, body.password)
    except EmailAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists."
        ) from None
    background.add_task(_send_verification_email, user)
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
    return _user_out(current_user)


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


@router.post("/verify-email", response_model=UserOut)
async def verify_email(body: VerifyEmailRequest, request: Request) -> UserOut:
    """Redeems the link from the verification email. Needs no sign-in: people
    open these on whichever device their mail is on."""
    if (wait := await rate_limit.verify_email_per_ip.hit(rate_limit.client_ip(request))) is not None:
        raise rate_limit.too_many_requests(wait, "Too many attempts.")
    user = await user_store.verify_email(body.token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This link is invalid or has expired."
        )
    return _user_out(user)


@router.post("/resend-verification", status_code=status.HTTP_204_NO_CONTENT)
async def resend_verification(
    background: BackgroundTasks, current_user: User = Depends(get_current_user)
) -> None:
    if (wait := await rate_limit.resend_verification_per_user.hit(current_user.id)) is not None:
        raise rate_limit.too_many_requests(wait, "A verification email was sent recently.")
    if not current_user.email_verified:
        background.add_task(_send_verification_email, current_user)


@router.post("/forgot-password", status_code=status.HTTP_204_NO_CONTENT)
async def forgot_password(body: ForgotPasswordRequest, request: Request, background: BackgroundTasks) -> None:
    """Emails a reset link if the address has an account. The answer is the
    same 204 either way - anything else would let a stranger test which emails
    are registered. The limits count every request, known address or not, for
    the same reason."""
    if (wait := await rate_limit.forgot_password_per_ip.hit(rate_limit.client_ip(request))) is not None:
        raise rate_limit.too_many_requests(wait, "Too many password reset requests from this network.")
    if (wait := await rate_limit.forgot_password_per_email.hit(body.email.strip().lower())) is not None:
        raise rate_limit.too_many_requests(wait, "A reset email was requested for this address recently.")
    background.add_task(_send_password_reset_email, body.email)


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(body: ResetPasswordRequest, request: Request) -> None:
    """Sets a new password from the emailed link. Every existing session ends;
    the user signs in again with the new password."""
    if (wait := await rate_limit.reset_password_per_ip.hit(rate_limit.client_ip(request))) is not None:
        raise rate_limit.too_many_requests(wait, "Too many attempts.")
    if await user_store.reset_password(body.token, body.password) is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This link is invalid or has expired."
        )


@router.post("/delete-account", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    body: DeleteAccountRequest, background: BackgroundTasks, current_user: User = Depends(get_current_user)
) -> None:
    """Permanently deletes the signed-in user and all their data, after
    re-asking for the password (a session alone isn't enough for something
    irreversible). A wrong password is a 403, not a 401: the frontend treats a
    401 as 'your session died' and signs out. Every token for the account dies
    with the row, and an open chat closes at its next message."""
    if (wait := await rate_limit.delete_account_failures.blocked(current_user.id)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many incorrect passwords.")
    if not await user_store.password_matches(current_user.id, body.password):
        await rate_limit.delete_account_failures.record(current_user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Incorrect password.")
    await user_store.delete_user(current_user.id)
    await rate_limit.delete_account_failures.reset(current_user.id)
    background.add_task(email_service.send_account_deleted_email, current_user.email, current_user.name)


@router.post("/change-password", response_model=TokenResponse)
async def change_password(
    body: ChangePasswordRequest, background: BackgroundTasks, current_user: User = Depends(get_current_user)
) -> TokenResponse:
    """Changes the signed-in user's password, re-asking for the current one.
    Every other session ends; this device gets a fresh token in the reply. A
    wrong current password is a 403, not a 401 (see delete_account), and is
    rate-limited so a stolen session can't brute-force the password here."""
    if (wait := await rate_limit.change_password_failures.blocked(current_user.id)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many incorrect passwords.")
    if not await user_store.password_matches(current_user.id, body.current_password):
        await rate_limit.change_password_failures.record(current_user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Incorrect current password.")
    await rate_limit.change_password_failures.reset(current_user.id)
    updated = await user_store.change_password(current_user.id, body.new_password)
    background.add_task(email_service.send_password_changed_email, updated.email, updated.name)
    return _token_response(updated)


async def _send_email_change_email(user: User, new_email: str) -> None:
    """Background task: mint the link (replacing any earlier pending change) and
    send it to the NEW address."""
    token = await user_store.create_email_token(user.id, CHANGE_EMAIL, EMAIL_CHANGE_TTL, payload=new_email)
    await email_service.send_email_change_email(new_email, user.name, token, "1 hour")


@router.post("/change-email", status_code=status.HTTP_204_NO_CONTENT)
async def change_email(
    body: ChangeEmailRequest, background: BackgroundTasks, current_user: User = Depends(get_current_user)
) -> None:
    """Starts an email change: re-asks for the password, then emails a link to
    the NEW address. The account keeps its current email until that link is
    opened. If the new address already belongs to an account the answer is
    still 204 and nothing is sent - saying otherwise would reveal who is
    registered. A wrong password is a 403, rate-limited like the others."""
    if (wait := await rate_limit.change_email_failures.blocked(current_user.id)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many incorrect passwords.")
    if (wait := await rate_limit.change_email_per_user.hit(current_user.id)) is not None:
        raise rate_limit.too_many_requests(wait, "Too many email change requests.")
    if not await user_store.password_matches(current_user.id, body.password):
        await rate_limit.change_email_failures.record(current_user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Incorrect password.")
    await rate_limit.change_email_failures.reset(current_user.id)
    new_email = body.new_email.strip().lower()
    if new_email == current_user.email.lower():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That's already your email address.")
    if await user_store.email_in_use(new_email):
        return
    background.add_task(_send_email_change_email, current_user, new_email)


@router.post("/confirm-email-change", response_model=UserOut)
async def confirm_email_change(body: VerifyEmailRequest, request: Request, background: BackgroundTasks) -> UserOut:
    """Redeems the link sent to the new address. Needs no sign-in (people open
    these on whichever device their mail is on). The old address is told."""
    if (wait := await rate_limit.confirm_email_change_per_ip.hit(rate_limit.client_ip(request))) is not None:
        raise rate_limit.too_many_requests(wait, "Too many attempts.")
    try:
        changed = await user_store.confirm_email_change(body.token)
    except EmailAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That email address now belongs to another account."
        ) from None
    if changed is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This link is invalid or has expired."
        )
    user, previous_email = changed
    background.add_task(email_service.send_email_changed_notice, previous_email, user.name, user.email)
    return _user_out(user)
