"""The flight tools (search_flights, select_outbound_flight, get_booking_link,
get_reseller_options) and the card builders, with SerpAPI and the redirect
step stubbed out - so these test the app's own decisions (what gets asked of
SerpAPI, what gets stored, what the model is told), not Google's data."""
import json
from datetime import date

import pytest
import requests
import serpapi

import flight_search as fs
from helpers import invoke_tool
from preferences import Preferences


def flight(n, price=1000, airline="IndiGo", token=True):
    item = {
        "price": price,
        "total_duration": 130,
        "airline_logo": f"https://logo/{airline}.png",
        "flights": [
            {
                "airline": airline,
                "flight_number": f"6E {n}",
                "airline_logo": f"https://logo/{airline}.png",
                "departure_airport": {"id": "BOM", "time": "2026-11-06 06:15"},
                "arrival_airport": {"id": "DEL", "time": "2026-11-06 08:25"},
            }
        ],
    }
    if token:
        item["booking_token"] = f"book-{n}"
        item["departure_token"] = f"dep-{n}"
    return item


class SerpApiStub:
    """Replaces flight_search._run_search; records every call's params."""

    def __init__(self, monkeypatch):
        self.calls: list[dict] = []
        self.responses: list = []  # popped per call: a dict to return or an Exception to raise
        monkeypatch.setattr(fs, "_run_search", self)

    async def __call__(self, params):
        self.calls.append(dict(params))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """The dates below are fixed, so "today" has to be too."""
    monkeypatch.setattr(fs, "_today", lambda: date(2026, 11, 1))


@pytest.fixture
def serp(monkeypatch):
    return SerpApiStub(monkeypatch)


@pytest.fixture
def links(monkeypatch):
    """Stub _resolve_booking_link: every itinerary gets a link keyed on its token."""
    resolved = []

    async def fake(itinerary, params):
        resolved.append(itinerary["booking_token"])
        raw = [{"together": {"book_with": "IndiGo", "price": itinerary["price"], "booking_request": {"url": "u", "post_data": "p"}}}]
        return {"url": f"https://vendor/{itinerary['booking_token']}", "book_with": "IndiGo", "price": itinerary["price"] - 50}, raw

    monkeypatch.setattr(fs, "_resolve_booking_link", fake)
    return resolved


@pytest.fixture
def state():
    return fs.SessionState(user_id="u-1")


ONE_WAY = dict(origin_iata="bom", destination_iata="del", outbound_date="2026-11-06")


# --- search_flights: one way ---------------------------------------------------


async def test_one_way_builds_the_serpapi_request(serp, links, state):
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **ONE_WAY, adults=2, travel_class="Premium Economy", currency="usd")
    (params,) = serp.calls
    assert params == {
        "engine": "google_flights",
        "departure_id": "BOM",  # upper-cased
        "arrival_id": "DEL",
        "outbound_date": "2026-11-06",
        "adults": 2,
        "travel_class": 2,  # "Premium Economy" -> premium_economy
        "type": 2,  # one-way
        "currency": "USD",
        "hl": "en",
        "gl": "us",
    }


async def test_unknown_cabin_defaults_to_economy_and_currency_maps_region(serp, links, state):
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **ONE_WAY, travel_class="space", currency="eur")
    assert (serp.calls[0]["travel_class"], serp.calls[0]["gl"]) == (1, "de")


async def test_one_way_stores_cards_state_and_shows_at_most_five(serp, links, state):
    serp.responses = [{"best_flights": [flight(1), flight(2), flight(3)], "other_flights": [flight(4), flight(5), flight(6), flight(7)]}]
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert sorted(state.itineraries) == [1, 2, 3, 4, 5]
    assert len(serp.calls) == 1  # a link per shown option is resolved via the stub, not extra searches here
    assert links == ["book-1", "book-2", "book-3", "book-4", "book-5"]
    assert state.bookings[1]["url"] == "https://vendor/book-1"
    assert sorted(state.raw_booking_options) == [1, 2, 3, 4, 5]
    assert state.search_params["type"] == 2
    assert state.outbound_itinerary is None and state.outbound_options == {}
    assert "Found 5 one-way option(s) from BOM to DEL on 2026-11-06" in out


@pytest.mark.parametrize(
    "dates, reason",
    [
        ({"outbound_date": "2026-10-31"}, "departure date 2026-10-31 is in the past"),
        ({"return_date": "2026-10-31"}, "return date 2026-10-31 is in the past"),
        ({"outbound_date": "next friday"}, "isn't a valid YYYY-MM-DD date"),
    ],
)
async def test_bad_dates_never_reach_serpapi(serp, state, dates, reason):
    out = await invoke_tool(fs.search_flights, state, **{**ONE_WAY, **dates})
    assert out.startswith(fs.DATE_REJECTED) and reason in out
    assert serp.calls == [] and state.itineraries == {}


async def test_today_can_still_be_searched(serp, links, state):
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **{**ONE_WAY, "outbound_date": "2026-11-01"})
    assert len(serp.calls) == 1


async def test_model_is_never_handed_the_listing(serp, links, state):
    serp.responses = [{"best_flights": [flight(1, price=4321), flight(2, price=9876)]}]
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert "4321" not in out and "9876" not in out  # not even a price range
    assert "6E" not in out and "06:15" not in out  # no flight numbers or times to parrot back
    assert "do not state any" in out


async def test_new_one_way_search_clears_a_pending_round_trip_choice(serp, links, state):
    state.outbound_options = {1: flight(9)}
    state.outbound_search_params = {"x": 1}
    state.reseller_options = {1: [{"book_with": "Old"}]}
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert state.outbound_options == {} and state.outbound_search_params is None
    assert state.reseller_options == {}  # numbering changed, so old seller lists are void


async def test_no_flights_found_message(serp, links, state):
    serp.responses = [{"best_flights": [], "other_flights": []}]
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert out.startswith("No flights found from BOM to DEL on 2026-11-06")
    assert state.itineraries == {}


# --- search_flights: filters / preferences -------------------------------------


FILTER_KEYS = {"stops", "max_price", "include_airlines", "exclude_airlines"}


async def test_saved_preferences_are_never_applied_automatically(serp, links, state):
    state.preferences = Preferences(max_stops=1, preferred_cabin="business", preferred_airlines=["LH"], avoided_airlines=["SG"], max_price=5000)
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **ONE_WAY)
    params = serp.calls[0]
    assert not (FILTER_KEYS & set(params))
    assert params["travel_class"] == 1  # still economy: the saved "business" wasn't used either


async def test_explicit_filters_are_passed_through(serp, links, state):
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **ONE_WAY, max_stops=2, max_price=7000, avoided_airlines=["SG", "G8"])
    params = serp.calls[0]
    assert (params["stops"], params["max_price"], params["exclude_airlines"]) == (2, 7000, "SG,G8")
    assert "include_airlines" not in params


async def test_preferred_airlines_win_over_avoided(serp, links, state):
    serp.responses = [{"best_flights": [flight(1)]}]
    await invoke_tool(fs.search_flights, state, **ONE_WAY, preferred_airlines=["6E", "UK"], avoided_airlines=["SG"])
    params = serp.calls[0]
    assert params["include_airlines"] == "6E,UK"
    assert "exclude_airlines" not in params  # SerpAPI rejects both together


# --- search_flights: round trip ------------------------------------------------


async def test_round_trip_stops_at_outbound_options(serp, links, state):
    state.itineraries = {1: flight(9)}  # stale bookable state from an earlier search
    state.bookings = {1: {"url": "old"}}
    serp.responses = [{"best_flights": [flight(1), flight(2)]}]
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY, return_date="2026-11-08")
    assert len(serp.calls) == 1 and serp.calls[0]["type"] == 1 and serp.calls[0]["return_date"] == "2026-11-08"
    assert sorted(state.outbound_options) == [1, 2]
    assert state.outbound_search_params["return_date"] == "2026-11-08"
    # Nothing bookable yet, and no booking links were spent on outbound options.
    assert state.itineraries == {} and state.bookings == {} and links == []
    assert "select_outbound_flight" in out and "not bookable yet" in out


# --- search_flights: failures --------------------------------------------------


async def test_http_error_is_reported_not_raised(serp, state):
    resp = requests.Response()
    resp.status_code = 429
    resp._content = json.dumps({"error": "Your account has run out of searches."}).encode()
    serp.responses = [serpapi.HTTPError(requests.exceptions.HTTPError(response=resp))]
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert out == "Flight search failed (Your account has run out of searches.) - please try again."


async def test_http_error_without_a_json_body_falls_back_to_the_status(serp, state):
    resp = requests.Response()
    resp.status_code = 502
    resp._content = b"<html>bad gateway</html>"
    serp.responses = [serpapi.HTTPError(requests.exceptions.HTTPError(response=resp))]
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert "HTTP 502" in out and "None" not in out


async def test_timeout_and_generic_serpapi_errors(serp, state):
    serp.responses = [serpapi.TimeoutError("slow")]
    assert await invoke_tool(fs.search_flights, state, **ONE_WAY) == "Flight search timed out - try again."
    serp.responses = [serpapi.SerpApiError("boom")]
    assert (await invoke_tool(fs.search_flights, state, **ONE_WAY)).startswith("Flight search failed: ")


async def test_missing_api_key_is_a_readable_message(monkeypatch, state):
    monkeypatch.setattr(fs, "_client", None)
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    out = await invoke_tool(fs.search_flights, state, **ONE_WAY)
    assert "SERPAPI_API_KEY is not set" in out


# --- select_outbound_flight ----------------------------------------------------


@pytest.fixture
def round_trip_state(state):
    state.outbound_options = {1: flight(1, airline="Air India"), 2: flight(2)}
    state.outbound_search_params = {"engine": "google_flights", "currency": "INR", "type": 1, "return_date": "2026-11-08"}
    return state


async def test_selecting_an_outbound_searches_returns_with_its_token(serp, links, round_trip_state):
    st = round_trip_state
    serp.responses = [{"best_flights": [flight(11, price=3000), flight(12, price=2500)]}]
    out = await invoke_tool(fs.select_outbound_flight, st, option_number=1)
    assert serp.calls[0]["departure_token"] == "dep-1"
    assert serp.calls[0]["return_date"] == "2026-11-08"
    assert sorted(st.itineraries) == [1, 2]
    assert st.outbound_itinerary["flights"][0]["airline"] == "Air India"
    # The pick is committed: pending choices can't be reused by mistake.
    assert st.outbound_options == {} and st.outbound_search_params is None
    assert st.search_params["type"] == 1
    assert "Air India outbound" in out and "2500" not in out and "3000" not in out and "6E" not in out


async def test_stale_or_unknown_outbound_option_asks_for_a_fresh_search(serp, round_trip_state):
    out = await invoke_tool(fs.select_outbound_flight, round_trip_state, option_number=9)
    assert "don't have that outbound option anymore" in out
    assert serp.calls == []


async def test_outbound_without_a_departure_token(serp, round_trip_state):
    round_trip_state.outbound_options[3] = flight(3, token=False)
    out = await invoke_tool(fs.select_outbound_flight, round_trip_state, option_number=3)
    assert "doesn't have return-leg pricing" in out
    assert serp.calls == []


async def test_return_search_failure_keeps_the_choice_available(serp, round_trip_state):
    serp.responses = [serpapi.SerpApiError("nope")]
    out = await invoke_tool(fs.select_outbound_flight, round_trip_state, option_number=1)
    assert "return-leg search failed" in out
    assert 1 in round_trip_state.outbound_options  # user can pick again


async def test_no_return_flights(serp, round_trip_state):
    serp.responses = [{"best_flights": [], "other_flights": []}]
    out = await invoke_tool(fs.select_outbound_flight, round_trip_state, option_number=1)
    assert "no return flights available" in out
    assert round_trip_state.itineraries == {}


# --- get_booking_link ----------------------------------------------------------


async def test_booking_link_for_a_searched_itinerary(links, state):
    state.itineraries = {2: flight(2, price=3000)}
    state.search_params = {"currency": "INR"}
    out = await invoke_tool(fs.get_booking_link, state, itinerary_number=2)
    assert "https://vendor/book-2" in out and "IndiGo" in out and "₹2950" in out
    assert "we don't process payments" in out
    assert 2 in state.raw_booking_options  # kept in sync for a later "Compare sellers"


async def test_booking_link_for_an_unknown_itinerary(state):
    out = await invoke_tool(fs.get_booking_link, state, itinerary_number=1)
    assert "don't have that itinerary anymore" in out


async def test_booking_link_when_resolution_fails(monkeypatch, state):
    async def nothing(itinerary, params):
        return None, [{"together": {}}]

    monkeypatch.setattr(fs, "_resolve_booking_link", nothing)
    state.itineraries = {1: flight(1)}
    state.search_params = {"currency": "INR"}
    out = await invoke_tool(fs.get_booking_link, state, itinerary_number=1)
    assert "Couldn't generate a booking link" in out


# --- get_reseller_options ------------------------------------------------------


def seller(name, price, logo=None, with_request=True):
    offer = {"book_with": name, "price": price}
    if with_request:
        offer["booking_request"] = {"url": f"https://g/{name}", "post_data": "x"}
    if logo:
        offer["airline_logos"] = [logo]
    return {"together": offer}


@pytest.fixture
def redirects(monkeypatch):
    seen = []

    async def fake(booking_request):
        seen.append(booking_request["url"])
        return None if "Broken" in booking_request["url"] else booking_request["url"].replace("g/", "vendor/")

    monkeypatch.setattr(fs, "_resolve_redirect", fake)
    return seen


async def test_resellers_are_cheapest_first_and_capped(redirects, serp, state):
    state.search_params = {"currency": "INR"}
    state.raw_booking_options = {
        1: [seller(f"S{i}", 1000 - i * 10) for i in range(10)] + [seller("NoPrice", None), seller("NoRequest", 1, with_request=False)]
    }
    out = await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    sellers = state.reseller_options[1]
    assert [s["price"] for s in sellers] == sorted(s["price"] for s in sellers)
    assert len(sellers) == fs._MAX_RESELLERS and len(redirects) == fs._MAX_RESELLERS  # only the cheapest few get a redirect POST
    assert serp.calls == []  # zero extra SerpAPI calls
    assert f"Found {fs._MAX_RESELLERS} seller(s) for option 1, cheapest is S9" in out and "910" not in out


async def test_resellers_carry_logos_and_skip_unresolvable_links(redirects, state):
    state.search_params = {"currency": "INR"}
    state.raw_booking_options = {1: [seller("Cleartrip", 900, logo="https://logo/ct.png"), seller("Broken", 800), seller("Airline", 950)]}
    await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    assert [(s["book_with"], s["logo"]) for s in state.reseller_options[1]] == [("Cleartrip", "https://logo/ct.png"), ("Airline", None)]
    assert state.reseller_options[1][0]["url"] == "https://vendor/Cleartrip"


async def test_resellers_assign_a_fresh_dict_each_call(redirects, state):
    # main.py detects "new results" by identity (`is not`), so this must never be mutated in place.
    state.search_params = {"currency": "INR"}
    state.raw_booking_options = {1: [seller("A", 1)], 2: [seller("B", 2)]}
    await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    first = state.reseller_options
    await invoke_tool(fs.get_reseller_options, state, itinerary_number=2)
    assert state.reseller_options is not first and list(state.reseller_options) == [2]


async def test_resellers_failure_messages(redirects, state):
    assert "don't have other sellers" in await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    state.raw_booking_options = {1: [seller("NoRequest", 1, with_request=False)]}
    assert "Couldn't find any sellers" in await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    state.raw_booking_options = {1: [seller("Broken", 1)]}
    assert "Couldn't resolve booking links" in await invoke_tool(fs.get_reseller_options, state, itinerary_number=1)
    assert state.reseller_options == {}


# --- card builders -------------------------------------------------------------


def test_card_prefers_the_live_booking_price_over_the_search_estimate():
    booking = {"url": "https://v", "book_with": "Airline", "price": 900}
    card = fs._itinerary_to_card(flight(1, price=1000), 3, booking, "INR")
    assert (card["price"], card["booking_url"], card["book_with"], card["index"]) == (900, "https://v", "Airline", 3)
    assert fs._itinerary_to_card(flight(1, price=1000), 1, None, "INR")["price"] == 1000  # fallback
    assert fs._itinerary_to_card(flight(1, price=1000), 1, {"url": "u", "book_with": "A", "price": None}, "INR")["price"] == 1000


def test_card_reads_first_departure_and_last_arrival_and_counts_stops():
    it = flight(1)
    it["flights"] = [
        {"airline": "A", "flight_number": "A1", "departure_airport": {"id": "BOM", "time": "t1"}, "arrival_airport": {"id": "DXB", "time": "t2"}},
        {"airline": "B", "flight_number": "B2", "departure_airport": {"id": "DXB", "time": "t3"}, "arrival_airport": {"id": "LHR", "time": "t4"}},
    ]
    card = fs._itinerary_to_card(it, 1, None, "INR")
    assert (card["departure_code"], card["arrival_code"], card["stops"], card["airline"]) == ("BOM", "LHR", 1, "A")
    assert (card["departure_time"], card["arrival_time"], card["duration_minutes"]) == ("t1", "t4", 130)


def test_card_survives_an_itinerary_with_no_legs():
    card = fs._itinerary_to_card({"price": 5}, 1, None, "INR")
    assert (card["airline"], card["departure_code"], card["stops"], card["price"]) == (None, None, 0, 5)


def test_build_flight_cards_are_ordered_and_use_the_search_currency(state):
    state.itineraries = {2: flight(2), 1: flight(1)}
    state.search_params = {"currency": "USD"}
    cards = fs.build_flight_cards(state)
    assert [c["index"] for c in cards] == [1, 2] and {c["currency"] for c in cards} == {"USD"}
    assert fs.build_flight_cards(fs.SessionState(user_id="u")) == []


def test_outbound_card_is_none_for_one_way_and_priced_from_the_cheapest_return(state):
    assert fs.build_outbound_card(state, []) is None
    state.outbound_itinerary = flight(1, airline="Air India")
    state.search_params = {"currency": "INR"}
    cards = [{"price": 3000}, {"price": 2400}, {"price": None}]
    card = fs.build_outbound_card(state, cards)
    assert (card["price"], card["airline"], card["booking_url"], card["book_with"]) == (2400, "Air India", None, None)
    assert fs.build_outbound_card(state, [{"price": None}])["price"] is None


def test_outbound_option_cards_keep_real_numbers_and_are_never_priced(state):
    state.outbound_options = {2: flight(2), 1: flight(1)}
    state.outbound_search_params = {"currency": "EUR"}
    cards = fs.build_outbound_option_cards(state)
    assert [c["index"] for c in cards] == [1, 2]
    assert all(c["price"] is None and c["booking_url"] is None and c["currency"] == "EUR" for c in cards)
    assert fs.build_outbound_option_cards(fs.SessionState(user_id="u")) == []


def test_currency_symbols():
    assert (fs._currency_symbol("inr"), fs._currency_symbol("USD")) == ("₹", "$")
    assert fs._currency_symbol("chf") == "CHF "  # unknown: code + space, so "CHF 100"
