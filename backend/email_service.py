"""
Transactional email through Brevo (https://developers.brevo.com/reference/sendtransacemail).

Configure with BREVO_API_KEY plus a sender address you've verified in Brevo
(EMAIL_FROM_ADDRESS). Without a key nothing is sent: the message is logged
instead, so the verification/reset flows can be tried locally with no account.
The link is in that log line, so don't run production without a key.

Sending never raises: a Brevo outage must not fail the request that triggered
the email (these run as background tasks), and for "forgot password" an error
that only appears for real accounts would reveal which emails are registered.
Failures are logged instead.
"""

from __future__ import annotations

import html
import logging
import os

import httpx

logger = logging.getLogger("flyscout.email")

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
TIMEOUT_SECONDS = 10


def app_url() -> str:
    """Where the frontend lives - the base of every link we email."""
    return os.environ.get("APP_URL", "http://localhost:5173").rstrip("/")


def _link(path: str, token: str) -> str:
    # In the fragment, not the query string: a fragment is never sent to the
    # server, so the token stays out of access logs and Referer headers.
    return f"{app_url()}{path}#token={token}"


async def send_email(to_email: str, to_name: str, subject: str, text: str, body_html: str) -> None:
    api_key = os.environ.get("BREVO_API_KEY")
    if not api_key:
        logger.warning("BREVO_API_KEY is not set - not sending %r to %s. Message:\n%s", subject, to_email, text)
        return
    payload = {
        "sender": {
            "name": os.environ.get("EMAIL_FROM_NAME", "FlyScout"),
            "email": os.environ.get("EMAIL_FROM_ADDRESS", ""),
        },
        "to": [{"email": to_email, "name": to_name}],
        "subject": subject,
        "textContent": text,
        "htmlContent": body_html,
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(BREVO_URL, json=payload, headers={"api-key": api_key})
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("Brevo refused or didn't get %r to %s", subject, to_email)


def _render(name: str, intro: str, button: str, link: str, outro: str) -> tuple[str, str]:
    """(plain text, HTML) for a one-button message."""
    text = f"Hi {name},\n\n{intro}\n\n{link}\n\n{outro}\n\n- FlyScout"
    body_html = (
        f"<p>Hi {html.escape(name)},</p><p>{html.escape(intro)}</p>"
        f'<p><a href="{html.escape(link)}" style="display:inline-block;padding:10px 20px;background:#2563eb;'
        f'color:#ffffff;border-radius:8px;text-decoration:none;font-weight:600">{html.escape(button)}</a></p>'
        f"<p>Or paste this into your browser:<br>{html.escape(link)}</p>"
        f"<p>{html.escape(outro)}</p><p>- FlyScout</p>"
    )
    return text, body_html


async def send_verification_email(email: str, name: str, token: str, valid_for: str) -> None:
    text, body_html = _render(
        name,
        "Confirm your email address to finish setting up your FlyScout account.",
        "Verify my email",
        _link("/verify-email", token),
        f"This link works once and expires in {valid_for}. If you didn't create an account, ignore this email.",
    )
    await send_email(email, name, "Confirm your FlyScout email", text, body_html)


async def send_account_deleted_email(email: str, name: str) -> None:
    """A heads-up for the address on file, so an account deleted by someone else
    (a stolen session plus a guessed password) isn't silent."""
    text = (
        f"Hi {name},\n\nYour FlyScout account, with its chats and saved preferences, has been deleted.\n\n"
        "If this wasn't you, someone had your password - there's nothing left to recover, "
        "but you should change that password anywhere else you use it.\n\n- FlyScout"
    )
    body_html = (
        f"<p>Hi {html.escape(name)},</p>"
        "<p>Your FlyScout account, with its chats and saved preferences, has been deleted.</p>"
        "<p>If this wasn't you, someone had your password - there's nothing left to recover, "
        "but you should change that password anywhere else you use it.</p><p>- FlyScout</p>"
    )
    await send_email(email, name, "Your FlyScout account was deleted", text, body_html)


async def send_email_change_email(new_email: str, name: str, token: str, valid_for: str) -> None:
    """Goes to the NEW address: only someone who can read it can complete the change."""
    text, body_html = _render(
        name,
        "Confirm this address to use it for your FlyScout account. Until you do, your account keeps its current email.",
        "Confirm new email",
        _link("/confirm-email-change", token),
        f"This link works once and expires in {valid_for}. If you didn't ask for this, ignore this email.",
    )
    await send_email(new_email, name, "Confirm your new FlyScout email", text, body_html)


async def send_email_changed_notice(old_email: str, name: str, new_email: str) -> None:
    """Goes to the OLD address, so a change by someone else isn't silent."""
    text = (
        f"Hi {name},\n\nThe email address on your FlyScout account was changed to {new_email}.\n\n"
        "If this was you, there's nothing to do. If not, someone else has your password. Contact us right away "
        "and change that password anywhere else you use it.\n\n- FlyScout"
    )
    body_html = (
        f"<p>Hi {html.escape(name)},</p>"
        f"<p>The email address on your FlyScout account was changed to {html.escape(new_email)}.</p>"
        "<p>If this was you, there's nothing to do. If not, someone else has your password. Contact us right away "
        "and change that password anywhere else you use it.</p><p>- FlyScout</p>"
    )
    await send_email(old_email, name, "Your FlyScout email address was changed", text, body_html)


async def send_password_changed_email(email: str, name: str) -> None:
    """Tells the address on file that the password changed - the only warning
    the real owner gets if someone else did it."""
    text = (
        f"Hi {name},\n\nYour FlyScout password was just changed, and every other device was signed out.\n\n"
        "If this was you, there's nothing to do. If not, reset your password right away from the sign-in page.\n\n- FlyScout"
    )
    body_html = (
        f"<p>Hi {html.escape(name)},</p>"
        "<p>Your FlyScout password was just changed, and every other device was signed out.</p>"
        "<p>If this was you, there's nothing to do. If not, reset your password right away from the sign-in page.</p>"
        "<p>- FlyScout</p>"
    )
    await send_email(email, name, "Your FlyScout password was changed", text, body_html)


async def send_password_reset_email(email: str, name: str, token: str, valid_for: str) -> None:
    text, body_html = _render(
        name,
        "We got a request to reset your FlyScout password. Use the link below to choose a new one.",
        "Reset my password",
        _link("/reset-password", token),
        f"This link works once and expires in {valid_for}. If you didn't ask for this, ignore this email - "
        "your password hasn't changed.",
    )
    await send_email(email, name, "Reset your FlyScout password", text, body_html)
