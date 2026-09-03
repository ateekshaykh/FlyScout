"""
Flight Booking Assistant - backend

A minimal FastAPI server that bridges a browser chat UI to an OpenAI Agent
via the OpenAI Agents SDK. Each WebSocket connection gets its own in-memory
SQLiteSession, so conversation context is kept turn to turn for that tab.

One tool is wired up so far: lookup_airport_code (name/city/code -> IATA
code, backed by Postgres - see airport_lookup.py). Flight search / booking
will be added next as further custom tools.
"""

import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agents import Agent, Runner, SQLiteSession
from openai.types.responses import ResponseTextDeltaEvent

from airport_lookup import airport_lookup, lookup_airport_code
from flight_search import search_flights
from tracing import flush_tracing, setup_tracing

load_dotenv()  # reads backend/.env (OPENAI_API_KEY=...) into the environment

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("flight-assistant")

setup_tracing()  # must run before any Agent/Runner is created

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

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

You have two tools:
- lookup_airport_code: resolves a city/airport name or code to a real IATA
  code. ALWAYS call this for the origin and destination before searching
  flights - never guess or reuse a code from memory. If it reports several
  candidates, ask the user to pick one before proceeding.
- search_flights: searches real flights via Google Flights. It requires
  IATA codes (from lookup_airport_code), not free-text place names, plus an
  outbound date (and a return date for round trips).

You do NOT yet have a booking tool connected. If asked to actually book
something, say plainly that this capability isn't wired up yet - never
invent a confirmation, flight numbers, prices, or availability that didn't
come from a tool call.

If a tool call fails or returns an error/configuration message, tell the
user the actual reason it gave (e.g. "the flight search tool isn't
configured yet - SERPAPI_API_KEY is missing"), so they can act on it.
Never paper over a failure with a vague "I can't do that right now", and
never suggest the user go use a different flight-booking website or app -
that's not helpful coming from a flight booking assistant."""


def build_agent() -> Agent:
    return Agent(
        name="Flight Booking Assistant",
        instructions=_build_instructions(),
        model=MODEL,
        tools=[lookup_airport_code, search_flights],
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    await airport_lookup.connect()
    logger.info("Connected to Postgres (airport_lookup)")
    try:
        yield
    finally:
        await airport_lookup.close()
        flush_tracing()


app = FastAPI(title="Flight Booking Assistant", lifespan=lifespan)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    logger.info("Client connected")

    agent = build_agent()
    # In-memory session (no db_path) - history lives only for this connection.
    session = SQLiteSession(str(uuid.uuid4()))

    try:
        while True:
            user_text = await websocket.receive_text()
            if not user_text.strip():
                continue

            result = Runner.run_streamed(agent, user_text, session=session)

            async for event in result.stream_events():
                if event.type == "raw_response_event" and isinstance(
                    event.data, ResponseTextDeltaEvent
                ):
                    await websocket.send_json({"type": "text", "text": event.data.delta})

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
