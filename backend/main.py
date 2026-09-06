"""
Flight Booking Assistant - backend

An API-only FastAPI server (auth + WebSocket chat) for the React frontend
in web/. Each WebSocket connection gets its own in-memory SQLiteSession, so
conversation context is kept turn to turn for that browser tab, and its own
Agent (see agent.py for its instructions and tools - lookup_airport_code,
search_flights, get_booking_link). No actual booking/payment happens here -
get_booking_link only resolves to the vendor's own booking page.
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
from airport_lookup import airport_lookup
from auth import get_user_from_websocket
from auth_routes import router as auth_router
from flight_search import SessionState, build_flight_cards, build_outbound_card
from tracing import flush_tracing, setup_tracing
from users import user_store

load_dotenv()  # reads backend/.env (OPENAI_API_KEY=...) into the environment

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("flight-assistant")

setup_tracing()  # must run before any Agent/Runner is created (agent.build_agent())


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
