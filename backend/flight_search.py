"""
Flight search via SerpAPI's Google Flights engine.

search_flights() is registered on the Agent as a tool. It expects IATA
codes, not free-text place names - the agent is instructed (see main.py) to
resolve those first with lookup_airport_code.

Round trips are a two-step search on Google Flights (and therefore SerpAPI):
the first call returns OUTBOUND itineraries, each carrying a
departure_token; a second call with that token returns RETURN itineraries
priced as the full round trip. This module does both calls automatically
for a round-trip request and shows both legs.

This tool only searches - it never books anything.
"""

import asyncio
import logging
import os

import serpapi
from agents import function_tool

logger = logging.getLogger("flight-assistant")

_TRAVEL_CLASS = {
    "economy": 1,
    "premium_economy": 2,
    "business": 3,
    "first": 4,
}

_client: serpapi.Client | None = None


def _get_client() -> serpapi.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("SERPAPI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "SERPAPI_API_KEY is not set - add it to backend/.env to enable flight search."
            )
        _client = serpapi.Client(api_key=api_key)
    return _client


async def _run_search(params: dict) -> dict:
    client = _get_client()
    # serpapi.Client.search() is a blocking HTTP call - run off the event loop.
    return await asyncio.to_thread(client.search, params)


def _format_duration(minutes: int | None) -> str:
    if not minutes:
        return "unknown duration"
    hours, mins = divmod(int(minutes), 60)
    return f"{hours}h{mins:02d}m" if hours else f"{mins}m"


def _format_itinerary(item: dict, index: int) -> str:
    legs = item.get("flights") or []
    stops = max(len(legs) - 1, 0)
    stop_str = "nonstop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
    price = item.get("price")
    price_str = f"${price}" if price is not None else "price unavailable"

    lines = [f"{index}. {price_str} - {_format_duration(item.get('total_duration'))}, {stop_str}"]
    for leg in legs:
        dep = leg.get("departure_airport") or {}
        arr = leg.get("arrival_airport") or {}
        airline = leg.get("airline", "")
        flight_no = leg.get("flight_number", "")
        lines.append(
            f"     {airline} {flight_no}: {dep.get('id')} {dep.get('time')} -> "
            f"{arr.get('id')} {arr.get('time')}"
        )
    return "\n".join(lines)


def _format_itineraries(items: list[dict], limit: int = 5) -> str:
    return "\n".join(_format_itinerary(item, i + 1) for i, item in enumerate(items[:limit]))


@function_tool
async def search_flights(
    origin_iata: str,
    destination_iata: str,
    outbound_date: str,
    return_date: str | None = None,
    adults: int = 1,
    travel_class: str = "economy",
) -> str:
    """Search real flights on Google Flights (via SerpAPI).

    Always resolve place names to IATA codes with lookup_airport_code first
    - this tool needs real 3-letter codes, not free-text city/airport names.

    Args:
        origin_iata: 3-letter IATA departure airport or city code (e.g. "SFO", "NYC").
        destination_iata: 3-letter IATA arrival airport or city code.
        outbound_date: Departure date as YYYY-MM-DD. Must be today or later.
        return_date: Return date as YYYY-MM-DD for a round trip. Omit entirely for one-way.
        adults: Number of adult passengers (default 1).
        travel_class: One of "economy", "premium_economy", "business", "first".

    Returns:
        A numbered list of flight options (price, duration, stops, and
        per-leg airline/flight number/times) for the outbound leg, and for
        the return leg too if return_date was given. Or a plain message if
        the search failed or found nothing.
    """
    travel_class_code = _TRAVEL_CLASS.get(travel_class.lower().replace(" ", "_"), 1)
    is_round_trip = bool(return_date)
    origin = origin_iata.upper()
    destination = destination_iata.upper()

    params = {
        "engine": "google_flights",
        "departure_id": origin,
        "arrival_id": destination,
        "outbound_date": outbound_date,
        "adults": adults,
        "travel_class": travel_class_code,
        "type": 1 if is_round_trip else 2,
        "currency": "USD",
        "hl": "en",
    }
    if is_round_trip:
        params["return_date"] = return_date

    try:
        outbound = await _run_search(params)
    except serpapi.HTTPError as e:
        logger.warning("SerpAPI HTTP error: %s", e)
        return f"Flight search failed: {getattr(e, 'error', str(e))}"
    except serpapi.TimeoutError:
        return "Flight search timed out - try again."
    except serpapi.SerpApiError as e:
        logger.warning("SerpAPI error: %s", e)
        return f"Flight search failed: {e}"
    except RuntimeError as e:
        return str(e)

    outbound_flights = (outbound.get("best_flights") or []) + (outbound.get("other_flights") or [])
    if not outbound_flights:
        return (
            f"No flights found from {origin} to {destination} on {outbound_date}. "
            "Try different dates or airports."
        )

    if not is_round_trip:
        return (
            f"One-way flights {origin} -> {destination} on {outbound_date}:\n"
            + _format_itineraries(outbound_flights)
        )

    header = (
        f"Outbound flights {origin} -> {destination} on {outbound_date}:\n"
        + _format_itineraries(outbound_flights)
    )

    token = outbound_flights[0].get("departure_token")
    if not token:
        return header + "\n\n(Return-leg pricing unavailable - showing outbound only.)"

    try:
        returning = await _run_search({**params, "departure_token": token})
    except (serpapi.SerpApiError, RuntimeError):
        return header + "\n\n(Return-leg pricing unavailable - showing outbound only.)"

    return_flights = (returning.get("best_flights") or []) + (returning.get("other_flights") or [])
    if not return_flights:
        return header + "\n\n(No return flights found for the selected outbound option.)"

    footer = (
        f"Return flights {destination} -> {origin} on {return_date} "
        "(price shown is for the FULL round trip, based on the first outbound option above):\n"
        + _format_itineraries(return_flights)
    )
    return header + "\n\n" + footer
