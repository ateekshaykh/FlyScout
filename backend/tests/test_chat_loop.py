"""A failing turn must not end the WebSocket connection."""
import pytest
from fastapi import WebSocketDisconnect

import main
from preferences import Preferences
from users import User


class FakeWebSocket:
    def __init__(self, incoming):
        self.incoming = list(incoming)
        self.sent: list[dict] = []

    async def receive_text(self):
        if not self.incoming:
            raise WebSocketDisconnect()
        return self.incoming.pop(0)

    async def send_json(self, data):
        self.sent.append(data)


class _Result:
    async def stream_events(self):
        return
        yield  # makes this an (empty) async generator


@pytest.fixture
def stubbed(monkeypatch):
    async def get_prefs(user_id):
        return Preferences()

    async def append(*a, **k):
        pass

    async def still_valid(user, jti):
        return True

    monkeypatch.setattr(main, "session_is_valid", still_valid)
    monkeypatch.setattr(main.preference_store, "get", get_prefs)
    monkeypatch.setattr(main, "build_agent", lambda prefs: object())
    monkeypatch.setattr(main, "_safe_append_message", append)


async def test_turn_error_keeps_connection_alive(stubbed, monkeypatch):
    calls = []

    def run_streamed(agent, text, **kw):
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("OpenAI is down")
        return _Result()

    monkeypatch.setattr(main.Runner, "run_streamed", staticmethod(run_streamed))

    ws = FakeWebSocket(["first", "second"])
    await main._run_chat_loop(ws, User(id="u", name="N", email="e@x.io"), chat_id="c1")

    assert calls == ["first", "second"]  # the second message was still served
    assert [m["type"] for m in ws.sent] == ["error", "done"]


# --- optional gate: confirm your email before chatting -----------------------------------


@pytest.fixture
def gate(stubbed, monkeypatch):
    """Switch on, with a user store whose row says whether the email is verified."""
    state = {"verified": False, "messages_run": 0, "lookups": 0}

    async def get_by_id(user_id):
        state["lookups"] += 1
        return User(id=user_id, name="N", email="e@x.io", email_verified=state["verified"])

    def run_streamed(agent, text, **kw):
        state["messages_run"] += 1
        return _Result()

    monkeypatch.setattr(main.user_store, "get_by_id", get_by_id)
    monkeypatch.setattr(main.Runner, "run_streamed", staticmethod(run_streamed))
    return state


async def test_an_unverified_account_is_told_to_confirm_and_nothing_runs(gate, monkeypatch):
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "1")
    ws = FakeWebSocket(["hello", "hello again"])
    await main._run_chat_loop(ws, User(id="u", name="N", email="e@x.io"), chat_id="c1")
    assert ws.sent == [{"type": "error", "text": main.UNVERIFIED_NOTICE}] * 2  # told each time, socket stays open
    assert gate["messages_run"] == 0


async def test_a_verified_account_chats_normally_with_the_gate_on(gate, monkeypatch):
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "1")
    gate["verified"] = True
    ws = FakeWebSocket(["hello"])
    await main._run_chat_loop(ws, User(id="u", name="N", email="e@x.io"), chat_id="c1")
    assert gate["messages_run"] == 1 and [m["type"] for m in ws.sent] == ["done"]


async def test_verifying_mid_conversation_unblocks_the_open_chat(gate, monkeypatch):
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "1")

    class Flipping(FakeWebSocket):
        async def send_json(self, data):
            await super().send_json(data)
            gate["verified"] = True  # they clicked the link after the first refusal

    ws = Flipping(["first", "second"])
    await main._run_chat_loop(ws, User(id="u", name="N", email="e@x.io"), chat_id="c1")
    assert ws.sent[0]["text"] == main.UNVERIFIED_NOTICE and gate["messages_run"] == 1


async def test_the_gate_is_off_by_default_and_then_costs_no_lookup(gate, monkeypatch):
    monkeypatch.delenv("REQUIRE_VERIFIED_EMAIL", raising=False)
    ws = FakeWebSocket(["hello"])
    await main._run_chat_loop(ws, User(id="u", name="N", email="e@x.io"), chat_id="c1")
    assert gate["messages_run"] == 1 and gate["lookups"] == 0


async def test_a_deleted_account_is_not_blocked_by_the_gate_itself(gate, monkeypatch):
    # (session_is_valid already ends such a chat; the gate must not misreport it as "unverified".)
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "1")

    async def gone(user_id):
        return None

    monkeypatch.setattr(main.user_store, "get_by_id", gone)
    assert await main._blocked_by_unverified_email(User(id="u", name="N", email="e@x.io")) is False
