"""
Durable travel preferences ("I only like non-stop flights", "avoid
SpiceJet") - backed by Postgres (see the `user_preferences` table in
schema.sql), one row per user.

UNLIKE chats.py's chat history, this IS meant to be read back into the
agent's own context on every connection - see main.py, which loads it once
per WebSocket connection and both interpolates it into the Agent's
instructions (agent.py) and hands it to SessionState for search_flights to
actually enforce. That's safe here in a way it categorically isn't for past
flight results: a preference like "prefers non-stop" doesn't go stale the
way a price or a booking token does.

Split into two honest categories, following what SerpAPI's google_flights
engine actually supports (verified against its docs - see flight_search.py):
- ENFORCEABLE: max_stops, preferred_cabin, preferred/avoided airlines,
  max_price all map to real search parameters search_flights sends.
- notes: everything else (seat type, meal preference, ...) has NO
  representation in Google Flights' search API at all - that's chosen on
  the vendor's own site during checkout (the airline itself, or whichever
  other real seller the user picks - see flight_search.py's module
  docstring), the same boundary get_booking_link and get_reseller_options
  already respect. Stored as a plain reminder for the model to mention at
  the right moment, never used to filter anything.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import asyncpg
from agents import RunContextWrapper, function_tool

from airlines import normalize_airlines, unknown_airlines_message
from flight_search import SessionState


@dataclass(frozen=True)
class Preferences:
    max_stops: int | None = None
    preferred_cabin: str | None = None
    preferred_airlines: list[str] = field(default_factory=list)
    avoided_airlines: list[str] = field(default_factory=list)
    max_price: int | None = None
    notes: str | None = None

    def is_empty(self) -> bool:
        return not any(
            [self.max_stops, self.preferred_cabin, self.preferred_airlines, self.avoided_airlines, self.max_price, self.notes]
        )


_COLUMNS = ("max_stops", "preferred_cabin", "preferred_airlines", "avoided_airlines", "max_price", "notes")


class PreferenceStore:
    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None

    async def connect(self, dsn: str | None = None) -> None:
        self._pool = await asyncpg.create_pool(dsn or os.environ["DATABASE_URL"])

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def get(self, user_id: str) -> Preferences:
        """Never returns None - an all-empty Preferences() when there's no
        row yet, so every caller can use the result directly without a
        null-check (same reasoning as chats.py's list_chats defaulting to
        an empty list rather than None)."""
        assert self._pool is not None, "call connect() before get()"
        row = await self._pool.fetchrow("SELECT * FROM user_preferences WHERE user_id = $1", user_id)
        if row is None:
            return Preferences()
        return Preferences(
            max_stops=row["max_stops"],
            preferred_cabin=row["preferred_cabin"],
            preferred_airlines=list(row["preferred_airlines"]),
            avoided_airlines=list(row["avoided_airlines"]),
            max_price=row["max_price"],
            notes=row["notes"],
        )

    async def set_fields(self, user_id: str, **fields) -> Preferences:
        """Upserts EXACTLY the columns passed in `fields` - no skipping,
        no merging. Two different callers get two different semantics on
        top of this one primitive (see module docstring / the plan this
        was built from):
        - The settings-dialog PUT route always passes all 6 fields, so
          this is effectively a full replace (a blank field genuinely
          clears that preference).
        - save_preference (below) reads current values first and merges
          in only what the model actually passed, THEN calls this with
          the merged result - so a conversational mention of one
          preference never wipes out previously saved ones.
        """
        assert self._pool is not None, "call connect() before set_fields()"
        unknown = set(fields) - set(_COLUMNS)
        if unknown:
            raise ValueError(f"Unknown preference field(s): {sorted(unknown)}")

        columns = list(fields.keys())
        # $1 is always user_id; values start at $2. Built dynamically but
        # ONLY from the whitelisted _COLUMNS names above (checked just
        # above), never from raw user input, so this can't be injected.
        insert_cols = ", ".join(columns)
        insert_placeholders = ", ".join(f"${i + 2}" for i in range(len(columns)))
        update_assignments = ", ".join(f"{c} = ${i + 2}" for i, c in enumerate(columns))
        row = await self._pool.fetchrow(
            f"""
            INSERT INTO user_preferences (user_id, {insert_cols})
            VALUES ($1, {insert_placeholders})
            ON CONFLICT (user_id) DO UPDATE SET {update_assignments}, updated_at = now()
            RETURNING *
            """,
            user_id,
            *fields.values(),
        )
        return Preferences(
            max_stops=row["max_stops"],
            preferred_cabin=row["preferred_cabin"],
            preferred_airlines=list(row["preferred_airlines"]),
            avoided_airlines=list(row["avoided_airlines"]),
            max_price=row["max_price"],
            notes=row["notes"],
        )

    async def merge(self, user_id: str, **changes) -> Preferences:
        """Read-modify-write: only the keys in `changes` that are not None
        actually override the current value: everything else keeps
        whatever's already saved. Used by save_preference so mentioning
        one preference in chat never clears the others."""
        current = await self.get(user_id)
        merged = {col: changes.get(col) if changes.get(col) is not None else getattr(current, col) for col in _COLUMNS}
        return await self.set_fields(user_id, **merged)


# Module-level singleton, matching chats.py's / users.py's pattern.
preference_store = PreferenceStore()


@function_tool
async def save_preference(
    ctx: RunContextWrapper[SessionState],
    max_stops: int | None = None,
    preferred_cabin: str | None = None,
    preferred_airlines: list[str] | None = None,
    avoided_airlines: list[str] | None = None,
    max_price: int | None = None,
    notes: str | None = None,
) -> str:
    """Save a DURABLE travel preference the user just stated, so it is
    remembered across future chats. Saving does NOT apply it to any search:
    only apply a saved preference when the user explicitly asks for it.

    Only call this for something that should persist across future
    searches - language like "always", "only", "in general", "remember
    that". NOT a one-off ask for the current search alone (e.g. "non-stop
    for this trip" should just be passed to search_flights directly, not
    saved here). If it's ambiguous which the user means, ask first rather
    than guessing.

    Only pass the field(s) the user actually just stated - omit everything
    else, so previously saved preferences for other fields are left alone.
    This tool can set or change a preference but not clear one back to "no
    preference" - point the user at the Preferences dialog for that.

    Args:
        max_stops: 1 = nonstop only, 2 = 1 stop or fewer, 3 = 2 stops or
            fewer. Omit if stops weren't mentioned.
        preferred_cabin: One of "economy", "premium_economy", "business",
            "first". Omit if cabin class wasn't mentioned.
        preferred_airlines: IATA codes or alliance names (STAR_ALLIANCE,
            SKYTEAM, ONEWORLD) the user said they prefer. Omit if not mentioned.
        avoided_airlines: Same format - airlines/alliances to avoid.
        max_price: A budget ceiling that applies generally, not just this
            one trip. Omit if not mentioned or clearly one-off.
        notes: Anything else worth remembering that this app has no way to
            actually filter search results by (seat type, meal preference,
            frequent-flyer program, etc.) - stored as a plain reminder to
            mention back at the right moment, e.g. at booking hand-off,
            NEVER as something you filtered by. You already see the
            CURRENT notes in your own instructions - compose the full
            replacement text yourself (e.g. append ", vegetarian meal" to
            what's already there) rather than overwriting it with only the
            new bit.

    Returns:
        A short confirmation to relay - phrase it according to what was
        actually saved: for an enforceable field, "Got it, I'll default to
        non-stop flights from now on." For a notes-only save, make clear
        it's a REMINDER, not a filter, e.g. "Noted - I'll remind you about
        that when it's relevant, though I can't actually filter search
        results by seat type." Never say "applied automatically" or
        "filtered by" for something that only ever landed in notes.
    """
    unknown: list[str] = []
    if preferred_airlines is not None:
        preferred_airlines, missed = normalize_airlines(preferred_airlines)
        unknown += missed
    if avoided_airlines is not None:
        avoided_airlines, missed = normalize_airlines(avoided_airlines)
        unknown += missed
    if unknown:
        return "Nothing was saved. " + unknown_airlines_message(unknown)

    changes = {
        "max_stops": max_stops,
        "preferred_cabin": preferred_cabin,
        "preferred_airlines": preferred_airlines,
        "avoided_airlines": avoided_airlines,
        "max_price": max_price,
        "notes": notes,
    }
    updated = await preference_store.merge(ctx.context.user_id, **changes)
    ctx.context.preferences = updated  # this connection sees the new value immediately, no reconnect needed
    # Deliberately NOT "applied automatically" - saving it is automatic,
    # USING it on a search never is (see agent.py's instructions). This is
    # only the raw tool result the model sees, not what it necessarily says
    # back - but it shouldn't itself suggest the wrong behavior.
    return "Saved - it'll be available next time, applied only when you explicitly ask for it."
