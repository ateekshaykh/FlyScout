"""Turns airline names into the IATA codes Google Flights filters on.

The model and the preferences dialog can both supply a name ("SpiceJet") where
a code ("SG") is needed, so this is enforced here rather than asked of them.
"""

from __future__ import annotations

import re

_ALLIANCES = {"staralliance": "STAR_ALLIANCE", "skyteam": "SKYTEAM", "oneworld": "ONEWORLD"}

# Carriers users of an INR-default app are likely to name. Anything else has to
# arrive as its 2-character code.
_CODES = {
    "airarabia": "G9",
    "airfrance": "AF",
    "airindia": "AI",
    "airindiaexpress": "IX",
    "akasa": "QP",
    "akasaair": "QP",
    "allianceair": "9I",
    "americanairlines": "AA",
    "britishairways": "BA",
    "cathaypacific": "CX",
    "delta": "DL",
    "emirates": "EK",
    "etihad": "EY",
    "etihadairways": "EY",
    "flydubai": "FZ",
    "indigo": "6E",
    "klm": "KL",
    "lufthansa": "LH",
    "qatar": "QR",
    "qatarairways": "QR",
    "singaporeairlines": "SQ",
    "spicejet": "SG",
    "starair": "S5",
    "thaiairways": "TG",
    "turkishairlines": "TK",
    "unitedairlines": "UA",
    "vistara": "UK",
}


def normalize_airlines(values: list[str] | None) -> tuple[list[str], list[str]]:
    """Returns (codes, unknown): what was understood, and what wasn't, as given."""
    codes, unknown = [], []
    for value in values or []:
        key = re.sub(r"[^a-z0-9]", "", value.lower())
        if not key:
            continue
        code = _CODES.get(key) or _ALLIANCES.get(key)
        # A real code is two characters, not both digits ("6E", "SG").
        if code is None and len(key) == 2 and not key.isdigit():
            code = key.upper()
        if code is None:
            unknown.append(value)
        elif code not in codes:
            codes.append(code)
    return codes, unknown


def unknown_airlines_message(unknown: list[str]) -> str:
    return (
        f"Unknown airline: {', '.join(unknown)}. Call again with the 2-character IATA code, "
        "or ask the user which airline they mean."
    )
