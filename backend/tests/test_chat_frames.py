"""What the chat loop sends over the socket and saves, turn by turn: text
streaming, the structured card frames, persistence, resuming, and the
WebSocket handshake rejections."""
import pytest
from agents.stream_events import RawResponsesStreamEvent
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from openai.types.responses import ResponseTextDeltaEvent

import auth
import main
import rate_limit
from chats import Chat
from preferences import Preferences
from users import User

USER = User(id="u-1", name="Ada", email="ada@example.com")


class FakeWebSocket:
    def __init__(self, incoming):
        self.incoming = list(incoming)
        self.sent: list[dict] = []
        self.closed_with: int | None = None

    async def close(self, code=1000):
        self.closed_with = code

    async def receive_text(self):
        if not self.incoming:
            raise WebSocketDisconnect()
        return self.incoming.pop(0)

    async def send_json(self, data):
        self.sent.append(data)

    @property
    def types(self):
        return [m["type"] for m in self.sent]


def delta(text):
    return RawResponsesStreamEvent(
        data=ResponseTextDeltaEvent(content_index=0, delta=text, item_id="i", logprobs=[], output_index=0, sequence_number=0, type="response.output_text.delta")
    )


class Result:
    def __init__(self, deltas):
        self.deltas = deltas

    async def stream_events(self):
        for d in self.deltas:
            yield delta(d)


class FakeChatStore:
    def __init__(self):
        self.created: list[tuple[str, str]] = []
        self.rows: list[tuple] = []  # (chat_id, kind, kwargs)
        self.fail_appends = False
        self.chats = {"existing-chat": USER.id}

    async def create_chat(self, user_id, title):
        self.created.append((user_id, title))
        return Chat(id="new-chat", title=title, updated_at="now")

    async def append_message(self, chat_id, kind, **kwargs):
        if self.fail_appends:
            raise RuntimeError("database is down")
        self.rows.append((chat_id, kind, kwargs))

    async def get_chat(self, chat_id, user_id):
        return Chat(id=chat_id, title="t", updated_at="now") if self.chats.get(chat_id) == user_id else None


class Harness:
    """Replaces Runner.run_streamed with a script per turn: each entry is
    (text deltas, a callable that mutates the SessionState the way a tool would)."""

    def __init__(self):
        self.turns: list = []
        self.contexts: list = []
        self.agents_built: list = []

    def script(self, deltas=(), mutate=None):
        self.turns.append((list(deltas), mutate))

    def run_streamed(self, agent, text, session=None, context=None):
        deltas, mutate = self.turns.pop(0)
        self.contexts.append(context)
        if mutate:
            mutate(context)
        return Result(deltas)


@pytest.fixture
def h(monkeypatch):
    harness = Harness()
    store = FakeChatStore()
    harness.store = store

    async def get_prefs(user_id):
        return Preferences(max_stops=1)

    def build_agent(prefs):
        harness.agents_built.append(prefs)
        return object()

    monkeypatch.setattr(main.preference_store, "get", get_prefs)
    async def still_valid(user, jti):
        harness.validity_checks.append((user.id, jti))
        return harness.session_valid

    harness.validity_checks = []
    harness.session_valid = True
    monkeypatch.setattr(main, "session_is_valid", still_valid)
    monkeypatch.setattr(main, "build_agent", build_agent)
    monkeypatch.setattr(main, "chat_store", store)
    monkeypatch.setattr(main.Runner, "run_streamed", staticmethod(harness.run_streamed))
    return harness


def itinerary(n, price=1000):
    return {
        "price": price,
        "total_duration": 130,
        "flights": [
            {
                "airline": "IndiGo",
                "flight_number": f"6E {n}",
                "departure_airport": {"id": "BOM", "time": "2026-11-06 06:15"},
                "arrival_airport": {"id": "DEL", "time": "2026-11-06 08:25"},
            }
        ],
    }


# --- text and persistence ------------------------------------------------------------


async def test_new_chat_is_created_lazily_on_the_first_message_and_announced(h):
    h.script(["Hel", "lo!"])
    ws = FakeWebSocket(["Find flights to Delhi"])
    await main._run_chat_loop(ws, USER, chat_id=None)

    assert h.store.created == [("u-1", "Find flights to Delhi")]
    assert ws.sent[0] == {"type": "chat_meta", "chat_id": "new-chat", "title": "Find flights to Delhi"}
    assert ws.sent[1:] == [{"type": "text", "text": "Hel"}, {"type": "text", "text": "lo!"}, {"type": "done"}]
    assert h.store.rows == [
        ("new-chat", "user", {"text": "Find flights to Delhi"}),
        ("new-chat", "assistant", {"text": "Hello!"}),  # the streamed deltas, joined
    ]


async def test_an_abandoned_tab_never_creates_an_empty_chat(h):
    ws = FakeWebSocket([])  # connects, sends nothing, leaves
    await main._run_chat_loop(ws, USER, chat_id=None)
    assert h.store.created == [] and h.store.rows == [] and ws.sent == []


async def test_blank_messages_are_ignored_entirely(h):
    ws = FakeWebSocket(["", "   \n"])
    await main._run_chat_loop(ws, USER, chat_id=None)
    assert ws.sent == [] and h.store.created == []


async def test_resuming_appends_to_the_existing_chat_without_a_new_one(h):
    h.script(["ok"])
    ws = FakeWebSocket(["hi again"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    assert h.store.created == []
    assert "chat_meta" not in ws.types
    assert [(cid, kind) for cid, kind, _ in h.store.rows] == [("existing-chat", "user"), ("existing-chat", "assistant")]


async def test_a_turn_with_no_text_saves_no_empty_assistant_row(h):
    h.script([])
    await main._run_chat_loop(FakeWebSocket(["hi"]), USER, chat_id="existing-chat")
    assert [kind for _, kind, _ in h.store.rows] == ["user"]


async def test_a_database_failure_never_breaks_the_live_turn(h):
    h.store.fail_appends = True
    h.script(["still works"])
    ws = FakeWebSocket(["hi"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    assert ws.types == ["text", "done"]


# --- structured card frames -----------------------------------------------------------


async def test_one_way_results_are_sent_as_flight_cards_and_saved(h):
    def search(state):
        state.itineraries = {1: itinerary(1, 4000), 2: itinerary(2, 5000)}
        state.bookings = {1: {"url": "https://v/1", "book_with": "IndiGo", "price": 3900}, 2: None}
        state.search_params = {"currency": "INR"}

    h.script(["Found some."], search)
    ws = FakeWebSocket(["BOM to DEL"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")

    assert ws.types == ["text", "flights", "done"]  # cards after the intro text, before done
    frame = ws.sent[1]
    assert frame["outbound"] is None
    assert [(c["index"], c["price"], c["booking_url"]) for c in frame["flights"]] == [(1, 3900, "https://v/1"), (2, 5000, None)]
    saved = [(kind, kw) for _, kind, kw in h.store.rows if kind == "flights"]
    assert saved == [("flights", {"payload": {"outbound": None, "flights": frame["flights"]}})]


async def test_round_trip_returns_include_the_chosen_outbound_priced_from_the_cheapest_return(h):
    def pick(state):
        state.itineraries = {1: itinerary(11, 3000), 2: itinerary(12, 2500)}
        state.bookings = {}
        state.outbound_itinerary = itinerary(1)
        state.search_params = {"currency": "INR"}

    h.script(["Returns found."], pick)
    ws = FakeWebSocket(["Use outbound option 1 for this round trip."])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    flights = next(m for m in ws.sent if m["type"] == "flights")
    assert flights["outbound"]["price"] == 2500  # "from" price = cheapest return option
    assert flights["outbound"]["booking_url"] is None  # never independently bookable


async def test_outbound_options_are_sent_for_selection_and_saved(h):
    def search(state):
        state.outbound_options = {1: itinerary(1), 2: itinerary(2)}
        state.outbound_search_params = {"currency": "INR"}

    h.script(["Pick one."], search)
    ws = FakeWebSocket(["round trip BOM DEL"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    assert ws.types == ["text", "outbound_options", "done"]
    options = ws.sent[1]["options"]
    assert [o["index"] for o in options] == [1, 2] and all(o["price"] is None for o in options)
    assert ("existing-chat", "outbound_options", {"payload": {"options": options}}) in h.store.rows


async def test_reseller_lists_are_sent_with_the_searches_currency(h):
    sellers = [{"book_with": "Cleartrip", "price": 900, "url": "https://c", "logo": None}]

    def compare(state):
        state.search_params = {"currency": "USD"}
        state.reseller_options = {3: sellers}

    h.script(["Here they are."], compare)
    ws = FakeWebSocket(["Show booking options for option 3."])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    frame = next(m for m in ws.sent if m["type"] == "reseller_options")
    assert frame == {"type": "reseller_options", "index": 3, "currency": "USD", "sellers": sellers}
    assert ("existing-chat", "reseller_options", {"payload": {"index": 3, "currency": "USD", "sellers": sellers}}) in h.store.rows


async def test_a_chat_only_turn_does_not_resend_earlier_cards(h):
    def search(state):
        state.itineraries = {1: itinerary(1)}
        state.search_params = {"currency": "INR"}

    h.script(["Found."], search)
    h.script(["Anything else?"])  # no tool ran: state is untouched
    ws = FakeWebSocket(["search", "thanks"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    assert ws.types.count("flights") == 1  # results are detected by identity change, so no duplicates


async def test_a_new_search_sends_a_new_set_of_cards(h):
    def search(state):
        state.itineraries = {1: itinerary(1)}  # a fresh dict each time, like the real tools
        state.search_params = {"currency": "INR"}

    h.script(["one"], search)
    h.script(["two"], search)
    ws = FakeWebSocket(["first search", "second search"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")
    assert ws.types.count("flights") == 2


# --- agent memory is per connection, preferences are loaded once -----------------------


async def test_agent_memory_is_fresh_per_connection_but_shared_across_its_turns(h):
    h.script(["a"])
    h.script(["b"])
    await main._run_chat_loop(FakeWebSocket(["one", "two"]), USER, chat_id="existing-chat")
    assert h.contexts[0] is h.contexts[1]  # same SessionState across turns on one connection
    assert h.contexts[0].user_id == "u-1" and h.contexts[0].preferences == Preferences(max_stops=1)
    assert len(h.agents_built) == 1  # built once per connection, with the user's saved preferences
    assert h.agents_built[0] == Preferences(max_stops=1)

    h.script(["c"])
    await main._run_chat_loop(FakeWebSocket(["three"]), USER, chat_id="existing-chat")
    assert h.contexts[2] is not h.contexts[0]  # a second connection starts clean - stale prices/tokens never carry over
    assert len(h.agents_built) == 2


# --- the WebSocket handshake ----------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    loops = []

    async def hold_open(websocket, user, chat_id, jti=None):
        loops.append((user.id, chat_id, jti))
        try:
            await websocket.receive_text()
        except WebSocketDisconnect:
            pass

    monkeypatch.setattr(main, "_run_chat_loop", hold_open)
    main._open_sockets.clear()
    c = TestClient(main.app)  # no `with`: skips the lifespan, so no database
    c.loops = loops
    return c


def test_connection_without_a_valid_ticket_is_refused(client, monkeypatch):
    async def nobody(websocket):
        return None

    monkeypatch.setattr(main, "get_user_from_websocket", nobody)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/ws/chat?ticket=bad"):
            pass
    assert exc.value.code == 4401
    assert client.loops == []


def test_resuming_someone_elses_or_a_missing_chat_is_refused(client, monkeypatch):
    async def user(websocket):
        return auth.Session(user=USER, jti="j-1")

    monkeypatch.setattr(main, "get_user_from_websocket", user)
    monkeypatch.setattr(main, "chat_store", FakeChatStore())
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/ws/chat?ticket=t&chat_id=someone-elses-chat"):
            pass
    assert exc.value.code == 4404
    assert client.loops == []


def test_a_valid_connection_reaches_the_loop_with_its_chat_id(client, monkeypatch):
    async def user(websocket):
        return auth.Session(user=USER, jti="j-1")

    monkeypatch.setattr(main, "get_user_from_websocket", user)
    monkeypatch.setattr(main, "chat_store", FakeChatStore())
    with client.websocket_connect("/api/ws/chat?ticket=t&chat_id=existing-chat"):
        pass
    with client.websocket_connect("/api/ws/chat?ticket=t"):
        pass
    # The sign-in's jti travels with the socket, so the loop can re-check it per message.
    assert client.loops == [("u-1", "existing-chat", "j-1"), ("u-1", None, "j-1")]


def test_health_endpoint(client):
    assert client.get("/").json() == {"status": "ok", "service": "flyscout-api", "frontend": "see web/"}


# --- the sign-in is re-checked before every message ---------------------------------------


async def test_a_signed_out_session_ends_the_chat_at_its_next_message(h):
    h.script(["first reply"])
    ws = FakeWebSocket(["hello", "still there?"])

    original = main.session_is_valid

    async def flips_after_first(user, jti):
        valid = len(h.validity_checks) < 1  # valid for message 1, revoked by message 2
        h.validity_checks.append((user.id, jti))
        return valid

    main.session_is_valid = flips_after_first
    try:
        await main._run_chat_loop(ws, USER, chat_id="existing-chat", jti="j-1")
    finally:
        main.session_is_valid = original

    assert h.contexts and len(h.contexts) == 1  # the agent ran for message 1 only
    assert ws.sent[-1] == {"type": "error", "text": "Your session has ended - please sign in again."}
    assert ws.closed_with == 4401
    assert h.store.rows[-1][1] == "assistant"  # nothing was saved for the refused message


async def test_every_message_checks_the_session_with_the_connections_jti(h):
    h.script(["a"])
    h.script(["b"])
    await main._run_chat_loop(FakeWebSocket(["one", "two"]), USER, chat_id="existing-chat", jti="j-9")
    assert h.validity_checks == [("u-1", "j-9"), ("u-1", "j-9")]


async def test_blank_messages_do_not_trigger_a_session_check(h):
    await main._run_chat_loop(FakeWebSocket(["", "   "]), USER, chat_id="existing-chat", jti="j-9")
    assert h.validity_checks == []


async def test_an_ended_session_is_refused_before_the_rate_limit_is_touched(h):
    h.session_valid = False
    ws = FakeWebSocket(["hello"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat", jti="j-9")
    assert ws.closed_with == 4401 and h.contexts == []
    assert await rate_limit.chat_per_minute.blocked(USER.id) is None  # not even counted


# --- failures outside a single turn, and the socket counter ----------------------------------


class DropsMidStream(FakeWebSocket):
    """The browser goes away while the reply is still streaming."""

    async def send_json(self, data):
        if data.get("type") == "text":
            raise WebSocketDisconnect()
        await super().send_json(data)


async def test_a_disconnect_mid_reply_ends_the_loop_quietly(h):
    h.script(["partial reply"])
    ws = DropsMidStream(["hello"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")  # must return normally, not raise
    assert "error" not in ws.types and "done" not in ws.types  # no pointless error frame to a dead socket


async def test_a_failure_outside_a_turn_tells_the_user_and_is_saved(h, monkeypatch):
    async def database_down(user, jti):
        raise RuntimeError("database is down")

    monkeypatch.setattr(main, "session_is_valid", database_down)
    ws = FakeWebSocket(["hello"])
    await main._run_chat_loop(ws, USER, chat_id="existing-chat")  # swallowed and reported, not a crash
    assert ws.sent == [{"type": "error", "text": "Something went wrong on the server."}]
    assert h.store.rows == [("existing-chat", "notice", {"text": "Something went wrong on the server.", "tone": "error"})]


async def test_that_failure_is_still_survivable_when_the_socket_is_already_dead(h, monkeypatch):
    async def database_down(user, jti):
        raise RuntimeError("database is down")

    class Dead(FakeWebSocket):
        async def send_json(self, data):
            raise RuntimeError("socket closed")

    monkeypatch.setattr(main, "session_is_valid", database_down)
    await main._run_chat_loop(Dead(["hello"]), USER, chat_id=None)  # nothing left to tell: must not raise


def test_a_users_socket_count_goes_down_as_each_one_closes(client, monkeypatch):
    async def user(websocket):
        return auth.Session(user=USER, jti=None)

    monkeypatch.setattr(main, "get_user_from_websocket", user)
    monkeypatch.setattr(main, "chat_store", FakeChatStore())
    monkeypatch.setattr(rate_limit, "MAX_SOCKETS_PER_USER", 2)
    with client.websocket_connect("/api/ws/chat?ticket=a"):
        with client.websocket_connect("/api/ws/chat?ticket=b"):
            assert main._open_sockets == {USER.id: 2}
            with pytest.raises(WebSocketDisconnect):  # a third is over the cap
                with client.websocket_connect("/api/ws/chat?ticket=c"):
                    pass
        assert main._open_sockets == {USER.id: 1}  # one closed: counted down, not wiped
    assert main._open_sockets == {}
