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
