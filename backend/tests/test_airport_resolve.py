"""AirportLookup.resolve end to end: exact tiers, ambiguity, the semantic
fallback (with a stubbed embedding call and a real FAISS index), the startup
index-staleness guards, and the CSV loader."""
import numpy as np
import pytest

import airport_data
import airport_lookup as al
from airport_lookup import AirportLookup
from helpers import invoke_tool


def row(iata, city_iata, airport, city, cc, country):
    return {
        "iata": iata,
        "city_iata": city_iata,
        "airport_name": airport,
        "city_name": city,
        "country_code_a2": cc,
        "country_name": country,
    }


ROWS = [
    row("JFK", "NYC", "John F Kennedy International Airport", "New York", "US", "United States"),
    row("LGA", "NYC", "LaGuardia Airport", "New York", "US", "United States"),
    row("HND", "TYO", "Haneda Airport", "Tokyo", "JP", "Japan"),
    row("NRT", "TYO", "Narita International Airport", "Tokyo", "JP", "Japan"),
    row("SCL", "SCL", "Arturo Merino Benitez International Airport", "Santiago", "CL", "Chile"),
    row("STI", None, "Cibao International Airport", "Santiago", "DO", "Dominican Republic"),
    row("SFO", "SFO", "San Francisco International Airport", "San Francisco", "US", "United States"),
    row("CVN", None, "Clovis Municipal Airport", "Clovis, New Mexico", "US", "United States"),
]

CITY_NAMES = ["New York", "Tokyo", "Santiago", "San Francisco", "Clovis, New Mexico"]
AIRPORT_NAMES = [r["airport_name"] for r in ROWS]


def unit(i, n):
    v = np.zeros(n, dtype=np.float32)
    v[i] = 1.0
    return v


@pytest.fixture
def lookup(monkeypatch):
    lk = AirportLookup()
    lk._index_rows(ROWS)

    # One shared vector space for both indexes (like the real embeddings),
    # so a single stubbed query vector can be searched against either.
    dim = max(len(CITY_NAMES), len(AIRPORT_NAMES))
    lk._city_names = np.array(CITY_NAMES)
    lk._city_index = AirportLookup._build_index(np.stack([unit(i, dim) for i in range(len(CITY_NAMES))]))
    lk._airport_names = np.array(AIRPORT_NAMES)
    lk._airport_index = AirportLookup._build_index(np.stack([unit(i, dim) for i in range(len(AIRPORT_NAMES))]))
    lk._client = object()  # only has to be non-None; embedding is stubbed below

    # Fake "embeddings": a query vector in the same space as the index, so we
    # control exactly how close each query sits to each name.
    queries = {
        "tokio": {1: 0.95, 0: 0.2},  # city index: closest to "Tokyo"
        "san fran": {3: 0.9, 2: 0.3},  # ...to "San Francisco"
        "nonsense": {i: 1.0 for i in range(dim)},  # equally (un)close to everything
    }
    calls = []

    async def embed(text):
        calls.append(text)
        spec = queries[text]
        v = np.zeros(dim, dtype=np.float32)
        for i, w in spec.items():
            v[i] = w
        return v / np.linalg.norm(v)

    monkeypatch.setattr(lk, "_embed_query", embed)
    lk.embed_calls = calls
    return lk


def codes(candidates):
    return [c.code for c in candidates]


async def test_exact_airport_code_is_case_insensitive(lookup):
    result = await lookup.resolve("jfk")
    assert codes(result) == ["JFK"]
    assert (result[0].level, result[0].match_type, result[0].score) == ("airport", "iata", 100.0)


async def test_exact_city_code_returns_city_level_candidate(lookup):
    result = await lookup.resolve("NYC")
    assert codes(result) == ["NYC"]
    assert (result[0].level, result[0].match_type) == ("city", "city_iata")


async def test_city_name_collapses_multiple_airports_into_one_city(lookup):
    assert codes(await lookup.resolve("  Tokyo ")) == ["TYO"]  # HND + NRT, but one candidate


async def test_ambiguous_city_name_returns_every_country(lookup):
    result = await lookup.resolve("santiago")
    assert sorted(codes(result)) == ["SCL", "STI"]
    assert {c.country_code for c in result} == {"CL", "DO"}


async def test_city_without_metro_code_falls_back_to_airport_code(lookup):
    result = await lookup.resolve("santiago")
    sti = next(c for c in result if c.code == "STI")
    assert sti.level == "airport"


async def test_city_name_matches_part_before_the_comma(lookup):
    assert codes(await lookup.resolve("clovis")) == ["CVN"]


async def test_exact_airport_name(lookup):
    result = await lookup.resolve("laguardia airport")
    assert (codes(result), result[0].match_type) == (["LGA"], "airport_name")


async def test_empty_query_returns_nothing(lookup):
    assert await lookup.resolve("   ") == ()


async def test_semantic_fallback_fixes_a_typo(lookup):
    result = await lookup.resolve("tokio")
    assert codes(result) == ["TYO"]
    assert result[0].match_type == "semantic"
    assert 0 < result[0].score <= 100


async def test_semantic_fallback_colloquial_name(lookup):
    assert codes(await lookup.resolve("san fran")) == ["SFO"]


async def test_semantic_refuses_to_guess_below_the_similarity_floor(lookup):
    assert await lookup.resolve("nonsense") == ()


async def test_results_are_cached_so_embeddings_are_called_once(lookup):
    await lookup.resolve("tokio")
    await lookup.resolve("TOKIO")  # normalized to the same key
    assert lookup.embed_calls == ["tokio"]


async def test_exact_matches_never_call_the_embedding_api(lookup):
    for q in ("JFK", "NYC", "new york", "laguardia airport"):
        await lookup.resolve(q)
    assert lookup.embed_calls == []


# --- the lookup_airport_code tool's wording -----------------------------------


async def test_tool_single_match_line(lookup, monkeypatch):
    monkeypatch.setattr(al, "airport_lookup", lookup)
    out = await invoke_tool(al.lookup_airport_code, None, place="jfk")
    assert out.startswith("JFK - John F Kennedy International Airport, New York, United States")
    assert "airport-level match, iata" in out


async def test_tool_ambiguous_asks_the_model_to_clarify(lookup, monkeypatch):
    monkeypatch.setattr(al, "airport_lookup", lookup)
    out = await invoke_tool(al.lookup_airport_code, None, place="santiago")
    assert "ambiguous - 2 matches" in out
    assert "SCL" in out and "STI" in out and "Chile" in out and "Dominican Republic" in out


async def test_tool_no_match(lookup, monkeypatch):
    monkeypatch.setattr(al, "airport_lookup", lookup)
    out = await invoke_tool(al.lookup_airport_code, None, place="nonsense")
    assert out.startswith("No airport or city found matching 'nonsense'")


# --- startup guards on the generated index ------------------------------------


def _write_index(path, *, model=al.EMBEDDING_MODEL, fingerprint=None):
    data = {
        "model": np.array(model),
        "city_names": np.array(["x"]),
        "city_vectors": np.ones((1, 4), dtype=np.float32) / 2,
        "airport_names": np.array(["y"]),
        "airport_vectors": np.ones((1, 4), dtype=np.float32) / 2,
    }
    if fingerprint is not None:
        data["source_fingerprint"] = np.array(fingerprint)
    np.savez(path, **data)
    return path


def test_load_refuses_an_index_built_with_another_embedding_model(tmp_path):
    index = _write_index(tmp_path / "idx.npz", model="some-other-model")
    with pytest.raises(RuntimeError, match="built with embedding model"):
        AirportLookup().load(index)


def test_load_refuses_a_stale_index(tmp_path):
    index = _write_index(tmp_path / "idx.npz", fingerprint="not-the-real-fingerprint")
    with pytest.raises(RuntimeError, match="out of date"):
        AirportLookup().load(index)


def test_load_accepts_an_index_matching_the_csv(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    fingerprint = airport_data.names_fingerprint(airport_data.load_airport_rows())
    index = _write_index(tmp_path / "idx.npz", fingerprint=fingerprint)
    lk = AirportLookup()
    lk.load(index)  # real airports.csv + a tiny matching index
    assert "JFK" in lk._by_iata


# --- airport_data -------------------------------------------------------------


def test_fingerprint_changes_when_a_name_changes():
    rows = [{"city_name": "Paris", "airport_name": "Orly"}]
    renamed = [{"city_name": "Paris", "airport_name": "Orly Sud"}]
    assert airport_data.names_fingerprint(rows) == airport_data.names_fingerprint(list(rows))
    assert airport_data.names_fingerprint(rows) != airport_data.names_fingerprint(renamed)


def test_csv_loader_maps_columns_and_blanks_to_none(tmp_path):
    header = "AirportName,IATA,ICAO,TimeZone,City_Name,City_IATA,UTC_Offset_Hours,UTC_Offset_Seconds,Country_CodeA2,Country_CodeA3,Country_Name,GeoPointLat,GeoPointLong"
    csv_file = tmp_path / "a.csv"
    csv_file.write_text(f"{header}\nTest Airport, TST ,KTST,UTC,Testville,,5.5,19800,TT,TTT,Testland,10.5,20.25\n", encoding="utf-8")
    [loaded] = airport_data.load_airport_rows(csv_file)
    assert loaded["iata"] == "TST"  # stripped
    assert loaded["city_iata"] is None  # blank -> None, not ""
    assert loaded["utc_offset_hours"] == 5.5 and loaded["geo_point_lat"] == 10.5  # numeric columns parsed
    assert loaded["country_name"] == "Testland"


def test_real_csv_has_the_airports_the_app_depends_on():
    lk = AirportLookup()
    lk._index_rows(airport_data.load_airport_rows())
    assert {"JFK", "BOM", "DEL", "LHR"} <= set(lk._by_iata)
    assert "NYC" in lk._by_city_iata
