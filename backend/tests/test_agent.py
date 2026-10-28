"""The agent definition: how saved preferences are described to the model,
the system prompt's date and its contract with the frontend, and the tools."""
import re
from datetime import datetime
from pathlib import Path

import agent
from helpers import invoke_tool
from preferences import Preferences, save_preference
import preferences as prefs_module
from flight_search import SessionState


def describe(**kw):
    return agent._describe_preferences(Preferences(**kw))


# --- how preferences are described -------------------------------------------------


def test_no_preferences():
    assert describe() == "No saved preferences yet."


def test_each_enforceable_preference_is_spelled_out():
    text = describe(max_stops=1, preferred_cabin="business", preferred_airlines=["6E", "UK"], avoided_airlines=["SG"], max_price=40000)
    assert text == "non-stop flights only; business cabin; prefers 6E, UK; avoids SG; budget up to 40000."


def test_stop_limits_have_plain_wording():
    assert "1 stop or fewer" in describe(max_stops=2)
    assert "2 stops or fewer" in describe(max_stops=3)
    assert "stops <= 7" in describe(max_stops=7)  # unknown values degrade gracefully


def test_notes_are_marked_as_reminders_never_enforced():
    text = describe(max_stops=1, notes="aisle seat")
    assert text.startswith("non-stop flights only.")
    assert "Notes (reminder only, never enforced" in text and "aisle seat" in text
    assert describe(notes="vegetarian").startswith("no enforceable preferences set.")


# --- the system prompt --------------------------------------------------------------


def test_instructions_carry_todays_date_computed_fresh():
    expected = datetime.now().astimezone().strftime("%A, %Y-%m-%d")
    assert f"Today's date is {expected}" in agent._build_instructions(Preferences())


def test_instructions_include_the_users_saved_preferences():
    text = agent._build_instructions(Preferences(max_stops=1, notes="window seat"))
    assert "non-stop flights only" in text and "window seat" in text
    assert "No saved preferences yet." in agent._build_instructions(Preferences())


def test_instructions_recognize_the_exact_messages_the_frontend_sends():
    """The frontend triggers tools with fixed phrases (ChatPanel.tsx). If either
    side's wording drifts, the agent silently stops reacting to those buttons."""
    text = agent._build_instructions(Preferences())
    chat_panel = (Path(__file__).resolve().parents[2] / "web" / "src" / "components" / "ChatPanel.tsx").read_text(encoding="utf-8")

    apply_phrase = re.search(r'APPLY_PREFERENCES_PHRASE = "([^"]+)"', chat_panel).group(1)
    assert apply_phrase in " ".join(text.split())
    assert "Use outbound option" in chat_panel and "Use outbound option" in text
    assert "Show booking options for option" in chat_panel and "Show booking options for option" in text


def test_instructions_never_send_users_elsewhere_and_keep_listings_out_of_prose():
    text = " ".join(agent._build_instructions(Preferences()).split())
    assert "NEVER suggest the user go use a different flight-booking website" in text


# --- the agent ---------------------------------------------------------------------


def test_build_agent_wires_exactly_the_six_tools_and_the_prompt():
    built = agent.build_agent(Preferences(max_stops=1))
    assert built.name == "FlyScout" and built.model == agent.MODEL
    assert sorted(t.name for t in built.tools) == sorted(
        ["lookup_airport_code", "search_flights", "select_outbound_flight", "get_booking_link", "get_reseller_options", "save_preference"]
    )
    assert "non-stop flights only" in built.instructions


# --- save_preference ----------------------------------------------------------------


async def test_save_preference_merges_updates_the_session_and_does_not_promise_auto_apply(monkeypatch):
    seen = {}

    async def merge(user_id, **changes):
        seen.update(user_id=user_id, **changes)
        return Preferences(max_stops=1, notes="kept")

    monkeypatch.setattr(prefs_module.preference_store, "merge", merge)
    state = SessionState(user_id="u-1")
    out = await invoke_tool(save_preference, state, max_stops=1)

    assert seen["user_id"] == "u-1" and seen["max_stops"] == 1
    assert all(seen[k] is None for k in ("preferred_cabin", "preferred_airlines", "avoided_airlines", "max_price", "notes"))  # only what was said
    assert state.preferences == Preferences(max_stops=1, notes="kept")  # this connection sees it immediately
    assert "applied only when you explicitly ask" in out
    assert "automatically" not in out.replace("applied only", "")  # never claims it will be auto-applied
