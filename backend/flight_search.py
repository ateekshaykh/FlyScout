"""
Flight search (and booking hand-off) via SerpAPI's Google Flights engine.

search_flights(), select_outbound_flight(), and get_booking_link() are
registered on the Agent as tools. search_flights expects IATA codes, not
free-text place names - the agent is instructed (see agent.py) to resolve
those first with lookup_airport_code.

Round trips are a two-step search on Google Flights (and therefore SerpAPI):
the first call returns OUTBOUND itineraries, each carrying a
departure_token; a second call with that token returns RETURN itineraries,
each already priced as the full round trip and carrying its OWN
booking_token (verified live - see SessionState). search_flights shows those
OUTBOUND options as selectable cards and stops there - it does NOT search
returns itself. select_outbound_flight takes the user's pick and runs that
second search, so the RETURN options it produces are what's actually
bookable, exactly like one-way results are. This split means showing the
outbound choices costs nothing extra (they're all already in the first
response - only ONE outbound's return search actually costs a further
SerpAPI call, whichever the user ends up picking).

Booking hand-off is a further two-step flow, the same for one-way results
and round-trip return options: an itinerary's booking_token fetches
booking_options, which carries a {url, post_data} pair for Google's own
click-redirector (google.com/travel/clk/f). POSTing that server-side
returns an HTML page with a meta-refresh to the REAL airline/OTA booking
page (verified live - e.g. a goindigo.in URL) - we resolve that and hand
the clean final URL to the user. Neither tool ever completes a purchase;
they only get the user to the vendor's own page to do that themselves.

IMPORTANT (verified live, not documented by SerpAPI itself): a single
booking_options response is a LIST, not one offer - the exact same flight
is often bookable through the airline itself AND several OTAs (Cleartrip,
MakeMyTrip, Expedia, Kiwi.com, ...) at DIFFERENT prices, anywhere from 1
entry (budget domestic carriers, typically) up to 20+ (seen live on
popular international routes). It is also NOT sorted by price - the
airline's own listing usually comes first regardless of whether it's
actually cheapest. _resolve_booking_link (the eager, per-card link) picks
the genuinely cheapest entry rather than the first; get_reseller_options
lets the user see and pick from the rest, on demand, for ANY shown
itinerary - every card gets this, since each flight has its own
independent set of sellers. Neither costs an extra SerpAPI call beyond
the ONE booking_options request already made per shown itinerary - all of
this data is already in that one response, previously just discarded past
index 0.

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
from datetime import date, datetime
from urllib.parse import urlsplit

import httpx
import serpapi
from agents import RunContextWrapper, function_tool

from airlines import normalize_airlines, unknown_airlines_message

logger = logging.getLogger("flyscout")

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

# Cap on how many sellers get_reseller_options actually resolves real
# redirect links for. A single itinerary can have 15-20+ entries in its raw
# booking_options list (verified live - see the module docstring below) -
# resolving every one would mean that many extra redirect POSTs for one
# button click. Prices for ALL of them are already known for free (same
# response), so this sorts by price FIRST and only spends redirect POSTs on
# the cheapest few - the ones actually worth showing.
_MAX_RESELLERS = 6


def _currency_symbol(currency: str) -> str:
    return _CURRENCY_SYMBOLS.get(currency.upper(), currency.upper() + " ")

# How every refusal to search over a bad date starts.
DATE_REJECTED = "Search not run"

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

    # No default - unlike every field below, this MUST be set at
    # construction (main.py passes the connection's authenticated user id),
    # so it has to come first per dataclass field-ordering rules (a
    # non-default field can't follow a defaulted one).
    user_id: str
    # Loaded once per connection from Postgres (preferences.py) - safe to
    # reuse across searches, unlike everything else here: see
    # preferences.py's module docstring for why preferences aren't subject
    # to the same "never trust stale data" rule as flight results.
    preferences: "Preferences | None" = None
    itineraries: dict[int, dict] = field(default_factory=dict)
    search_params: dict | None = None
    # Booking links resolved inline during the last search_flights call,
    # keyed the same as itineraries - lets the websocket layer build
    # structured flight-card data without a second SerpAPI round trip.
    bookings: dict[int, dict | None] = field(default_factory=dict)
    # The RAW booking_options list SerpAPI returned for each itinerary
    # (unresolved redirect links, every seller, not just the cheapest one
    # bookings above already resolved) - keyed the same as itineraries.
    # Already fetched as a side effect of resolving `bookings`, so
    # get_reseller_options can serve from this with zero extra SerpAPI
    # calls, only resolving real redirect links for whichever cheapest few
    # the user actually asks to see.
    raw_booking_options: dict[int, list[dict]] = field(default_factory=dict)
    # Populated by get_reseller_options: {itinerary_number: [sellers...]},
    # cheapest first, each with a real resolved redirect url. Always a
    # FRESH single-entry dict (never merged/mutated) - same "assign, don't
    # mutate" convention as itineraries/outbound_options, so main.py's
    # identity check (`is not`) reliably detects a new call.
    reseller_options: dict[int, list[dict]] = field(default_factory=dict)
    # Round-trip only: the CHOSEN outbound leg, shown as an informational
    # (non-bookable - its price is bundled into the return options' price)
    # card above the return options. None for one-way searches, or before a
    # round trip's outbound pick has been made (see outbound_options below).
    outbound_itinerary: dict | None = None
    # Round-trip only: outbound leg OPTIONS awaiting the user's pick -
    # populated by search_flights, consumed by select_outbound_flight (which
    # clears it back to {} once a pick is committed). Empty for a one-way
    # search, or once a round trip's pick has been made.
    outbound_options: dict[int, dict] = field(default_factory=dict)
    outbound_search_params: dict | None = None


def _today() -> date:
    # Server local time - the same "today" agent.py puts in the instructions.
    return datetime.now().astimezone().date()


def _date_problem(outbound_date: str, return_date: str | None) -> str | None:
    """Why these dates can't be searched, or None. The instructions tell the
    model to refuse past dates itself, but it doesn't reliably (see evals/)."""
    today = _today()
    for label, value in (("departure", outbound_date), ("return", return_date)):
        if not value:
            continue
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return f"{DATE_REJECTED}: the {label} date {value!r} isn't a valid YYYY-MM-DD date."
        if parsed < today:
            return (
                f"{DATE_REJECTED}: the {label} date {value} is in the past (today is {today}). "
                "Tell the user and ask for a new date."
            )
    return None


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
    travel_class: str | None = None,
    max_stops: int | None = None,
    preferred_airlines: list[str] | None = None,
    avoided_airlines: list[str] | None = None,
    max_price: int | None = None,
    currency: str = "INR",
) -> str:
    """Search real flights on Google Flights (via SerpAPI).

    Always resolve place names to IATA codes with lookup_airport_code first
    - this tool needs real 3-letter codes, not free-text city/airport names.

    max_stops/preferred_airlines/avoided_airlines/max_price/travel_class are
    NEVER applied automatically from the user's saved preferences (see
    save_preference) - only pass one when the user has explicitly asked you
    to apply it for THIS search (see the "Applying saved preferences"
    instructions elsewhere in your system prompt for exactly when that is).
    Otherwise omit them and search plainly on just what the user stated.

    Args:
        origin_iata: 3-letter IATA departure airport or city code (e.g. "SFO", "NYC").
        destination_iata: 3-letter IATA arrival airport or city code.
        outbound_date: Departure date as YYYY-MM-DD. Must be today or later.
        return_date: Return date as YYYY-MM-DD for a round trip. Omit entirely for one-way.
        adults: Number of adult passengers (default 1).
        travel_class: One of "economy", "premium_economy", "business", "first".
            Defaults to "economy" if omitted.
        max_stops: 1 = nonstop only, 2 = 1 stop or fewer, 3 = 2 stops or
            fewer. Omit to allow any number of stops.
        preferred_airlines: IATA codes or alliance names (STAR_ALLIANCE,
            SKYTEAM, ONEWORLD) to restrict results to.
        avoided_airlines: Same format - airlines/alliances to exclude.
            Can't be combined with preferred_airlines in the same search -
            if both are given, preferred_airlines (the more specific ask) wins.
        max_price: Maximum ticket price. Omit to leave unlimited.
        currency: 3-letter ISO currency code for prices (default "INR"). Only
            override this if the user explicitly asks for a different currency.

    Returns:
        A short plain-text summary for you to relay in one or two sentences
        - NOT a listing to reproduce. The actual results (times, prices,
        booking links) are sent to the user directly as flight cards. For a
        one-way search, the numbered options are bookable directly. For a
        round trip, this only finds OUTBOUND options - shown as selectable
        cards, none of them bookable yet - and does NOT search return
        flights. Once the user picks one, call select_outbound_flight with
        their choice to search returns priced against it. Or a plain
        message if the search failed or found nothing.
    """
    problem = _date_problem(outbound_date, return_date)
    if problem:
        return problem

    preferred_airlines, unknown_preferred = normalize_airlines(preferred_airlines)
    avoided_airlines, unknown_avoided = normalize_airlines(avoided_airlines)
    # Dropping one silently would show flights the user asked to leave out.
    if unknown_preferred or unknown_avoided:
        return "Search not run. " + unknown_airlines_message(unknown_preferred + unknown_avoided)

    travel_class_code = _TRAVEL_CLASS.get((travel_class or "economy").lower().replace(" ", "_"), 1)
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
    if max_stops:
        params["stops"] = max_stops
    if max_price:
        params["max_price"] = max_price
    # SerpAPI rejects include_airlines and exclude_airlines together in one
    # request - if the model somehow passed both, the more specific ask
    # (an explicit allow-list) wins.
    if preferred_airlines:
        params["include_airlines"] = ",".join(preferred_airlines)
    elif avoided_airlines:
        params["exclude_airlines"] = ",".join(avoided_airlines)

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
        # Hygiene in case a PREVIOUS search on this connection was a round
        # trip that left a pending (unselected) outbound choice behind -
        # this one-way search supersedes it.
        ctx.context.outbound_options = {}
        ctx.context.outbound_search_params = None
        # A fresh search invalidates any reseller list shown for a PREVIOUS
        # search's cards - the numbering means something different now.
        ctx.context.reseller_options = {}

        # Resolve a booking link for every displayed option up front, in
        # parallel, so they show up right next to each flight instead of
        # requiring a separate get_booking_link call per option. This costs
        # one extra SerpAPI call per shown option (up to 5) on every search -
        # the SAME call also hands back every OTHER seller for that
        # itinerary (raw_booking_options), for get_reseller_options to use
        # later at no further SerpAPI cost.
        resolved = await asyncio.gather(*(_resolve_booking_link(item, params) for item in shown))
        ctx.context.bookings = {i: booking for i, (booking, _) in enumerate(resolved, start=1)}
        ctx.context.raw_booking_options = {i: raw for i, (_, raw) in enumerate(resolved, start=1)}

        # Deliberately NOT returning the per-flight listing here - the
        # frontend renders these as cards from ctx.context independently of
        # this return value, and if the model can SEE a rich formatted list
        # it tends to repeat it back verbatim regardless of prompt
        # instructions. Give it just enough to write one short sentence,
        # nothing to paraphrase into a duplicate - no prices either: even a
        # bare price range got repeated in replies (caught by evals/).
        return (
            f"Found {len(shown)} one-way option(s) from {origin} to {destination} on {outbound_date} "
            f"These are already displayed to the user as flight cards with prices and booking "
            f"links. You are not given the prices - do not state any, or list flight numbers or "
            f"times, in your reply. Reply in at most two sentences."
        )

    # Round trip: Google Flights (and SerpAPI) commits to ONE outbound leg
    # first, then searches again with ITS departure_token to get RETURN
    # options priced against it. We used to auto-pick the top-ranked
    # outbound and do that second search immediately; now we stop here and
    # let the user pick - select_outbound_flight (below) does the second
    # search once they have. This search's own bookable state (from a
    # PREVIOUS round trip on this connection, if any) is stale the moment a
    # new search starts, so it's cleared here rather than left to confuse a
    # get_booking_link call against the wrong itineraries.
    ctx.context.itineraries = {}
    ctx.context.bookings = {}
    ctx.context.raw_booking_options = {}
    ctx.context.reseller_options = {}
    ctx.context.outbound_itinerary = None
    ctx.context.search_params = None

    shown = outbound_flights[:_DISPLAY_LIMIT]
    ctx.context.outbound_options = dict(enumerate(shown, start=1))
    ctx.context.outbound_search_params = dict(params)

    return (
        f"Found {len(shown)} outbound option(s) from {origin} to {destination} on {outbound_date} "
        f"for a round trip returning {return_date}. These are already displayed to the user as "
        f"selectable cards (not bookable yet) - do not list flight numbers, times, or prices in "
        f"your reply. Ask the user to pick one, then call select_outbound_flight with their choice "
        f"to search return flights priced against it. Reply in at most two sentences."
    )


@function_tool
async def select_outbound_flight(ctx: RunContextWrapper[SessionState], option_number: int) -> str:
    """Pick a round-trip's outbound flight and search return flights priced against it.

    Call this once the user has picked one of the outbound options
    search_flights just showed them (usually via an exact message like "Use
    outbound option 2 for this round trip." - sent automatically when they
    click Select on a card; call the tool immediately when you see that, no
    need to confirm first). Only works for the outbound options from the
    MOST RECENT search_flights call - if the user searched again since, the
    numbering has changed and this needs a fresh pick.

    Args:
        option_number: The number (1, 2, 3, ...) of the outbound option the
            user picked, from search_flights's most recent results.

    Returns:
        A short plain-text summary for you to relay in one or two sentences
        - NOT a listing to reproduce. The return options (now bookable,
        each priced for the full round trip) are sent to the user directly
        as flight cards, alongside the chosen outbound shown for context.
        Or a plain message if the option number is stale/invalid or the
        return search failed.
    """
    chosen = ctx.context.outbound_options.get(option_number)
    params = ctx.context.outbound_search_params
    if chosen is None or not params:
        return (
            "I don't have that outbound option anymore - please run search_flights again "
            "and pick a fresh option."
        )

    token = chosen.get("departure_token")
    if not token:
        return "That outbound option doesn't have return-leg pricing available - please pick a different one."

    try:
        returning = await _run_search({**params, "departure_token": token})
    except (serpapi.SerpApiError, RuntimeError) as e:
        logger.warning("SerpAPI return-leg search error: %s", e)
        return "Found that outbound option, but the return-leg search failed - please try again."

    return_flights = (returning.get("best_flights") or []) + (returning.get("other_flights") or [])
    if not return_flights:
        return (
            "That outbound option has no return flights available for the selected return date - "
            "please pick a different outbound option, or search again with a different return date."
        )

    shown = return_flights[:_DISPLAY_LIMIT]
    ctx.context.itineraries = dict(enumerate(shown, start=1))
    ctx.context.search_params = dict(params)
    ctx.context.outbound_itinerary = chosen
    # The pick is now committed - clear the pending choices so a stale
    # option number from before this pick can't be reused by mistake.
    ctx.context.outbound_options = {}
    ctx.context.outbound_search_params = None
    # A fresh set of return options invalidates any reseller list shown for
    # a PREVIOUS set's cards - the numbering means something different now.
    ctx.context.reseller_options = {}

    resolved = await asyncio.gather(*(_resolve_booking_link(item, params) for item in shown))
    ctx.context.bookings = {i: booking for i, (booking, _) in enumerate(resolved, start=1)}
    ctx.context.raw_booking_options = {i: raw for i, (_, raw) in enumerate(resolved, start=1)}

    outbound_airline = (chosen.get("flights") or [{}])[0].get("airline", "the selected airline")
    return (
        f"Found {len(shown)} return option(s) paired with the {outbound_airline} outbound the user "
        f"picked. These are already displayed to the user as cards, with prices - the "
        f"chosen outbound flight plus selectable return options, each priced for the full round "
        f"trip. You are not given the prices - do not state any, or list flight numbers or times, "
        f"in your reply. Reply in at most two sentences."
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


def is_safe_web_url(url: str) -> bool:
    """True only for an absolute http(s) URL with a host. Everything that ends
    up as a link the user clicks must pass this: a `javascript:` or `data:` URL
    in an href would run script in the app's own origin (and so could read the
    login token), and a relative path is never a vendor's booking page."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)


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


def _extract_offer(option: dict) -> dict | None:
    """Pulls the actual {book_with, price, booking_request, ...} offer out
    of one raw booking_options entry.

    "together" = single vendor sells both directions as one ticket (the
    normal one-way case here). Falls back to "departing" defensively in
    case SerpAPI ever splits a one-way result into separate legs.
    """
    return option.get("together") or option.get("departing")


async def _resolve_redirect(booking_request: dict) -> str | None:
    """POSTs one offer's booking_request to Google's own click-redirector
    and returns the REAL vendor URL it redirects to, or None on any
    failure. Not a SerpAPI call - a plain request to google.com/travel/clk/f
    - so resolving several of these costs nothing against SerpAPI quota,
    only extra latency."""
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=15) as http_client:
            response = await http_client.post(
                booking_request["url"],
                content=booking_request["post_data"],
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        # InvalidURL is NOT an HTTPError: httpx raises it itself when a response's
        # Location header isn't a parseable URL (e.g. "javascript:..."), and
        # letting it escape would fail the whole search over one bad redirect.
        logger.warning("Booking redirect POST failed: %s", e)
        return None
    url = _extract_redirect_url(response)
    if url is not None and not is_safe_web_url(url):
        # Google's redirector only ever returns a vendor's https page. Anything
        # else is refused rather than handed to the browser as a link.
        logger.warning("Refusing a booking redirect that isn't an http(s) URL: %.80r", url)
        return None
    return url


async def _resolve_booking_link(itinerary: dict, search_params: dict) -> tuple[dict | None, list[dict]]:
    """Resolve one itinerary's booking_token to its cheapest real vendor URL.

    Returns (link, raw_options):
    - link: {"url", "book_with", "price"} for the CHEAPEST resolvable
      offer (NOT necessarily the first one SerpAPI listed - see the module
      docstring, booking_options isn't price-sorted), or None on ANY
      failure (missing token, SerpAPI error, no offer, no redirect found).
    - raw_options: the full, unresolved booking_options list exactly as
      SerpAPI returned it (every seller, not just the cheapest) - stashed
      by callers into SessionState.raw_booking_options so
      get_reseller_options can serve the rest later without a second
      SerpAPI call. Always [] when the SerpAPI call itself failed.

    Used both to build links inline during search_flights/
    select_outbound_flight (where a hole just means that one option has no
    link) and by get_booking_link (which turns a None into a user-facing
    explanation).
    """
    token = itinerary.get("booking_token")
    if not token:
        return None, []

    try:
        booking_result = await _run_search({**search_params, "booking_token": token})
    except (serpapi.SerpApiError, RuntimeError) as e:
        logger.warning("SerpAPI booking_options error: %s", e)
        return None, []

    options = booking_result.get("booking_options") or []
    if not options:
        return None, []

    offers = [(opt, _extract_offer(opt)) for opt in options]
    resolvable = [
        (opt, offer) for opt, offer in offers if offer and offer.get("booking_request") and offer.get("price") is not None
    ]
    if not resolvable:
        return None, options

    _, cheapest_offer = min(resolvable, key=lambda pair: pair[1]["price"])
    final_url = await _resolve_redirect(cheapest_offer["booking_request"])
    if not final_url:
        return None, options

    link = {"url": final_url, "book_with": cheapest_offer.get("book_with", "the airline"), "price": cheapest_offer["price"]}
    return link, options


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

    resolved, raw_options = await _resolve_booking_link(itinerary, ctx.context.search_params)
    # Keep raw_booking_options in sync too, so a "compare sellers" click on
    # this option after a retry still has fresh data to work from.
    ctx.context.raw_booking_options[itinerary_number] = raw_options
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


@function_tool
async def get_reseller_options(ctx: RunContextWrapper[SessionState], itinerary_number: int) -> str:
    """Show the different sellers offering one specific flight, cheapest first.

    Only call this when the user explicitly asks to compare/see other
    sellers or booking sites for ONE flight already found by search_flights
    (or select_outbound_flight) - usually via the exact message "Show
    booking options for option N." sent automatically the moment they
    click that flight's Compare sellers button (every bookable card has
    one) - call immediately, no confirmation needed. Same numbering as
    get_booking_link. Costs nothing extra against the search budget - this
    data was already fetched when that flight was first shown, just not
    all of it resolved to real links yet.

    Args:
        itinerary_number: The number (1, 2, 3, ...) of the option to show
            sellers for.

    Returns:
        A short summary for you to relay in one sentence - the sellers
        themselves (name, price, real booking link) are shown to the user
        directly as a clickable list, cheapest first. Do NOT list them
        yourself. Or a plain explanation if none could be resolved.
    """
    raw_options = ctx.context.raw_booking_options.get(itinerary_number)
    if not raw_options:
        return (
            "I don't have other sellers for that option anymore - please run search_flights "
            "again and pick a fresh option."
        )

    offers = [_extract_offer(opt) for opt in raw_options]
    resolvable = [o for o in offers if o and o.get("booking_request") and o.get("price") is not None]
    if not resolvable:
        return "Couldn't find any sellers for that option right now - please try again in a moment."

    # Sorted by price FIRST (free - already known from the same response),
    # THEN only the cheapest _MAX_RESELLERS actually get a redirect POST -
    # see _MAX_RESELLERS' comment for why.
    resolvable.sort(key=lambda o: o["price"])
    top = resolvable[:_MAX_RESELLERS]

    resolved_urls = await asyncio.gather(*(_resolve_redirect(o["booking_request"]) for o in top))
    sellers = [
        {
            "book_with": offer.get("book_with", "the airline"),
            "price": offer["price"],
            "url": url,
            # SerpAPI reuses this field for both cases: the operating
            # airline's own logo when offer["airline"] is true, or the
            # OTA/partner's own brand logo otherwise (e.g.
            # partner_logos/70px/CLEARTRIP.png) - verified live, a real
            # per-seller logo either way, not just airline-only.
            "logo": (offer.get("airline_logos") or [None])[0],
        }
        for offer, url in zip(top, resolved_urls)
        if url
    ]
    if not sellers:
        return "Couldn't resolve booking links for that option's sellers right now - please try again."

    # A FRESH single-entry dict, not a merge - see the field's docstring in
    # SessionState for why (main.py's identity check relies on this).
    ctx.context.reseller_options = {itinerary_number: sellers}

    return (
        f"Found {len(sellers)} seller(s) for option {itinerary_number}, cheapest is "
        f"{sellers[0]['book_with']}. These are shown to the user directly as a clickable list, "
        "with prices - do not list them or state prices yourself. Reply in at most two sentences."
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


def build_outbound_card(state: SessionState, return_flight_cards: list[dict]) -> dict | None:
    """Structured JSON for the round-trip outbound-leg summary card.

    None for one-way searches (state.outbound_itinerary is only set for
    round trips) or when there's nothing stashed. This leg is never
    independently priced or bookable - booking_url/book_with are always
    null - but it's no longer priceless either: Google doesn't split a
    round trip's fare per leg, only the combined total (see the module
    docstring), and that total varies by which RETURN option gets paired
    with this outbound - so `price` here is the CHEAPEST of the currently
    shown return options (real data, never invented), for the frontend to
    show as a "from" price. `return_flight_cards` is build_flight_cards's
    own output - pass it in rather than recomputing, so there's exactly one
    place per-card prices get resolved (booking price preferred, search-time
    price as fallback - see _itinerary_to_card).
    """
    if state.outbound_itinerary is None:
        return None
    currency = (state.search_params or {}).get("currency", "INR")
    card = _itinerary_to_card(state.outbound_itinerary, 0, None, currency)
    return_prices = [c["price"] for c in return_flight_cards if c["price"] is not None]
    card["price"] = min(return_prices) if return_prices else None
    return card


def build_outbound_option_cards(state: SessionState) -> list[dict]:
    """Structured JSON for the round-trip outbound-leg CHOICE cards - shown
    while the user hasn't picked one yet (see select_outbound_flight).

    Not independently priced (Google doesn't price a lone outbound leg -
    same reasoning as build_outbound_card) or bookable, so price/booking
    fields are always null. Unlike build_outbound_card's single placeholder
    index, each card here keeps its real option number (1, 2, 3, ...) -
    that's exactly what select_outbound_flight expects back. Returns []
    once a pick has been made (state.outbound_options is cleared then) or
    for a one-way search.
    """
    currency = (state.outbound_search_params or {}).get("currency", "INR")
    cards = []
    for index, itinerary in sorted(state.outbound_options.items()):
        card = _itinerary_to_card(itinerary, index, None, currency)
        card["price"] = None
        cards.append(card)
    return cards
