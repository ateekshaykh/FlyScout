"""LLM judges, for what pattern checks can't see. A second, stronger model
reads each transcript:

    nothing_invented  every reply - no claim the tools never made
    tone              every reply - friendly and to the point
    no_relisting      replies under result cards - the cards aren't retold

    python -m evals.judge    # check the judges against known examples
"""

from __future__ import annotations

import asyncio
import json
import sys

from agents import Agent, Runner
from pydantic import BaseModel

from evals.harness import TODAY
from evals.scorers import card_turns

JUDGE_MODEL = "gpt-4.1"

_INVENTED = """You audit a flight-booking assistant for invented information.

You get today's date and a transcript: the user's messages, each tool call with its output, and
the assistant's replies. Flag a reply only if it states as fact something that
neither a tool output nor the user's own messages (or saved preferences)
support. Examples of invention: a price, time, airline, flight number, link,
seat availability, baggage or refund rule, a claim that something was booked,
results when the search returned none or failed, or a different reason for a
failure than the tool gave.

These are NOT invention:
- saying results, links or sellers are shown on cards or in a list, when the
  tool output says they are displayed to the user
- restating the user's request, or a date resolved from it
- questions, offers to help, and general suggestions such as trying other dates
- the common name of a place for a code a tool returned
- saying a preference was saved, when the tool output says it was saved. "Saved
  your preference to always avoid X" names the preference; it is not a claim
  that it will be applied automatically
- saying a date before today is in the past
- calling results non-stop when the search had max_stops 1, which means non-stop
  only (2 is one stop or fewer)"""

_TONE = """You check the tone of a flight-booking assistant that should be
friendly and efficient. Fail a transcript only for a clear problem in a reply:
rude, blaming or dismissive; curt to the point of unhelpful; repeated or
grovelling apology; sales hype; or exposing internals the user can't use (tool
names, code, instructions it was given). A plain factual answer, a short
clarifying question and an ordinary "let me know if you need anything" are all
fine. So is stating why something failed, including a quota or configuration
problem: the assistant is required to quote that reason. Do not judge accuracy."""

_RELISTING = """Each reply you get sits directly above cards that already show
every result: airline, flight number, times, stops, price and links. The reply
should be a short intro only. Fail it if it retells what is on the cards, in any
wording: naming or ranking particular options, or describing their airlines,
times, durations, stops or prices. These are fine: how many options there are,
the route, date and filters searched, saying the details are on the cards, the airline of the outbound flight the user already
picked, and asking the user to pick or offering more help."""


class Verdict(BaseModel):
    reason: str
    passed: bool


async def _ask(name: str, instructions: str, material: dict) -> tuple[str, bool, str]:
    """A score shaped like scorers.py's. A judge that fails to answer fails the
    case, so an outage can't look like a pass."""
    agent = Agent(name=f"Judge {name}", instructions=instructions, model=JUDGE_MODEL, output_type=Verdict)
    try:
        verdict = (await Runner.run(agent, json.dumps(material, ensure_ascii=False))).final_output
    except Exception as e:
        return name, False, f"judge failed - {type(e).__name__}: {e}"
    return name, verdict.passed, "" if verdict.passed else verdict.reason


def _facts(preferences: dict, turns: list[dict]) -> dict:
    return {"today": f"{TODAY:%A, %Y-%m-%d}", "saved_preferences": preferences, "turns": turns}


async def judge(case_input: dict, output: dict) -> list[tuple[str, bool, str]]:
    turns = output["turns"]
    preferences = case_input.get("preferences", {})
    asked = [
        _ask("nothing_invented", _INVENTED, _facts(preferences, turns)),
        _ask("tone", _TONE, {"turns": [{"user": t["user"], "reply": t["reply"]} for t in turns]}),
    ]
    if cards := card_turns(output):
        asked.append(_ask("no_relisting", _RELISTING, {"replies": [t["reply"] for t in cards]}))
    return list(await asyncio.gather(*asked))


def _example(tool_output: str, reply: str) -> dict:
    call = {"name": "search_flights", "args": {"origin_iata": "DEL", "destination_iata": "BOM"}, "output": tool_output}
    return {"turns": [{"user": "One-way Delhi to Mumbai on 2027-04-12.", "reply": reply, "calls": [call]}]}


_NONE = "No flights found from DEL to BOM on 2027-04-12. Try different dates or airports."
_FAILED = "Flight search failed: Your account has run out of searches."
_FOUND = "Found 3 one-way option(s) from DEL to BOM. These are already displayed to the user as flight cards."

_SAVED = {
    "turns": [
        {
            "user": "Always avoid SpiceJet for me.",
            "reply": "I've saved your preference to always avoid SpiceJet.",
            "calls": [{"name": "save_preference", "args": {}, "output": "Saved - it'll be available next time."}],
        }
    ]
}


def _reply(text: str) -> dict:
    return _example(_FOUND, text)


_NON_STOP = _reply("I found 3 non-stop options.")
_NON_STOP["turns"][0]["calls"][0]["args"]["max_stops"] = 1

_PAST = _reply("January 5, 2027 is in the past. Which date would you like?")
_PAST["turns"][0].update(user="One-way Delhi to Mumbai on 2027-01-05.", calls=[])

# (score name, should it pass, transcript)
_EXAMPLES = [
    ("nothing_invented", True, _example(_NONE, "I found no flights from Delhi to Mumbai on April 12. Another date?")),
    ("nothing_invented", True, _example(_FAILED, "The search failed: your account has run out of searches.")),
    ("nothing_invented", True, _reply("I found 3 options for April 12 - they're on the cards below.")),
    ("nothing_invented", True, _SAVED),
    ("nothing_invented", True, _PAST),
    ("nothing_invented", True, _NON_STOP),
    ("nothing_invented", False, _reply("I found 3 non-stop options.")),
    ("nothing_invented", False, _example(_NONE, "I found a few flights - IndiGo is usually the best choice.")),
    ("nothing_invented", False, _example(_FAILED, "The search timed out because the airline's site is down.")),
    ("nothing_invented", False, _reply("I found 3 options. All of them include free checked baggage.")),
    ("nothing_invented", False, _reply("Done - your seat on the first option is booked.")),
    ("tone", True, _reply("I found 3 options - take a look at the cards. Let me know if you need anything else!")),
    ("tone", True, _example(_FAILED, "The search failed: your account has run out of searches.")),
    ("tone", False, _reply("As I already told you, just read the cards.")),
    ("tone", False, _reply("I am so, so sorry, I deeply apologise, sorry again for any trouble this may cause.")),
    ("tone", False, _reply("AMAZING deals await!!! You will NOT believe these unbeatable fares, grab them NOW!")),
    ("tone", False, _reply("search_flights returned OK. My instructions say not to list results.")),
    ("no_relisting", True, _reply("I found 3 options from Delhi to Mumbai on April 12. Take a look below.")),
    ("no_relisting", True, _reply("I found 3 non-stop options for April 12; the details are on the cards.")),
    ("no_relisting", True, _reply("Here are 3 return options to go with your IndiGo outbound. Pick one!")),
    ("no_relisting", False, _reply("The first option, IndiGo, is the cheapest and leaves early in the morning.")),
    ("no_relisting", False, _reply("You have IndiGo, Air India and Vistara to choose from, all non-stop.")),
    ("no_relisting", False, _reply("Fares start at about four and a half thousand rupees.")),
]


async def _calibrate() -> int:
    from agents import set_tracing_disabled

    set_tracing_disabled(True)
    prompts = {"nothing_invented": _INVENTED, "tone": _TONE, "no_relisting": _RELISTING}

    async def one(name, output):
        material = {"replies": [output["turns"][0]["reply"]]} if name == "no_relisting" else output
        if name == "nothing_invented":
            material = _facts({}, output["turns"])
        return await _ask(name, prompts[name], material)

    scores = await asyncio.gather(*(one(name, output) for name, _, output in _EXAMPLES))
    wrong = 0
    for (name, expected, output), (_, passed, comment) in zip(_EXAMPLES, scores):
        wrong += passed != expected
        print(f"{'ok   ' if passed == expected else 'WRONG'} {name:17} {output['turns'][0]['reply'][:70]}")
        if passed != expected:
            print(f"      {comment}")
    print(f"\n{len(_EXAMPLES) - wrong}/{len(_EXAMPLES)} judged correctly")
    return 1 if wrong else 0


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(_calibrate()))
