"""
Flight search (and booking hand-off) via SerpAPI's Google Flights engine.

search_flights() and get_booking_link() are registered on the Agent as
tools. search_flights expects IATA codes, not free-text place names - the
agent is instructed (see main.py) to resolve those first with
lookup_airport_code.

Round trips are a two-step search on Google Flights (and therefore SerpAPI):
the first call returns OUTBOUND itineraries, each carrying a
departure_token; a second call with that token returns RETURN itineraries,
each already priced as the full round trip and carrying its OWN
booking_token (verified live - see SessionState). search_flights auto-picks
the top-ranked outbound leg and shows it for context; the RETURN options are
what's actually bookable, exactly like one-way results are.

Booking hand-off is a further two-step flow, the same for one-way results
and round-trip return options: an itinerary's booking_token fetches
booking_options, which carries a {url, post_data} pair for Google's own
click-redirector (google.com/travel/clk/f). POSTing that server-side
returns an HTML page with a meta-refresh to the REAL airline/OTA booking
page (verified live - e.g. a goindigo.in URL) - we resolve that and hand
the clean final URL to the user. Neither tool ever completes a purchase;
they only get the user to the vendor's own page to do that themselves.

Nothing in this module returns a human-readable flight listing to the
model - search_flights returns a short summary only. All the detail (times,
prices, booking links) goes out over the WebSocket as structured card data
(see build_flight_cards / build_outbound_card in main.py's chat loop),
never through the model's own text response.
"""

import asyncio
import html
import logging
import os
import re
from dataclasses import dataclass, field

import httpx
import serpapi
from agents import RunContextWrapper, function_tool

logger = logging.getLogger("flight-assistant")

_TRAVEL_CLASS = {
    "economy": 1,
    "premium_economy": 2,
    "business": 3,
    "first": 4,
}

_CURRENCY_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}

# Google "country" context (gl) paired with each currency - passed on every
# request (search AND the booking_options call that resolves the link) so
# the vendor's own landing page has the best chance of picking up the right
# region/currency. Not a guarantee: the final page is the vendor's own site
# and can still default however it likes once the user actually lands there.
_CURRENCY_TO_GL = {"INR": "in", "USD": "us", "EUR": "de", "GBP": "gb", "JPY": "jp"}

# Max itineraries shown as cards (and eagerly booking-link-resolved) per
# search - one-way outbound options, or round-trip return options.
_DISPLAY_LIMIT = 5


def _currency_symbol(currency: str) -> str:
    return _CURRENCY_SYMBOLS.get(currency.upper(), currency.upper() + " ")

_client: serpapi.Client | None = None


@dataclass
class SessionState:
    """Per-WebSocket-connection state, passed as Runner's `context=`.

    Lets get_booking_link refer back to "option 3" from the last
    search_flights call without the model having to pass around an opaque
    booking_token itself.

    `itineraries` holds whichever list is actually BOOKABLE - for a one-way
    search that's the outbound options themselves; for a round trip it's
    the RETURN options (each already priced as the full round trip - see
    the module docstring). Either way, get_booking_link and the frontend's
    flight cards work the same regardless of which kind is currently
    stashed here.
    """

    itineraries: dict[int, dict] = field(default_factory=dict)
    search_params: dict | None = None
    # Booking links resolved inline during the last search_flights call,
    # keyed the same as itineraries - lets the websocket layer build
    # structured flight-card data without a second SerpAPI round trip.
    bookings: dict[int, dict | None] = field(default_factory=dict)
    # Round-trip only: the single auto-selected OUTBOUND leg, shown as an
    # informational (non-bookable) card above the return options. None for
    # one-way searches.
    outbound_itinerary: dict | None = None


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


@function_tool
async def search_flights(
    ctx: RunContextWrapper[SessionState],
    origin_iata: str,
    destination_iata: str,
    outbound_date: str,
    return_date: str | None = None,
    adults: int = 1,
    travel_class: str = "economy",
    currency: str = "INR",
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
        currency: 3-letter ISO currency code for prices (default "INR"). Only
            override this if the user explicitly asks for a different currency.

    Returns:
        A short plain-text summary for you to relay in one or two sentences
        - NOT a listing to reproduce. The actual results (times, prices,
        booking links) are sent to the user directly as flight cards, for
        both one-way and round-trip searches. For round trip, the numbered
        options are the RETURN leg (each already priced for the full round
        trip); the outbound leg shown alongside them is auto-picked (the
        top-ranked option) and shown for context only. Or a plain message
        if the search failed or found nothing.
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
        "currency": currency.upper(),
        "hl": "en",
        "gl": _CURRENCY_TO_GL.get(currency.upper(), "us"),
    }
    if is_round_trip:
        params["return_date"] = return_date

    try:
        outbound = await _run_search(params)
    except serpapi.HTTPError as e:
        # e.error can genuinely be None (e.g. a non-JSON error body) - a
        # plain getattr(e, "error", str(e)) never falls back in that case
        # since the attribute DOES exist, it's just None, so it printed the
        # literal string "None" instead of anything useful.
        reason = e.error or f"HTTP {e.status_code}"
        logger.warning("SerpAPI HTTP error: %s (status=%s)", e.error, e.status_code)
        return f"Flight search failed ({reason}) - please try again."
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
        shown = outbound_flights[:_DISPLAY_LIMIT]
        ctx.context.itineraries = dict(enumerate(shown, start=1))
        ctx.context.search_params = dict(params)
        ctx.context.outbound_itinerary = None

        # Resolve a booking link for every displayed option up front, in
        # parallel, so they show up right next to each flight instead of
        # requiring a separate get_booking_link call per option. This costs
        # one extra SerpAPI call per shown option (up to 5) on every search.
        bookings = await asyncio.gather(*(_resolve_booking_link(item, params) for item in shown))
        ctx.context.bookings = dict(enumerate(bookings, start=1))

        # Deliberately NOT returning the per-flight listing here - the
        # frontend renders these as cards from ctx.context independently of
        # this return value, and if the model can SEE a rich formatted list
        # it tends to repeat it back verbatim regardless of prompt
        # instructions. Give it just enough to write one short sentence,
        # nothing to paraphrase into a duplicate.
        prices = [item.get("price") for item in shown if item.get("price") is not None]
        price_range = (
            f"{_currency_symbol(currency)}{min(prices)}-{_currency_symbol(currency)}{max(prices)}"
            if prices
            else "price unavailable"
        )
        return (
            f"Found {len(shown)} one-way option(s) from {origin} to {destination} on {outbound_date} "
            f"({price_range}). These are already displayed to the user as flight cards with booking "
            f"links - do not list flight numbers, times, or prices in your reply."
        )

    # Round trip: Google Flights (and SerpAPI) commits to ONE outbound leg
    # first - we auto-pick the top-ranked one - then searches again with its
    # departure_token to get RETURN options, each already priced as the full
    # round trip and carrying its OWN booking_token (verified live). So the
    # "bookable" set here is the return options; the outbound leg is shown
    # for context only, via ctx.context.outbound_itinerary.
    top_outbound = outbound_flights[0]
    token = top_outbound.get("departure_token")
    if not token:
        ctx.context.itineraries = {}
        ctx.context.search_params = None
        ctx.context.bookings = {}
        ctx.context.outbound_itinerary = None
        return f"Found outbound flights {origin} -> {destination} on {outbound_date}, but return-leg pricing wasn't available for any of them - try different dates."

    try:
        returning = await _run_search({**params, "departure_token": token})
    except (serpapi.SerpApiError, RuntimeError) as e:
        logger.warning("SerpAPI return-leg search error: %s", e)
        ctx.context.itineraries = {}
        ctx.context.search_params = None
        ctx.context.bookings = {}
        ctx.context.outbound_itinerary = None
        return "Found outbound flights, but the return-leg search failed - please try again."

    return_flights = (returning.get("best_flights") or []) + (returning.get("other_flights") or [])
    if not return_flights:
        ctx.context.itineraries = {}
        ctx.context.search_params = None
        ctx.context.bookings = {}
        ctx.context.outbound_itinerary = None
        return f"Found outbound flights, but no return flights on {return_date} for the selected outbound option - try a different return date."

    shown = return_flights[:_DISPLAY_LIMIT]
    ctx.context.itineraries = dict(enumerate(shown, start=1))
    ctx.context.search_params = dict(params)
    ctx.context.outbound_itinerary = top_outbound

    bookings = await asyncio.gather(*(_resolve_booking_link(item, params) for item in shown))
    ctx.context.bookings = dict(enumerate(bookings, start=1))

    prices = [item.get("price") for item in shown if item.get("price") is not None]
    price_range = (
        f"{_currency_symbol(currency)}{min(prices)}-{_currency_symbol(currency)}{max(prices)}"
        if prices
        else "price unavailable"
    )
    outbound_airline = (top_outbound.get("flights") or [{}])[0].get("airline", "the top-ranked airline")
    return (
        f"Found {len(shown)} round-trip option(s) from {origin} to {destination}, departing "
        f"{outbound_date} and returning {return_date}, paired with the best outbound flight "
        f"({outbound_airline}) ({price_range} total). These are already displayed to the user as "
        f"cards - the outbound flight plus selectable return options, each priced for the full "
        f"round trip. Do not list flight numbers, times, or prices in your reply."
    )


# ---------------------------------------------------------------------- #
# Booking hand-off - resolves a searched itinerary to a real vendor URL.
# ---------------------------------------------------------------------- #

# Google's click-redirector (google.com/travel/clk/f) responds with an HTML
# page containing a meta-refresh to the real airline/OTA URL, e.g.:
#   <meta content="0;url='https://www.goindigo.in/...'" http-equiv="refresh">
# (verified against a live response - not documented by SerpAPI itself).
# Attribute order isn't guaranteed (content has come before http-equiv in
# every live response seen so far) - match the tag first, then pull the
# url= out of its content="..." attribute, independent of ordering.
_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
# content="...'...'..." - the attribute's own quotes (double) wrap a value
# that itself contains single-quoted url='...'. A char class excluding BOTH
# quote characters truncates at that inner quote, so match the *same*
# quote character back via a backreference instead.
_CONTENT_ATTR_RE = re.compile(r"""content=(["'])(.*?)\1""", re.IGNORECASE)
_URL_IN_CONTENT_RE = re.compile(r"""url=['"]?([^'"]+)""", re.IGNORECASE)


def _extract_redirect_url(response: httpx.Response) -> str | None:
    if response.status_code in (301, 302, 303, 307, 308):
        return response.headers.get("location")

    for tag in _META_TAG_RE.findall(response.text):
        if "refresh" not in tag.lower():
            continue
        content_match = _CONTENT_ATTR_RE.search(tag)
        if not content_match:
            continue
        url_match = _URL_IN_CONTENT_RE.search(content_match.group(2))
        if url_match:
            return html.unescape(url_match.group(1))
    return None


async def _resolve_booking_link(itinerary: dict, search_params: dict) -> dict | None:
    """Resolve one itinerary's booking_token to a real vendor URL.

    Returns {"url", "book_with", "price"}, or None on ANY failure (missing
    token, SerpAPI error, no offer, no redirect found) - every failure path
    is swallowed here. Used both to build links inline during search_flights
    (where a hole just means that one option has no link) and by
    get_booking_link (which turns a None into a user-facing explanation).
    """
    token = itinerary.get("booking_token")
    if not token:
        return None

    try:
        booking_result = await _run_search({**search_params, "booking_token": token})
    except (serpapi.SerpApiError, RuntimeError) as e:
        logger.warning("SerpAPI booking_options error: %s", e)
        return None

    options = booking_result.get("booking_options") or []
    if not options:
        return None

    # "together" = single vendor sells both directions as one ticket (the
    # normal one-way case here). Fall back to "departing" defensively in
    # case SerpAPI ever splits a one-way result into separate legs.
    offer = options[0].get("together") or options[0].get("departing")
    if not offer or not offer.get("booking_request"):
        return None

    booking_request = offer["booking_request"]
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=15) as http_client:
            response = await http_client.post(
                booking_request["url"],
                content=booking_request["post_data"],
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError as e:
        logger.warning("Booking redirect POST failed: %s", e)
        return None

    final_url = _extract_redirect_url(response)
    if not final_url:
        return None

    return {"url": final_url, "book_with": offer.get("book_with", "the airline"), "price": offer.get("price")}


@function_tool
async def get_booking_link(ctx: RunContextWrapper[SessionState], itinerary_number: int) -> str:
    """Get a real, clickable link to book a specific flight found by search_flights.

    search_flights already includes a booking link inline for each option
    when it can - only call this if that link is missing for the option the
    user wants, or to retry after a transient failure. For a round trip,
    "option N" means the Nth RETURN option (already priced for the full
    round trip) - this is the same numbering the flight cards use. Only
    works for the itineraries from the MOST RECENT search_flights call; if
    the user searched again since, the numbering has changed and this needs
    a fresh search.

    Args:
        itinerary_number: The number (1, 2, 3, ...) of the option from the
            search_flights results the user wants to book.

    Returns:
        A message containing the real booking URL (on the airline's or an
        OTA's own site) for that itinerary, or a plain explanation if it
        couldn't be resolved. This never books anything itself - it only
        produces a link for the user to complete the purchase on the
        vendor's own page.
    """
    itinerary = ctx.context.itineraries.get(itinerary_number)
    if itinerary is None or not ctx.context.search_params:
        return (
            "I don't have that itinerary anymore - please run search_flights again "
            "and pick an option from the fresh results."
        )

    resolved = await _resolve_booking_link(itinerary, ctx.context.search_params)
    if not resolved:
        return "Couldn't generate a booking link for that option right now - please try again in a moment."

    booking_currency = ctx.context.search_params.get("currency", "INR")
    price_str = (
        f"{_currency_symbol(booking_currency)}{resolved['price']}"
        if resolved["price"] is not None
        else "price shown at checkout"
    )
    return (
        f"Booking link for option {itinerary_number} - {resolved['book_with']}, {price_str}:\n{resolved['url']}\n\n"
        "This link takes the user to the vendor's own site to finish the booking - "
        "we don't process payments here."
    )


def _itinerary_to_card(itinerary: dict, index: int, booking: dict | None, currency: str) -> dict:
    legs = itinerary.get("flights") or []
    first_leg = legs[0] if legs else {}
    last_leg = legs[-1] if legs else first_leg
    departure = first_leg.get("departure_airport") or {}
    arrival = last_leg.get("arrival_airport") or {}

    # booking["price"] comes from the booking_options call made to resolve
    # the link itself - a second, later SerpAPI request that reflects the
    # live per-vendor fare, not just the aggregated estimate from the
    # original search. Prefer it when we have it; the search-time price is
    # only a fallback for options where the booking link never resolved.
    price = booking["price"] if booking and booking.get("price") is not None else itinerary.get("price")

    return {
        "index": index,
        "airline": first_leg.get("airline"),
        "airline_logo": first_leg.get("airline_logo") or itinerary.get("airline_logo"),
        "flight_number": first_leg.get("flight_number"),
        "departure_code": departure.get("id"),
        "departure_time": departure.get("time"),
        "arrival_code": arrival.get("id"),
        "arrival_time": arrival.get("time"),
        "duration_minutes": itinerary.get("total_duration"),
        "stops": max(len(legs) - 1, 0),
        "price": price,
        "currency": currency,
        "booking_url": booking["url"] if booking else None,
        "book_with": booking["book_with"] if booking else None,
    }


def build_flight_cards(state: SessionState) -> list[dict]:
    """Structured JSON for the frontend's flight-card UI, built entirely
    from state search_flights already populated - no extra SerpAPI calls.

    One-way results, or round-trip RETURN options (see the module
    docstring) - either way, these are the bookable set. Returns [] if
    there's nothing to show.
    """
    currency = (state.search_params or {}).get("currency", "INR")
    return [
        _itinerary_to_card(itinerary, index, state.bookings.get(index), currency)
        for index, itinerary in sorted(state.itineraries.items())
    ]


def build_outbound_card(state: SessionState) -> dict | None:
    """Structured JSON for the round-trip outbound-leg summary card.

    None for one-way searches (state.outbound_itinerary is only set for
    round trips) or when there's nothing stashed. This leg isn't
    independently priced or bookable - the return card's price already
    covers the full round trip - so price/booking fields are always null;
    index 0 is a placeholder (never a real, selectable option number).
    """
    if state.outbound_itinerary is None:
        return None
    currency = (state.search_params or {}).get("currency", "INR")
    card = _itinerary_to_card(state.outbound_itinerary, 0, None, currency)
    card["price"] = None
    return card
