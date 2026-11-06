"""
FlyScout - backend

An API-only FastAPI server (JWT auth + REST routes for chats and preferences
+ one WebSocket for chat) for the React frontend in web/. Each WebSocket
connection gets its own in-memory SQLiteSession, so conversation context is
kept turn to turn for that browser tab, and its own Agent (see agent.py for
its instructions and its six tools - lookup_airport_code, search_flights,
select_outbound_flight, get_booking_link, get_reseller_options,
save_preference). Transcripts are persisted to Postgres for display only
(chats.py); saved preferences are the one thing read back into the agent's
context (preferences.py). No actual booking/payment happens here - booking
links only resolve to the seller's own booking page.
"""

import logging
import os
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from agents import Runner, SQLiteSession
from openai.types.responses import ResponseTextDeltaEvent

from agent import build_agent
import rate_limit
import shared_state
from airport_lookup import airport_lookup
from auth import get_user_from_websocket, session_is_valid
from auth_routes import router as auth_router
from chats import chat_store, derive_title
from chats_routes import router as chats_router
from flight_search import SessionState, build_flight_cards, build_outbound_card, build_outbound_option_cards
from preferences import preference_store
from preferences_routes import router as preferences_router
from tracing import flush_tracing, setup_tracing
from users import User, user_store

load_dotenv()  # reads backend/.env (OPENAI_API_KEY=...) into the environment

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("flyscout")

setup_tracing()  # must run before any Agent/Runner is created (agent.build_agent())


@asynccontextmanager
async def lifespan(app: FastAPI):
    airport_lookup.load()
    await user_store.connect()
    await chat_store.connect()
    await preference_store.connect()
    backend = await shared_state.configure(os.environ.get("REDIS_URL"))
    logger.info("Loaded airport_lookup index; connected to Postgres (user_store, chat_store, preference_store); rate limits and tickets in %s", backend)
    try:
        yield
    finally:
        await user_store.close()
        await chat_store.close()
        await preference_store.close()
        await shared_state.close()
        flush_tracing()


app = FastAPI(title="FlyScout", lifespan=lifespan)

# CORS: the React app (web/) runs on its own dev-server port, separate from
# this API - browsers block cross-origin fetch/WebSocket without this.
# Comma-separated so you can add a deployed origin later without a code
# change.
_default_origins = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
_allowed_origins = [o.strip() for o in os.environ.get("FRONTEND_ORIGIN", _default_origins).split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(chats_router)
app.include_router(preferences_router)


@app.get("/")
async def health() -> dict:
    return {"status": "ok", "service": "flyscout-api", "frontend": "see web/"}


async def _safe_append_message(chat_id: str, kind: str, **kwargs) -> None:
    """append_message, but a Postgres hiccup logs and moves on rather than
    breaking the live chat loop - persistence is a nice-to-have for later
    display, never a reason to fail the turn the user is actually waiting on."""
    try:
        await chat_store.append_message(chat_id, kind, **kwargs)
    except Exception:
        logger.exception("Failed to persist chat_messages row (chat_id=%s, kind=%s)", chat_id, kind)


UNVERIFIED_NOTICE = (
    "Please confirm your email address before chatting - check your inbox for the link, "
    'or use "Resend email" at the top of the page.'
)


async def _blocked_by_unverified_email(user: User) -> bool:
    """With REQUIRE_VERIFIED_EMAIL=1, an account must have confirmed its email
    before it can spend OpenAI/SerpAPI quota. Off by default, so turning it on
    is a deliberate choice (it blocks every existing unverified account).
    Reads the CURRENT row, so verifying in another tab unblocks the open chat.
    Costs a query per message only while the switch is on."""
    if os.environ.get("REQUIRE_VERIFIED_EMAIL") != "1":
        return False
    fresh = await user_store.get_by_id(user.id)
    return fresh is not None and not fresh.email_verified


async def _run_chat_loop(websocket: WebSocket, user: User, chat_id: str | None, jti: str | None = None) -> None:
    """Runs the chat message loop for one already-accepted WebSocket connection.

    `chat_id` is the resumed chat to append to, or None for a brand-new one
    (created lazily, on the first message - see below). Either way, agent
    memory below is ALWAYS fresh per connection - see chats.py's module
    docstring for why persisted history is never fed back into it.
    """
    # Unlike everything else built fresh below, preferences ARE meant to
    # carry over between connections - see preferences.py's module
    # docstring for why that's safe here specifically.
    preferences = await preference_store.get(user.id)
    agent = build_agent(preferences)
    # In-memory session (no db_path) - history lives only for this connection.
    session = SQLiteSession(str(uuid.uuid4()))
    # Local (never sent to the LLM) state - lets get_booking_link refer back
    # to search_flights's numbered results within this same connection.
    session_state = SessionState(user_id=user.id, preferences=preferences)

    try:
        while True:
            user_text = await websocket.receive_text()
            if not user_text.strip():
                continue

            # The socket outlives the HTTP request that vouched for it, so
            # re-check the sign-in before spending anything: a sign-out, a
            # revoke-everywhere or a deleted account ends the chat at the next
            # message. (A turn already running when it happens finishes.)
            if not await session_is_valid(user, jti):
                logger.info("Chat session no longer valid (user=%s) - closing", user.email)
                await websocket.send_json({"type": "error", "text": "Your session has ended - please sign in again."})
                await websocket.close(code=4401)
                return

            if await _blocked_by_unverified_email(user):
                await websocket.send_json({"type": "error", "text": UNVERIFIED_NOTICE})
                continue

            # Before anything that costs money (agent run, chat row, SerpAPI):
            # refuse oversized or too-frequent messages with a notice, and keep
            # the connection open so the user can simply try again later.
            if len(user_text) > rate_limit.MAX_MESSAGE_CHARS:
                await websocket.send_json(
                    {
                        "type": "error",
                        "text": f"That message is too long - please keep it under {rate_limit.MAX_MESSAGE_CHARS:,} characters.",
                    }
                )
                continue
            minute_wait = await rate_limit.chat_per_minute.blocked(user.id)
            day_wait = await rate_limit.chat_per_day.blocked(user.id)
            if minute_wait is not None or day_wait is not None:
                if day_wait is not None:
                    text = f"You've reached today's message limit - you can send more in {rate_limit.human_wait(day_wait)}."
                else:
                    text = f"You're sending messages too quickly - please wait {rate_limit.human_wait(minute_wait)}."
                logger.info("Chat rate limit hit (user=%s)", user.email)
                await websocket.send_json({"type": "error", "text": text})
                continue
            await rate_limit.chat_per_minute.record(user.id)
            await rate_limit.chat_per_day.record(user.id)

            try:
                # First message of a brand-new chat - create its row now (not
                # upfront on connect) so an opened-then-abandoned tab never
                # leaves an empty chat behind. Tell the frontend the new id/
                # title right away so it can update the URL/sidebar without a
                # refetch.
                if chat_id is None:
                    chat = await chat_store.create_chat(user.id, derive_title(user_text))
                    chat_id = chat.id
                    await websocket.send_json({"type": "chat_meta", "chat_id": chat.id, "title": chat.title})

                await _safe_append_message(chat_id, "user", text=user_text)

                # search_flights/select_outbound_flight/get_reseller_options
                # REPLACE these dicts (not mutate) each time they run - an
                # identity change means this turn produced fresh results worth
                # sending as structured cards.
                itineraries_before = session_state.itineraries
                outbound_options_before = session_state.outbound_options
                reseller_options_before = session_state.reseller_options

                result = Runner.run_streamed(agent, user_text, session=session, context=session_state)

                assistant_text_parts: list[str] = []
                async for event in result.stream_events():
                    if event.type == "raw_response_event" and isinstance(
                        event.data, ResponseTextDeltaEvent
                    ):
                        assistant_text_parts.append(event.data.delta)
                        await websocket.send_json({"type": "text", "text": event.data.delta})

                assistant_text = "".join(assistant_text_parts)
                if assistant_text:
                    await _safe_append_message(chat_id, "assistant", text=assistant_text)

                if session_state.outbound_options is not outbound_options_before and session_state.outbound_options:
                    options_payload = {"options": build_outbound_option_cards(session_state)}
                    await websocket.send_json({"type": "outbound_options", **options_payload})
                    await _safe_append_message(chat_id, "outbound_options", payload=options_payload)

                if session_state.itineraries is not itineraries_before and session_state.itineraries:
                    flight_cards = build_flight_cards(session_state)
                    flights_payload = {
                        # None for one-way; for a round trip, priced from flight_cards
                        # (the cheapest return option) - see build_outbound_card.
                        "outbound": build_outbound_card(session_state, flight_cards),
                        "flights": flight_cards,
                    }
                    await websocket.send_json({"type": "flights", **flights_payload})
                    await _safe_append_message(chat_id, "flights", payload=flights_payload)

                if session_state.reseller_options is not reseller_options_before and session_state.reseller_options:
                    # Always exactly one entry - see SessionState.reseller_options'
                    # docstring (get_reseller_options assigns a fresh single-entry
                    # dict, never merges).
                    (index, sellers), = session_state.reseller_options.items()
                    currency = (session_state.search_params or session_state.outbound_search_params or {}).get(
                        "currency", "INR"
                    )
                    reseller_payload = {"index": index, "currency": currency, "sellers": sellers}
                    await websocket.send_json({"type": "reseller_options", **reseller_payload})
                    await _safe_append_message(chat_id, "reseller_options", payload=reseller_payload)

                await websocket.send_json({"type": "done"})
            except WebSocketDisconnect:
                raise
            except Exception:
                # One bad turn (OpenAI/SerpAPI/Postgres error, ...) must not end
                # the whole connection: tell the user, unblock the UI, and keep
                # serving the next message on the same socket.
                logger.exception("Error handling chat turn (chat_id=%s)", chat_id)
                error_text = "Something went wrong on the server. Please try again."
                await websocket.send_json({"type": "error", "text": error_text})
                if chat_id is not None:
                    await _safe_append_message(chat_id, "notice", text=error_text, tone="error")
    except WebSocketDisconnect:
        logger.info("Client disconnected")
    except Exception:
        logger.exception("Error in chat session")
        try:
            error_text = "Something went wrong on the server."
            await websocket.send_json({"type": "error", "text": error_text})
            if chat_id is not None:
                await _safe_append_message(chat_id, "notice", text=error_text, tone="error")
        except Exception:
            pass


# user id -> currently open chat sockets (this process only, like the limiters).
_open_sockets: dict[str, int] = {}


@app.websocket("/api/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    """Chat socket for the React dashboard - requires ?ticket=<single-use ticket from
    POST /api/auth/ws-ticket>, and accepts an optional ?chat_id=<uuid> to
    resume/append to an existing chat (must belong to this user) instead of
    starting a new one."""
    session = await get_user_from_websocket(websocket)
    if session is None:
        # Per ASGI spec, reject before accept() so the browser sees a clean
        # handshake failure rather than an accepted-then-immediately-closed
        # connection.
        await websocket.close(code=4401)
        return
    user = session.user

    if _open_sockets.get(user.id, 0) >= rate_limit.MAX_SOCKETS_PER_USER:
        # Each socket holds its own agent + session in memory; cap what one
        # account can pile up (4429 ~ HTTP 429, mirroring 4401/4404 above).
        await websocket.close(code=4429)
        return

    chat_id = websocket.query_params.get("chat_id") or None
    if chat_id is not None and await chat_store.get_chat(chat_id, user.id) is None:
        # Doesn't exist, or belongs to someone else - same non-distinguishing
        # treatment as chat_store.get_chat itself.
        await websocket.close(code=4404)
        return

    await websocket.accept()
    logger.info("Client connected (authenticated, user=%s, chat_id=%s)", user.email, chat_id)
    _open_sockets[user.id] = _open_sockets.get(user.id, 0) + 1
    try:
        await _run_chat_loop(websocket, user, chat_id, jti=session.jti)
    finally:
        remaining = _open_sockets.get(user.id, 1) - 1
        if remaining > 0:
            _open_sockets[user.id] = remaining
        else:
            _open_sockets.pop(user.id, None)
