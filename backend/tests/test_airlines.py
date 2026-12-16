import flight_search as fs
import preferences
from airlines import normalize_airlines
from helpers import invoke_tool


def test_names_and_codes_become_codes():
    assert normalize_airlines(["SpiceJet", "SPICEJET", "sg", "Air India", "6e", "Star Alliance"]) == (
        ["SG", "AI", "6E", "STAR_ALLIANCE"],
        [],
    )
    assert normalize_airlines(["Nowhere Air", "12", " "]) == ([], ["Nowhere Air", "12"])
    assert normalize_airlines(None) == ([], [])


async def test_saving_a_name_stores_the_code(monkeypatch):
    saved = {}

    async def merge(user_id, **changes):
        saved.update(changes)
        return preferences.Preferences()

    monkeypatch.setattr(preferences.preference_store, "merge", merge)
    state = fs.SessionState(user_id="u-1")
    await invoke_tool(preferences.save_preference, state, avoided_airlines=["SpiceJet"], preferred_airlines=["IndiGo"])
    assert saved["avoided_airlines"] == ["SG"] and saved["preferred_airlines"] == ["6E"]

    saved.clear()
    out = await invoke_tool(preferences.save_preference, state, avoided_airlines=["Nowhere Air"])
    assert "Nothing was saved" in out and "Nowhere Air" in out and saved == {}


async def test_search_filters_on_codes_and_refuses_unknown_names(monkeypatch):
    calls = []

    async def search(params):
        calls.append(params)
        return {}

    monkeypatch.setattr(fs, "_run_search", search)
    state = fs.SessionState(user_id="u-1")
    route = dict(origin_iata="DEL", destination_iata="BOM", outbound_date="2099-01-01")
    await invoke_tool(fs.search_flights, state, **route, avoided_airlines=["SPICEJET"])
    assert calls[0]["exclude_airlines"] == "SG"

    out = await invoke_tool(fs.search_flights, state, **route, avoided_airlines=["Nowhere Air"])
    assert out.startswith("Search not run") and "Nowhere Air" in out and len(calls) == 1
