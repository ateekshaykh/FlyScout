"""Brevo sending: what we post, and that no failure ever escapes."""
import json

import httpx
import pytest

import email_service


@pytest.fixture
def brevo(monkeypatch):
    """Routes email_service's HTTP client to a handler. The fixture value has
    `.calls` (every request made) and `.respond` (swap it to change the reply)."""

    class Brevo:
        calls: list[httpx.Request] = []

        def respond(self, request):
            return httpx.Response(201, json={"messageId": "<1@x>"})

    fake = Brevo()
    fake.calls = []

    def handler(request):
        fake.calls.append(request)
        return fake.respond(request)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        email_service.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test")
    monkeypatch.setenv("EMAIL_FROM_ADDRESS", "no-reply@flyscout.test")
    monkeypatch.setenv("APP_URL", "https://app.flyscout.test/")
    return fake


async def test_posts_the_message_to_brevo_with_the_api_key(brevo):
    await email_service.send_verification_email("ada@example.com", "Ada", "tok123", "24 hours")
    (request,) = brevo.calls
    assert str(request.url) == email_service.BREVO_URL and request.headers["api-key"] == "xkeysib-test"
    body = json.loads(request.content)
    assert body["sender"] == {"name": "FlyScout", "email": "no-reply@flyscout.test"}
    assert body["to"] == [{"email": "ada@example.com", "name": "Ada"}]
    link = "https://app.flyscout.test/verify-email#token=tok123"  # fragment: never reaches server logs
    assert link in body["textContent"] and link in body["htmlContent"]


async def test_names_are_escaped_in_the_html_body(brevo):
    await email_service.send_verification_email("x@example.com", "<script>alert(1)</script>", "t", "24 hours")
    body = json.loads(brevo.calls[0].content)
    assert "<script>" not in body["htmlContent"] and "&lt;script&gt;" in body["htmlContent"]


async def test_without_an_api_key_it_logs_instead_of_sending(brevo, monkeypatch, caplog):
    monkeypatch.delenv("BREVO_API_KEY")
    with caplog.at_level("WARNING", logger="flyscout.email"):
        await email_service.send_verification_email("ada@example.com", "Ada", "tok123", "24 hours")
    assert brevo.calls == [] and "tok123" in caplog.text and "BREVO_API_KEY" in caplog.text


async def test_a_brevo_error_is_logged_not_raised(brevo, caplog):
    brevo.respond = lambda request: httpx.Response(401, json={"message": "Key not found"})
    with caplog.at_level("ERROR", logger="flyscout.email"):
        await email_service.send_verification_email("ada@example.com", "Ada", "t", "24 hours")
    assert "Brevo refused" in caplog.text


async def test_a_network_failure_is_logged_not_raised(brevo, caplog):
    def boom(request):
        raise httpx.ConnectError("no route")

    brevo.respond = boom
    with caplog.at_level("ERROR", logger="flyscout.email"):
        await email_service.send_verification_email("ada@example.com", "Ada", "t", "24 hours")
    assert "Brevo refused" in caplog.text


def test_app_url_defaults_to_the_vite_dev_server(monkeypatch):
    monkeypatch.delenv("APP_URL", raising=False)
    assert email_service.app_url() == "http://localhost:5173"


async def test_password_reset_email_links_to_the_reset_page(brevo):
    await email_service.send_password_reset_email("ada@example.com", "Ada", "rst456", "1 hour")
    body = json.loads(brevo.calls[0].content)
    assert body["subject"] == "Reset your FlyScout password"
    assert "https://app.flyscout.test/reset-password#token=rst456" in body["textContent"]
    assert "expires in 1 hour" in body["textContent"] and "ignore this email" in body["textContent"]


async def test_the_goodbye_email_says_what_was_deleted(brevo):
    await email_service.send_account_deleted_email("ada@example.com", "Ada")
    body = json.loads(brevo.calls[0].content)
    assert body["subject"] == "Your FlyScout account was deleted"
    assert "has been deleted" in body["textContent"] and "If this wasn't you" in body["htmlContent"]


async def test_the_password_changed_email_warns_the_owner(brevo):
    await email_service.send_password_changed_email("ada@example.com", "Ada")
    body = json.loads(brevo.calls[0].content)
    assert body["subject"] == "Your FlyScout password was changed"
    assert "every other device was signed out" in body["textContent"] and "reset your password" in body["htmlContent"]


async def test_the_change_link_goes_to_the_new_address_and_the_notice_to_the_old_one(brevo):
    await email_service.send_email_change_email("grace@example.com", "Ada", "chg789", "1 hour")
    await email_service.send_email_changed_notice("ada@example.com", "Ada", "grace@example.com")
    link_mail, notice = (json.loads(c.content) for c in brevo.calls)
    assert link_mail["to"][0]["email"] == "grace@example.com"
    assert "https://app.flyscout.test/confirm-email-change#token=chg789" in link_mail["textContent"]
    assert notice["to"][0]["email"] == "ada@example.com" and "changed to grace@example.com" in notice["textContent"]
