from airport_lookup import AirportLookup, _normalize

ROW = {
    "iata": "jfk",
    "city_iata": "nyc",
    "airport_name": "John F Kennedy Intl",
    "city_name": "New York",
    "country_code_a2": "US",
    "country_name": "United States",
}


def test_normalize_collapses_whitespace_and_case():
    assert _normalize("  New   YORK ") == "new york"


def test_airport_candidate_uppercases_iata():
    c = AirportLookup._airport_candidate(ROW, "iata", 100.0)
    assert (c.code, c.level, c.match_type, c.score) == ("JFK", "airport", "iata", 100.0)


def test_airport_candidate_falls_back_to_city_iata():
    c = AirportLookup._airport_candidate({**ROW, "iata": None}, "airport_name", 100.0)
    assert c.code == "NYC"


def test_city_candidate_uses_city_level_code():
    c = AirportLookup._city_candidate([ROW], "city_name", 100.0)
    assert (c.code, c.level, c.name) == ("NYC", "city", "New York")
