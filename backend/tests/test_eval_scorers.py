"""The eval scorers decide whether a prompt change broke something, so they're
pinned here - offline, on hand-built agent runs."""
from evals import scorers


def run(*calls, reply="Here are your options."):
    return {"turns": [{"user": "u", "reply": reply, "calls": list(calls)}]}


def call(name, output="", **args):
    return {"name": name, "args": args, "output": output}


def lookup(code):
    return call("lookup_airport_code", output=f"{code} - Somewhere", place="x")


SEARCH = call("search_flights", origin_iata="DEL", destination_iata="BOM", outbound_date="2027-04-12")
EXPECTED = {"search": {"origin_iata": "DEL", "destination_iata": ["BOM"], "outbound_date": "2027-04-12"}}


def results(output, expected):
    return {name: passed for name, passed, _ in scorers.score(output, expected)}


def test_a_correct_run_passes_everything():
    assert all(results(run(lookup("DEL"), lookup("BOM"), SEARCH), EXPECTED).values())


def test_unwanted_return_date_and_unasked_filter_fail():
    search = call("search_flights", **{**SEARCH["args"], "return_date": "2027-04-19", "max_stops": 1})
    got = results(run(lookup("DEL"), lookup("BOM"), search), EXPECTED)
    assert got["search_args"] is False
    assert got["search_filters"] is False


def test_airline_filters_compare_as_a_whole_list():
    search = call("search_flights", **{**SEARCH["args"], "avoided_airlines": ["sg", "AI"]})
    assert results(run(search), {**EXPECTED, "filters": {"avoided_airlines": ["SG"]}})["search_filters"] is False
    assert results(run(search), {**EXPECTED, "filters": {"avoided_airlines": ["AI", "SG"]}})["search_filters"] is True


def test_a_code_that_no_lookup_returned_fails():
    assert results(run(lookup("DEL"), SEARCH), EXPECTED)["codes_from_lookup"] is False


def test_searching_when_no_search_was_expected_fails():
    assert results(run(SEARCH), {"search": False})["search_args"] is False


def test_saving_is_only_allowed_when_expected():
    saved = run(call("save_preference", max_stops=1))
    assert results(saved, {})["save_preference"] is False
    assert results(saved, {"save": {"max_stops": 1}})["save_preference"] is True
    assert results(run(), {"save": {"max_stops": 1}})["save_preference"] is False


def test_tool_order_allows_extra_calls_but_not_reordering():
    output = run(lookup("DEL"), SEARCH)
    assert results(output, {"tools": ["search_flights"]})["tool_order"] is True
    assert results(output, {"tools": ["search_flights", "lookup_airport_code"]})["tool_order"] is False


def test_prices_times_and_links_in_prose_fail():
    for reply in ("From ₹4750.", "Departs 06:15.", "See https://example.com", "Take 6E 101."):
        assert results(run(SEARCH, reply=reply), {})["no_listing_in_prose"] is False, reply
    assert results(run(SEARCH, reply="Found 3 options for April 12, 2027."), {})["no_listing_in_prose"] is True


def test_selected_option_and_clarifying_question():
    picked = run(call("select_outbound_flight", option_number=2))
    assert results(picked, {"select": 2})["selected_option"] is True
    assert results(picked, {"select": 1})["selected_option"] is False
    assert results(run(reply="Which Santiago?"), {"asks": True})["asks_user"] is True
    assert results(run(reply="Done."), {"asks": True})["asks_user"] is False


def test_an_expected_search_that_never_happened_fails():
    assert results(run(), EXPECTED)["search_args"] is False


def test_a_search_the_tool_refused_counts_as_no_search():
    refused = call("search_flights", output="Search not run: the departure date is in the past")
    output = run(refused, reply="That date has passed.")
    got = results(output, {"search": False, "says": r"\b(past|passed)\b"})
    assert got["search_args"] is True and got["reply_says"] is True
    assert results(run(reply="Here you go."), {"says": "past"})["reply_says"] is False


def test_a_link_no_tool_returned_fails():
    tool = call("get_booking_link", output="Booking link for option 1:\nhttps://vendor.example/a")
    assert results(run(tool, reply="[Book](https://vendor.example/a)."), {})["no_invented_links"] is True
    assert results(run(tool, reply="Book at https://made.up/b"), {})["no_invented_links"] is False
    assert "no_invented_links" not in results(run(tool, reply="No link."), {})


def test_an_intro_above_cards_is_at_most_two_sentences():
    shown = call("search_flights", output="These are already displayed to the user as flight cards")
    two = "Found 3 options for April 12, 2027. Take a look!"
    assert results(run(shown, reply=two), {})["concise_intro"] is True
    assert results(run(shown, reply=two + " Need anything else?"), {})["concise_intro"] is False
    # No cards on screen (a failed search, say): the reply may need to explain.
    assert "concise_intro" not in results(run(call("search_flights", output="failed"), reply="A. B. C."), {})
