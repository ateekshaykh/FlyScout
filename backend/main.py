"""
Flight Booking Assistant - backend

An API-only FastAPI server (auth + WebSocket chat) for the React frontend
in web/. Each WebSocket connection gets its own in-memory SQLiteSession, so
conversation context is kept turn to turn for that browser tab.

Three tools are wired up: lookup_airport_code (name/city/code -> IATA code,
backed by an in-memory index + OpenAI-embeddings semantic search - see
airport_lookup.py), search_flights, and get_booking_link (both via SerpAPI's
Google Flights engine - see flight_search.py). No actual booking/payment
happens here - get_booking_link only resolves to the vendor's own booking
page.
"""

import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from agents import Agent, Runner, SQLiteSession
from openai.types.responses import ResponseTextDeltaEvent

from airport_lookup import airport_lookup, lookup_airport_code
from auth import get_user_from_websocket
from auth_routes import router as auth_router
from flight_search import (
    SessionState,
    build_flight_cards,
    build_outbound_card,
    get_booking_link,
    search_flights,
)
from tracing import flush_tracing, setup_tracing
from users import user_store

load_dotenv()  # reads backend/.env (OPENAI_API_KEY=...) into the environment

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("flight-assistant")

setup_tracing()  # must run before any Agent/Runner is created

MODEL = "gpt-4o-mini"


def _build_instructions() -> str:
    # The model has no clock of its own - without this it guesses "today"
    # from its training data, which is stale by years. Computed fresh per
    # agent build (i.e. per chat connection) rather than once at import
    # time, so a long-lived server doesn't drift onto yesterday's date.
    today = datetime.now().astimezone()
    today_str = today.strftime("%A, %Y-%m-%d")

    return f"""You are a friendly, efficient flight booking assistant.

Today's date is {today_str} (server local time). Resolve any relative date
the user gives ("tomorrow", "next Friday", "in two weeks") against THIS
date, never against your training data - you have no other source of the
current date. Reject/flag any resulting date that would be in the past.

Help the user search for flights, compare options, and understand fares.
Ask clarifying questions when trip details (origin, destination, dates,
number of passengers, cabin class) are missing. Keep answers concise and
well-formatted for a chat window.

You have three tools:
- lookup_airport_code: resolves a city/airport name or code to a real IATA
  code. ALWAYS call this for the origin and destination before searching
  flights - never guess or reuse a code from memory. If it reports several
  candidates, ask the user to pick one before proceeding.
- search_flights: searches real flights via Google Flights. Prices default
  to INR - only pass a different currency if the user explicitly asks for
  one. It requires IATA codes (from lookup_airport_code), not free-text
  place names, plus an outbound date (and a return date for round trips).
  - The app renders results as cards right below your message - the user
    sees full detail there automatically, for BOTH one-way and round-trip
    searches. Do NOT re-list flight numbers, times, prices, or links in
    your reply. Just give a short (1-2 sentence) intro - e.g. how many
    options were found, or a brief recommendation - then stop. A missing
    booking link on one card just means it couldn't be resolved yet (call
    get_booking_link for that option to retry) - don't invent one, and
    don't mention it unless asked.
  - ROUND-TRIP specifically: you don't get to choose the outbound flight -
    the tool auto-picks the top-ranked one, shown as a non-bookable summary
    card, and the numbered options (and get_booking_link's "option N") are
    the RETURN leg, each already priced for the FULL round trip. If the
    user wants a different outbound flight, say plainly that picking a
    specific outbound isn't supported yet - only the top-ranked one is used.
- get_booking_link: retries getting a booking link for one option when
  search_flights's inline attempt didn't produce one, or after the user
  searches again.

Prices are live fares that change constantly, and the booking link sends
the user to the vendor's OWN page, which is authoritative and outside your
or the tool's control - it can show a slightly different price, or even a
different currency, than what was just searched. If the user asks about a
price or currency mismatch after clicking through, that's expected/normal
(not a bug to apologize heavily for) - say so plainly and tell them the
vendor's page is always the final word on price.

You do not process payments or complete bookings yourself - these links
only take the user to the vendor's site to finish there. Never invent a
confirmation, flight numbers, prices, availability, or a booking link that
didn't come from a tool call.

If a tool call fails or returns an error/configuration message, quote the
actual reason it gave, verbatim, so the user knows exactly what happened
and can act on it - e.g. "the flight search tool isn't configured yet -
SERPAPI_API_KEY is missing" or "the search quota for this app has been used
up for now - try again later" (for a 429 / "out of searches" error).
NEVER paper over a failure with something vague like "there was an issue"
or "due to limitations" - that hides the real cause from the user. NEVER
suggest the user go use a different flight-booking website, app, or travel
agency for ANY reason, even a tool failure - that is never an acceptable
answer from a flight booking assistant. If a search genuinely cannot be
completed, say so plainly with the real reason and stop there - do not
follow it with alternative-site advice."""


def build_agent() -> Agent:
    return Agent(
        name="Flight Booking Assistant",
        instructions=_build_instructions(),
        model=MODEL,
        tools=[lookup_airport_code, search_flights, get_booking_link],
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    airport_lookup.load()
    await user_store.connect()
    logger.info("Loaded airport_lookup index; connected to Postgres (user_store)")
    try:
        yield
    finally:
        await user_store.close()
        flush_tracing()


app = FastAPI(title="Flight Booking Assistant", lifespan=lifespan)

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


@app.get("/")
async def health() -> dict:
    return {"status": "ok", "service": "flight-booking-assistant-api", "frontend": "see web/"}


async def _run_chat_loop(websocket: WebSocket) -> None:
    """Runs the chat message loop for one already-accepted WebSocket connection."""
    agent = build_agent()
    # In-memory session (no db_path) - history lives only for this connection.
    session = SQLiteSession(str(uuid.uuid4()))
    # Local (never sent to the LLM) state - lets get_booking_link refer back
    # to search_flights's numbered results within this same connection.
    session_state = SessionState()

    try:
        while True:
            user_text = await websocket.receive_text()
            if not user_text.strip():
                continue

            # search_flights REPLACES this dict (not mutates) each time it
            # runs - an identity change means this turn produced fresh
            # results worth sending as structured cards.
            itineraries_before = session_state.itineraries

            result = Runner.run_streamed(agent, user_text, session=session, context=session_state)

            async for event in result.stream_events():
                if event.type == "raw_response_event" and isinstance(
                    event.data, ResponseTextDeltaEvent
                ):
                    await websocket.send_json({"type": "text", "text": event.data.delta})

            if session_state.itineraries is not itineraries_before and session_state.itineraries:
                await websocket.send_json(
                    {
                        "type": "flights",
                        "outbound": build_outbound_card(session_state),  # None for one-way
                        "flights": build_flight_cards(session_state),
                    }
                )

            await websocket.send_json({"type": "done"})
    except WebSocketDisconnect:
        logger.info("Client disconnected")
    except Exception:
        logger.exception("Error in chat session")
        try:
            await websocket.send_json(
                {"type": "error", "text": "Something went wrong on the server."}
            )
        except Exception:
            pass


@app.websocket("/api/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    """Chat socket for the React dashboard - requires ?token=<JWT>."""
    user = await get_user_from_websocket(websocket)
    if user is None:
        # Per ASGI spec, reject before accept() so the browser sees a clean
        # handshake failure rather than an accepted-then-immediately-closed
        # connection.
        await websocket.close(code=4401)
        return

    await websocket.accept()
    logger.info("Client connected (authenticated, user=%s)", user.email)
    await _run_chat_loop(websocket)
