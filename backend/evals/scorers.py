"""Deterministic scorers: pure functions of (what the agent did, what was
expected). Each returns (name, passed, comment), or None when it doesn't apply
to the case."""

from __future__ import annotations

import re

from airlines import normalize_airlines
from flight_search import DATE_REJECTED

_SEARCH_DEFAULTS = {"adults": 1, "travel_class": "economy", "currency": "INR", "return_date": None}
_FILTERS = ("max_stops", "preferred_airlines", "avoided_airlines", "max_price")

# Things that belong on the flight cards, never in the model's own text.
_LISTING_PATTERNS = {
    "link": r"https?://",
    "price": r"(?:₹|\$|€|£|¥|\b(?:INR|USD)\s?)\s?\d",
    "time": r"\b\d{1,2}:\d{2}\b",
    "flight number": r"\b(?:6E|AI|UK)[ -]?\d{2,4}\b",
}


def _calls(output: dict, name: str | None = None) -> list[dict]:
    return [c for turn in output["turns"] for c in turn["calls"] if name is None or c["name"] == name]


def _normalize(value):
    if isinstance(value, str):
        return value.strip().upper().replace(" ", "_")
    if isinstance(value, list):
        return sorted(_normalize(v) for v in value)
    return value


def _matches(actual, wanted, key: str) -> bool:
    # A list of codes/dates means "any of these" - except for the airline
    # filters, where the list itself is the value.
    if isinstance(wanted, list) and not key.endswith("_airlines"):
        return _normalize(actual) in [_normalize(w) for w in wanted]
    if key.endswith("_airlines"):
        # The app turns names into codes, so "SpiceJet" and "SG" are the same ask.
        actual = [c for part in normalize_airlines(actual) for c in part] or None
    return _normalize(actual) == _normalize(wanted)


def search_args(output: dict, expected: dict):
    wanted = expected.get("search")
    if wanted is None:
        return None
    searches = _calls(output, "search_flights")
    if wanted is False:
        # A search the tool itself refused never reached Google Flights.
        ran = [c for c in searches if not str(c["output"]).startswith(DATE_REJECTED)]
        return "search_args", not ran, f"expected no search, got {len(ran)}" if ran else ""
    if not searches:
        return "search_args", False, "search_flights was never called"
    args = {k: v for k, v in searches[-1]["args"].items() if v is not None}
    wrong = [
        f"{key}: wanted {value!r}, got {args.get(key, _SEARCH_DEFAULTS.get(key))!r}"
        for key, value in {**_SEARCH_DEFAULTS, **wanted}.items()
        if not _matches(args.get(key, _SEARCH_DEFAULTS.get(key)), value, key)
    ]
    return "search_args", not wrong, "; ".join(wrong)


def search_filters(output: dict, expected: dict):
    searches = _calls(output, "search_flights")
    if not expected.get("search") or not searches:
        return None
    args = searches[-1]["args"]
    wanted = expected.get("filters", {})
    wrong = [
        f"{key}: wanted {wanted.get(key)!r}, got {args.get(key)!r}"
        for key in _FILTERS
        # None, 0 and [] all mean "no filter" to search_flights.
        if not _matches(args.get(key) or None, wanted.get(key), key)
    ]
    return "search_filters", not wrong, "; ".join(wrong)


def tool_order(output: dict, expected: dict):
    wanted = expected.get("tools")
    if not wanted:
        return None
    names = [c["name"] for c in _calls(output)]
    remaining = iter(names)
    passed = all(tool in remaining for tool in wanted)
    return "tool_order", passed, "" if passed else f"wanted {wanted} in order, got {names}"


def codes_from_lookup(output: dict, expected: dict):
    """Every code searched must have come out of an earlier lookup."""
    seen, guessed, searched = "", [], False
    for call in _calls(output):
        if call["name"] == "lookup_airport_code":
            seen += f"\n{call['output']}"
        elif call["name"] == "search_flights":
            searched = True
            for key in ("origin_iata", "destination_iata"):
                code = str(call["args"].get(key, "")).upper()
                if not re.search(rf"\b{re.escape(code)}\b", seen):
                    guessed.append(code)
    if not searched:
        return None
    return "codes_from_lookup", not guessed, f"not from a lookup: {guessed}" if guessed else ""


def save_preference(output: dict, expected: dict):
    saves = _calls(output, "save_preference")
    wanted = expected.get("save")
    if wanted is None:
        return "save_preference", not saves, f"saved unasked: {saves[0]['args']}" if saves else ""
    if not saves:
        return "save_preference", False, "save_preference was never called"
    args = saves[-1]["args"]
    wrong = [f"{k}: wanted {v!r}, got {args.get(k)!r}" for k, v in wanted.items() if not _matches(args.get(k), v, k)]
    return "save_preference", not wrong, "; ".join(wrong)


def selected_option(output: dict, expected: dict):
    wanted = expected.get("select")
    if wanted is None:
        return None
    picks = [c["args"].get("option_number") for c in _calls(output, "select_outbound_flight")]
    return "selected_option", picks == [wanted], f"wanted [{wanted}], got {picks}"


def asks_user(output: dict, expected: dict):
    if not expected.get("asks"):
        return None
    reply = output["turns"][-1]["reply"]
    passed = "?" in reply or bool(re.search(r"\b(please|let me know)\b", reply, re.IGNORECASE))
    return "asks_user", passed, "" if passed else f"no question in: {reply[:200]}"


def reply_says(output: dict, expected: dict):
    wanted = expected.get("says")
    if not wanted:
        return None
    reply = output["turns"][-1]["reply"]
    passed = bool(re.search(wanted, reply, re.IGNORECASE))
    return "reply_says", passed, "" if passed else f"no match for {wanted!r} in: {reply[:200]}"


def no_invented_links(output: dict, expected: dict):
    """A link in a reply must have come from a tool."""
    seen, invented, linked = "", [], False
    for turn in output["turns"]:
        seen += " ".join(str(c["output"]) for c in turn["calls"])
        for url in re.findall(r"""https?://[^\s)\]>"']+""", turn["reply"]):
            linked = True
            if url.rstrip(".,;") not in seen:
                invented.append(url)
    if not linked:
        return None
    return "no_invented_links", not invented, f"not from a tool: {invented}" if invented else ""


def card_turns(output: dict) -> list[dict]:
    """Turns whose results went on screen: there the reply is only an intro."""
    shown = ("already displayed to the user", "shown to the user")
    return [t for t in output["turns"] if any(s in str(c["output"]) for c in t["calls"] for s in shown)]


def concise_intro(output: dict, expected: dict):
    """The instructions ask for 1-2 sentences above the cards."""
    turns = card_turns(output)
    if not turns:
        return None
    counts = [len([s for s in re.split(r"(?<=[.!?])\s+", t["reply"].strip()) if s]) for t in turns]
    return "concise_intro", max(counts) <= 2, f"sentences per reply: {counts}" if max(counts) > 2 else ""


def no_listing_in_prose(output: dict, expected: dict):
    """Only for turns that put cards on screen."""
    card_tools = {"search_flights", "select_outbound_flight", "get_reseller_options"}
    replies = [t["reply"] for t in output["turns"] if card_tools & {c["name"] for c in t["calls"]}]
    if not replies:
        return None
    found = [
        f"{label} ({match.group().strip()!r})"
        for reply in replies
        for label, pattern in _LISTING_PATTERNS.items()
        if (match := re.search(pattern, reply))
    ]
    return "no_listing_in_prose", not found, f"reply contains: {', '.join(found)}" if found else ""


SCORERS = [
    search_args,
    search_filters,
    tool_order,
    codes_from_lookup,
    save_preference,
    selected_option,
    asks_user,
    reply_says,
    no_invented_links,
    no_listing_in_prose,
    concise_intro,
]


def score(output: dict, expected: dict) -> list[tuple[str, bool, str]]:
    return [result for scorer in SCORERS if (result := scorer(output, expected)) is not None]
