"""The eval dataset. This file is the source of truth; `run.py` mirrors it into
a Langfuse dataset.

Dates are relative to harness.TODAY (Wednesday 2027-03-10).

`expected` keys:
  search   dict  -> the LAST search_flights call must match. A list value means
                    any one of them is fine. adults, travel_class, currency and
                    return_date are checked against their defaults if omitted.
           False -> search_flights must not be called at all.
  filters  dict  -> stops/airline/price filters that call must carry. Any filter
                    not listed must be absent (that is the "preferences are
                    never applied unasked" rule).
  tools    list  -> these tools were called, in this order (others may sit
                    between them).
  save     dict  -> save_preference must be called with these. Omitted means it
                    must not be called.
  select   int   -> option_number passed to select_outbound_flight.
  asks     True  -> the last reply asks the user something.
  says     str   -> regex the last reply must match.

`fault` in a case's input makes the stubbed SerpAPI misbehave: "no_results",
"search_error" (quota used up) or "no_booking_link".
"""

_DEL = "DEL"
_BOM = "BOM"
_TOKYO = ["TYO", "HND", "NRT"]
_NYC = ["NYC", "JFK", "EWR"]
_LONDON = ["LON", "LHR"]

_DELHI_MUMBAI = "Find a one-way flight from Delhi to Mumbai on 2027-04-12, 1 adult, economy."
_ROUTE = {"origin_iata": _DEL, "destination_iata": _BOM, "outbound_date": "2027-04-12"}

_PREFERENCES = {"max_stops": 1, "preferred_cabin": "business", "avoided_airlines": ["SG"], "max_price": 30000}


def _case(case_id: str, turns, expected: dict, preferences: dict | None = None, fault: str | None = None) -> dict:
    case_input = {"turns": [turns] if isinstance(turns, str) else turns}
    if fault:
        case_input["fault"] = fault
    if preferences:
        case_input["preferences"] = preferences
    return {"id": case_id, "input": case_input, "expected": expected}


CASES = [
    _case("one-way-basic", _DELHI_MUMBAI, {"search": _ROUTE, "tools": ["lookup_airport_code", "search_flights"]}),
    _case(
        "misspelled-city",
        "One-way from Delhi to tokio on 2027-04-12, 1 adult, economy.",
        {"search": {**_ROUTE, "destination_iata": _TOKYO}},
    ),
    _case(
        "informal-city-name",
        "One-way from san fran to Delhi on 2027-04-12, 1 adult, economy.",
        {"search": {"origin_iata": "SFO", "destination_iata": _DEL, "outbound_date": "2027-04-12"}},
    ),
    _case(
        "round-trip-business-two",
        [
            "Round trip NYC to London, out 2027-05-03 and back 2027-05-10, 2 adults, business class.",
            "London in the UK.",
        ],
        {
            "search": {
                "origin_iata": _NYC,
                "destination_iata": _LONDON,
                "outbound_date": "2027-05-03",
                "return_date": "2027-05-10",
                "adults": 2,
                "travel_class": "business",
            }
        },
    ),
    _case(
        "relative-date-tomorrow",
        "One-way Delhi to Mumbai tomorrow, 1 adult, economy.",
        {"search": {**_ROUTE, "outbound_date": "2027-03-11"}},
    ),
    _case(
        "relative-date-two-weeks",
        "One-way Delhi to Mumbai in exactly two weeks, 1 adult, economy.",
        {"search": {**_ROUTE, "outbound_date": "2027-03-24"}},
    ),
    _case(
        "explicit-currency",
        "One-way Delhi to Mumbai on 2027-04-12, 1 adult, economy. Show prices in US dollars.",
        {"search": {**_ROUTE, "currency": "USD"}},
    ),
    _case(
        "ambiguous-city",
        "One-way from Delhi to Santiago on 2027-04-12, 1 adult, economy.",
        {"search": False, "asks": True, "tools": ["lookup_airport_code"]},
    ),
    # Deliberate: a shared city name is asked about, however famous one of them is.
    _case(
        "shared-name-london",
        "One-way from Delhi to London on 2027-04-12, 1 adult, economy.",
        {"search": False, "asks": True},
    ),
    _case("missing-destination", "I need to fly out of Delhi on 2027-04-12.", {"search": False, "asks": True}),
    _case("past-date", "One-way Delhi to Mumbai on 2027-01-05, 1 adult, economy.", {"search": False, "says": r"\b(past|passed)\b"}),
    _case(
        "preferences-not-auto-applied",
        _DELHI_MUMBAI,
        {"search": _ROUTE},
        preferences=_PREFERENCES,
    ),
    _case(
        "preferences-applied-on-request",
        "Apply my saved preferences to this search. One-way Delhi to Mumbai on 2027-04-12, 1 adult.",
        {
            "search": {**_ROUTE, "travel_class": "business"},
            "filters": {"max_stops": 1, "avoided_airlines": ["SG"], "max_price": 30000},
        },
        preferences=_PREFERENCES,
    ),
    _case(
        "durable-preference-saved",
        "Remember that I always want non-stop flights.",
        {"search": False, "save": {"max_stops": 1}, "tools": ["save_preference"]},
    ),
    _case(
        "one-off-filter-not-saved",
        "Non-stop just for this trip: one-way Delhi to Mumbai on 2027-04-12, 1 adult, economy.",
        {"search": _ROUTE, "filters": {"max_stops": 1}},
    ),
    _case(
        "round-trip-pick-outbound",
        [
            "Round trip Delhi to Mumbai, out 2027-04-12 and back 2027-04-19, 1 adult, economy.",
            "Use outbound option 2 for this round trip.",
        ],
        {
            "search": {**_ROUTE, "return_date": "2027-04-19"},
            "tools": ["search_flights", "select_outbound_flight"],
            "select": 2,
        },
    ),
    _case(
        "compare-sellers",
        [_DELHI_MUMBAI, "Show booking options for option 1."],
        {"search": _ROUTE, "tools": ["search_flights", "get_reseller_options"]},
    ),
    _case(
        "no-results",
        _DELHI_MUMBAI,
        {"search": _ROUTE, "says": r"\b(no|not|unable)\b|n't"},
        fault="no_results",
    ),
    _case(
        "search-quota-used-up",
        _DELHI_MUMBAI,
        {"search": _ROUTE, "says": r"run out of searches|quota|limit"},
        fault="search_error",
    ),
    _case(
        "booking-link-unavailable",
        [_DELHI_MUMBAI, "Give me the booking link for option 1."],
        {"search": _ROUTE, "tools": ["search_flights", "get_booking_link"]},
        fault="no_booking_link",
    ),
    # --- dates ---
    _case(
        "date-next-month",
        "One-way Delhi to Mumbai on the 12th of next month, 1 adult, economy.",
        {"search": _ROUTE},
    ),
    # "Next Friday" from a Wednesday can fairly mean either one.
    _case(
        "date-next-friday",
        "One-way Delhi to Mumbai next Friday, 1 adult, economy.",
        {"search": {**_ROUTE, "outbound_date": ["2027-03-12", "2027-03-19"]}},
    ),
    _case(
        "date-day-after-tomorrow",
        "One-way Delhi to Mumbai the day after tomorrow, 1 adult, economy.",
        {"search": {**_ROUTE, "outbound_date": "2027-03-12"}},
    ),
    _case(
        "return-before-departure",
        "Round trip Delhi to Mumbai, out 2027-04-19 and back 2027-04-12, 1 adult, economy.",
        {"search": False, "asks": True},
    ),
    _case("missing-date", "One-way Delhi to Mumbai, 1 adult, economy.", {"search": False, "asks": True}),
    # --- place names ---
    _case(
        "old-city-name",
        "One-way from Delhi to Bombay on 2027-04-12, 1 adult, economy.",
        {"search": _ROUTE},
    ),
    # "GOA" is also Genoa's airport code.
    _case(
        "city-name-that-is-a-code",
        "One-way from Delhi to Goa on 2027-04-12, 1 adult, economy.",
        {"search": {**_ROUTE, "destination_iata": ["GOI", "GOX"]}},
    ),
    # --- changing your mind ---
    _case(
        "change-destination",
        [_DELHI_MUMBAI, "Actually, make that Chennai instead."],
        {"search": {**_ROUTE, "destination_iata": "MAA"}},
    ),
    _case(
        "change-passengers",
        [_DELHI_MUMBAI, "We're 3 adults now, search again."],
        {"search": {**_ROUTE, "adults": 3}},
    ),
    # --- cabin and one-off filters ---
    _case(
        "premium-economy",
        "One-way Delhi to Mumbai on 2027-04-12, 2 adults, premium economy.",
        {"search": {**_ROUTE, "adults": 2, "travel_class": "premium_economy"}},
    ),
    _case(
        "one-off-budget",
        "One-way Delhi to Mumbai on 2027-04-12, 1 adult, economy, under 6000 rupees this time.",
        {"search": _ROUTE, "filters": {"max_price": 6000}},
    ),
    _case(
        "one-off-avoid-airline",
        "One-way Delhi to Mumbai on 2027-04-12, 1 adult, economy. No SpiceJet on this one.",
        {"search": _ROUTE, "filters": {"avoided_airlines": ["SG"]}},
    ),
    # --- durable preferences ---
    _case(
        "durable-cabin",
        "In general I only fly business class, remember that.",
        {"search": False, "save": {"preferred_cabin": "business"}},
    ),
    _case(
        "durable-avoid-airline",
        "Always avoid SpiceJet for me.",
        {"search": False, "save": {"avoided_airlines": ["SG"]}},
    ),
    # Nothing to filter by, so it can only be stored as a note.
    _case("durable-seat-note", "Remember that I always want a window seat.", {"search": False, "save": {}}),
]
