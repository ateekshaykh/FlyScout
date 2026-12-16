"""Runs the real agent (real model, real instructions, real tool schemas) with
everything that costs SerpAPI quota or needs Postgres replaced underneath it.

The stubs sit BELOW the tools (SerpAPI calls, the booking redirect, the
preference write), so the model sees exactly the tools it sees in production.
airport_lookup stays real: resolving "tokio" is part of what is being tested.
"""

from __future__ import annotations

import json
import uuid
from contextvars import ContextVar
from datetime import datetime

import serpapi
from agents import Runner, SQLiteSession

import agent as agent_module
import flight_search
from airport_lookup import airport_lookup
from preferences import Preferences, preference_store

# "Today" for every run, so relative dates have one right answer. A Wednesday.
TODAY = datetime(2027, 3, 10, 12, 0)

_saved: dict[str, Preferences] = {}
# How SerpAPI misbehaves for the case being run (cases run concurrently).
_fault: ContextVar[str | None] = ContextVar("fault", default=None)


class _FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return TODAY if tz is None else TODAY.astimezone(tz)


def _fake_itinerary(n: int, params: dict) -> dict:
    airline, code = [("IndiGo", "6E"), ("Air India", "AI"), ("Vistara", "UK")][n - 1]
    return {
        "price": 4000 + 750 * n,
        "total_duration": 120 + 10 * n,
        "booking_token": f"book-{n}",
        "departure_token": f"dep-{n}",
        "flights": [
            {
                "airline": airline,
                "flight_number": f"{code} {100 + n}",
                "departure_airport": {"id": params["departure_id"], "time": f"{params['outbound_date']} 0{5 + n}:15"},
                "arrival_airport": {"id": params["arrival_id"], "time": f"{params['outbound_date']} 1{n}:25"},
            }
        ],
    }


async def _fake_search(params: dict) -> dict:
    fault = _fault.get()
    if fault == "search_error":
        raise serpapi.SerpApiError("Your account has run out of searches.")
    if fault == "no_results":
        return {}
    if "booking_token" in params and fault == "no_booking_link":
        return {"booking_options": []}
    if "booking_token" in params:
        return {
            "booking_options": [
                {"together": {"book_with": seller, "price": price, "booking_request": {"url": "u", "post_data": "p"}}}
                for seller, price in (("IndiGo", 4800), ("Cleartrip", 4700))
            ]
        }
    return {"best_flights": [_fake_itinerary(n, params) for n in (1, 2, 3)]}


async def _fake_redirect(booking_request: dict) -> str:
    return "https://example.com/book"


async def _fake_merge(user_id: str, **changes) -> Preferences:
    current = _saved.get(user_id, Preferences())
    merged = {**current.__dict__, **{k: v for k, v in changes.items() if v is not None}}
    _saved[user_id] = Preferences(**merged)
    return _saved[user_id]


def install_stubs() -> None:
    """Call once, in the eval process only - it patches module globals."""
    agent_module.datetime = _FrozenClock
    flight_search._today = TODAY.date
    flight_search._run_search = _fake_search
    flight_search._resolve_redirect = _fake_redirect
    preference_store.merge = _fake_merge
    airport_lookup.load()


def _tool_calls(items) -> list[dict]:
    calls, by_id = [], {}
    for item in items:
        if item.type == "tool_call_item":
            call = {"name": item.raw_item.name, "args": json.loads(item.raw_item.arguments or "{}"), "output": None}
            by_id[item.raw_item.call_id] = call
            calls.append(call)
        elif item.type == "tool_call_output_item":
            call = by_id.get(item.raw_item["call_id"])
            if call is not None:
                call["output"] = str(item.output)
    return calls


async def run_case(case_input: dict) -> dict:
    """Plays the user's turns through one fresh agent and session, as one
    WebSocket connection would. Returns what happened, turn by turn."""
    _fault.set(case_input.get("fault"))
    preferences = Preferences(**case_input.get("preferences", {}))
    user_id = f"eval-{uuid.uuid4()}"
    _saved[user_id] = preferences

    agent = agent_module.build_agent(preferences)
    session = SQLiteSession(str(uuid.uuid4()))
    state = flight_search.SessionState(user_id=user_id, preferences=preferences)

    turns = []
    for text in case_input["turns"]:
        result = await Runner.run(agent, text, session=session, context=state)
        turns.append({"user": text, "reply": str(result.final_output), "calls": _tool_calls(result.new_items)})
    return {"turns": turns}
