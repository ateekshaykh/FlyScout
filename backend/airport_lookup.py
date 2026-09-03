"""
IATA / city code lookup, backed by Postgres (see schema.sql).

Design:
- No in-memory index of the dataset. Every resolve() call queries Postgres
  directly - a connection pool (asyncpg) is opened once at startup and reused,
  but the airport data itself always lives in, and is read from, the database.
  A small per-process result cache (see _cache below) still avoids repeating
  the exact same query twice, but there's no persistent copy of the table in
  Python memory the way the earlier CSV-based version had.

- City names are NOT globally unique. "Santiago" is both Santiago, Chile
  (SCL) and Santiago de Compostela, Spain (SCQ). A name match can therefore
  return more than one Candidate - callers must treat len(result) > 1 as
  "ask the user which one they meant", not silently take result[0].

- Matching goes through a fixed order, cheapest/most-certain first:
    1. exact airport IATA code      ("JFK")
    2. exact city IATA code          ("NYC")
    3. exact city name                ("New York")
    4. exact airport name             ("John F Kennedy International Airport")
    5. fuzzy match - city names first, then airport names. Each fuzzy step
       itself has two tiers, tried in order:
         a. substring/prefix match (ILIKE)   - for partial names ("san fran")
         b. Levenshtein edit distance         - for typos ("londn", "tokio")
       This two-tier split exists because they solve different problems and
       neither covers the other: plain edit distance ranks "san fran" BELOW
       several wrong cities (a short prefix is "far" in edit-distance terms
       from the long name it's a prefix of), while substring matching alone
       doesn't help with actual misspellings. pg_trgm's similarity()/
       word_similarity() were tried first and empirically rejected - measured
       against the same test queries, similarity() ranked "San Francisco"
       below three wrong cities for "san fran", and combining it with
       word_similarity() made typo-correction worse, not better.
  It stops at the first step that produces a result.
"""

from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from pathlib import Path

import asyncpg
from agents import function_tool
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

FUZZY_MAX_EDIT_DISTANCE = 2  # Levenshtein distance above which we don't bother guessing
# Widen a fuzzy hit into multiple candidates only on an EXACT tie in edit
# distance (0, not 1+) - edit distance is a small integer scale, so even
# "one more edit than the best match" pulls in unrelated noise (e.g. for
# "londn" at best-distance 1, allowing distance 2 also pulled in "Ronda,
# Spain" and "Wonan, Taiwan" - real words, just not what anyone meant).
FUZZY_KEEP_WITHIN = 0
FUZZY_TOP_N = 5


@dataclass(frozen=True)
class Candidate:
    code: str  # the IATA code to actually use for a flight search - airport- or city-level
    level: str  # "airport" | "city"
    name: str  # airport name (level="airport") or city name (level="city")
    city_name: str
    country_code: str
    country_name: str
    match_type: str  # "iata" | "city_iata" | "city_name" | "airport_name" | "fuzzy"
    score: float  # 100.0 for exact matches; a 0-100 confidence for fuzzy ones


Row = dict  # one asyncpg Record, converted with dict(record)


def _normalize(text: str) -> str:
    """Collapse whitespace and casefold, so comparisons ignore case/spacing."""
    return " ".join(text.strip().split()).casefold()


class AirportLookup:
    """Answers place-name -> IATA code queries by querying Postgres directly."""

    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None
        self._cache: dict[str, tuple[Candidate, ...]] = {}

    async def connect(self, dsn: str | None = None) -> None:
        self._pool = await asyncpg.create_pool(dsn or os.environ["DATABASE_URL"])

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    # ------------------------------------------------------------------ #
    # Candidate construction (pure functions - no I/O, unchanged in shape
    # from the earlier CSV-backed version, just reading snake_case columns)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _airport_candidate(row: Row, match_type: str, score: float) -> Candidate:
        # A handful of rows (rail stations linked to a city's air code, mostly)
        # have no IATA of their own but do have a city_iata - fall back to that
        # rather than handing back an empty, unusable code.
        iata = (row["iata"] or "").upper()
        city_iata = (row["city_iata"] or "").upper()
        return Candidate(
            code=iata or city_iata,
            level="airport",
            name=row["airport_name"],
            city_name=row["city_name"],
            country_code=row["country_code_a2"] or "",
            country_name=row["country_name"] or "",
            match_type=match_type,
            score=score,
        )

    @staticmethod
    def _city_candidate(rows: list[Row], match_type: str, score: float) -> Candidate:
        # all rows passed in here share one city_iata - just read the shared
        # city-level fields off the first one.
        first = rows[0]
        return Candidate(
            code=(first["city_iata"] or "").upper(),
            level="city",
            name=first["city_name"],
            city_name=first["city_name"],
            country_code=first["country_code_a2"] or "",
            country_name=first["country_name"] or "",
            match_type=match_type,
            score=score,
        )

    def _candidates_from_city_name_group(self, rows: list[Row], match_type: str) -> list[Candidate]:
        """
        `rows` all share a city_name - which may be the ambiguous case where
        that name exists in more than one country (e.g. "Santiago"). Group by
        (code, country) so "Tokyo" collapses to one candidate instead of five,
        but "Santiago" correctly stays as several. Falls back to the row's own
        airport IATA when city_iata is blank (single-airport city with no
        separate metro code).
        """
        groups: dict[tuple[str, str], list[Row]] = {}
        for row in rows:
            code = (row["city_iata"] or row["iata"] or "").upper()
            if not code:
                continue
            groups.setdefault((code, row["country_code_a2"] or ""), []).append(row)

        candidates: list[Candidate] = []
        for (_code, _country), group_rows in groups.items():
            if group_rows[0]["city_iata"]:
                candidates.append(self._city_candidate(group_rows, match_type, 100.0))
            else:
                candidates.append(self._airport_candidate(group_rows[0], match_type, 100.0))
        return candidates

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    async def resolve(self, query: str) -> tuple[Candidate, ...]:
        """
        Resolve free text (a city name, airport name, or IATA/city code) to
        one or more Candidates, most-confident first.

        Returns MORE THAN ONE candidate when the query is genuinely ambiguous
        (e.g. "Santiago") - callers should treat len(result) > 1 as "ask the
        user which one they meant", not just take the first result.

        Returns an EMPTY tuple when nothing matched well enough to guess.
        """
        key = _normalize(query)
        if not key:
            return ()
        if key in self._cache:
            return self._cache[key]

        result = await self._resolve_uncached(key)
        self._cache[key] = result
        return result

    async def _resolve_uncached(self, key: str) -> tuple[Candidate, ...]:
        assert self._pool is not None, "call connect() before resolve()"
        code_key = key.upper()

        # 1. exact airport IATA code
        row = await self._pool.fetchrow("SELECT * FROM airports WHERE iata = $1", code_key)
        if row is not None:
            return (self._airport_candidate(dict(row), "iata", 100.0),)

        # 2. exact city IATA code
        rows = await self._pool.fetch("SELECT * FROM airports WHERE city_iata = $1", code_key)
        if rows:
            return (self._city_candidate([dict(r) for r in rows], "city_iata", 100.0),)

        # 3. exact city name (also matches the part before a comma, e.g.
        # "Clovis" against the row whose real city_name is "Clovis, New Mexico")
        rows = await self._pool.fetch(
            """
            SELECT * FROM airports
            WHERE lower(city_name) = $1
               OR lower(split_part(city_name, ',', 1)) = $1
            """,
            key,
        )
        if rows:
            return tuple(self._candidates_from_city_name_group([dict(r) for r in rows], "city_name"))

        # 4. exact airport name
        rows = await self._pool.fetch("SELECT * FROM airports WHERE lower(airport_name) = $1", key)
        if rows:
            candidates = (self._airport_candidate(dict(r), "airport_name", 100.0) for r in rows)
            # a few rows (mostly tiny regional strips) have no usable code at
            # all in this dataset - drop rather than return a blank code
            return tuple(c for c in candidates if c.code)

        # 5. fuzzy fallback - city names first, then airport names
        city_hit = await self._fuzzy_city(key)
        if city_hit:
            return city_hit

        return await self._fuzzy_airport(key)

    # ------------------------------------------------------------------ #
    # Fuzzy matching - two tiers per column, see module docstring for why
    # ------------------------------------------------------------------ #
    async def _fuzzy_city(self, key: str) -> tuple[Candidate, ...]:
        assert self._pool is not None

        # tier A: substring/prefix match - handles partial names ("san fran").
        # LIMIT is applied to DISTINCT city names, not raw rows - a city with
        # many physical rows (NYC has 13) would otherwise fill the limit and
        # starve out other, equally-valid, distinctly-named matches.
        names = await self._pool.fetch(
            """
            SELECT DISTINCT city_name FROM airports
            WHERE city_name ILIKE '%' || $1 || '%'
               OR split_part(city_name, ',', 1) ILIKE '%' || $1 || '%'
            LIMIT $2
            """,
            key,
            FUZZY_TOP_N,
        )
        if names:
            rows = await self._fetch_rows_for_city_names([n["city_name"] for n in names])
            return tuple(self._candidates_from_rows_grouped_by_name(rows, "fuzzy", 90.0))

        # tier B: edit-distance - handles typos ("londn", "tokio"). Same
        # distinct-names-first shape, so tied matches (e.g. "londn" -> London
        # UK / Kentucky / Canada, all edit-distance 1) all survive together.
        ranked = await self._pool.fetch(
            """
            SELECT city_name,
                   MIN(LEAST(
                       levenshtein(lower(city_name), $1),
                       levenshtein(lower(split_part(city_name, ',', 1)), $1)
                   )) AS dist
            FROM airports
            GROUP BY city_name
            HAVING MIN(LEAST(
                       levenshtein(lower(city_name), $1),
                       levenshtein(lower(split_part(city_name, ',', 1)), $1)
                   )) <= $2
            ORDER BY dist ASC
            LIMIT $3
            """,
            key,
            FUZZY_MAX_EDIT_DISTANCE,
            FUZZY_TOP_N,
        )
        if not ranked:
            return ()

        best_dist = ranked[0]["dist"]
        close_names = [r["city_name"] for r in ranked if r["dist"] - best_dist <= FUZZY_KEEP_WITHIN]
        rows = await self._fetch_rows_for_city_names(close_names)
        max_len = max(len(n) for n in close_names)
        score = 100.0 * (1 - (best_dist / max_len)) if max_len else 0.0
        return tuple(self._candidates_from_rows_grouped_by_name(rows, "fuzzy", score))

    async def _fetch_rows_for_city_names(self, names: list[str]) -> list[Row]:
        assert self._pool is not None
        rows = await self._pool.fetch("SELECT * FROM airports WHERE city_name = ANY($1::text[])", names)
        return [dict(r) for r in rows]

    async def _fuzzy_airport(self, key: str) -> tuple[Candidate, ...]:
        assert self._pool is not None

        # tier A: substring/prefix match. Same distinct-name-first shape as
        # _fuzzy_city, for the same reason (a name shared by several rows -
        # e.g. the two "Regional Airport" rows found earlier - shouldn't be
        # able to crowd the LIMIT and starve out other distinct matches).
        names = await self._pool.fetch(
            "SELECT DISTINCT airport_name FROM airports WHERE airport_name ILIKE '%' || $1 || '%' LIMIT $2",
            key,
            FUZZY_TOP_N,
        )
        if names:
            rows = await self._fetch_rows_for_airport_names([n["airport_name"] for n in names])
            candidates = (self._airport_candidate(r, "fuzzy", 90.0) for r in rows)
            deduped = self._dedupe_by_code(candidates)
            if deduped:
                return deduped

        # tier B: edit-distance
        ranked = await self._pool.fetch(
            """
            SELECT airport_name, MIN(levenshtein(lower(airport_name), $1)) AS dist
            FROM airports
            GROUP BY airport_name
            HAVING MIN(levenshtein(lower(airport_name), $1)) <= $2
            ORDER BY dist ASC
            LIMIT $3
            """,
            key,
            FUZZY_MAX_EDIT_DISTANCE,
            FUZZY_TOP_N,
        )
        if not ranked:
            return ()

        best_dist = ranked[0]["dist"]
        close_names = [r["airport_name"] for r in ranked if r["dist"] - best_dist <= FUZZY_KEEP_WITHIN]
        rows = await self._fetch_rows_for_airport_names(close_names)
        max_len = max(len(n) for n in close_names)
        score = 100.0 * (1 - (best_dist / max_len)) if max_len else 0.0
        candidates = (self._airport_candidate(r, "fuzzy", score) for r in rows)
        return self._dedupe_by_code(candidates)

    async def _fetch_rows_for_airport_names(self, names: list[str]) -> list[Row]:
        assert self._pool is not None
        rows = await self._pool.fetch("SELECT * FROM airports WHERE airport_name = ANY($1::text[])", names)
        return [dict(r) for r in rows]

    def _candidates_from_rows_grouped_by_name(
        self, rows: list[Row], match_type: str, score: float
    ) -> list[Candidate]:
        """Like _candidates_from_city_name_group, but rows may span several
        DIFFERENT city names (fuzzy tier can match multiple names at once) -
        group by name first, then reuse the ambiguity-aware grouping per name."""
        by_name: dict[str, list[Row]] = {}
        for row in rows:
            by_name.setdefault(row["city_name"], []).append(row)

        candidates: list[Candidate] = []
        seen_codes: set[str] = set()
        for name_rows in by_name.values():
            for cand in self._candidates_from_city_name_group(name_rows, match_type):
                cand = dataclasses.replace(cand, score=score)
                if cand.code and cand.code not in seen_codes:
                    seen_codes.add(cand.code)
                    candidates.append(cand)
        return candidates

    @staticmethod
    def _dedupe_by_code(candidates) -> tuple[Candidate, ...]:
        seen: set[str] = set()
        result = []
        for c in candidates:
            if c.code and c.code not in seen:
                seen.add(c.code)
                result.append(c)
        return tuple(result)


# Module-level singleton. Unlike the CSV-backed version, this does NOT load
# anything at import time - call `await airport_lookup.connect()` once (e.g.
# in your app's startup hook) before the first resolve().
airport_lookup = AirportLookup()


@function_tool
async def lookup_airport_code(place: str) -> str:
    """Look up the IATA code for an airport or city, for use in a flight search.

    Call this whenever the user names a place (a city or an airport, by name
    or code) that you need a bookable IATA code for. Do not guess a code from
    memory - always call this instead, since city names can be ambiguous and
    fuzzy-matched names need confirming.

    Args:
        place: The place as the user wrote it - a city name, airport name, or
            IATA/city code (e.g. "New York", "san fran", "JFK", "londn").

    Returns:
        A single "CODE - Airport/City, Country" line when there's one
        confident match; a numbered list to disambiguate when the name is
        genuinely ambiguous (e.g. "Santiago"); or a plain statement that
        nothing matched well enough to guess.
    """
    candidates = await airport_lookup.resolve(place)

    if not candidates:
        return f"No airport or city found matching '{place}'. Ask the user to clarify or spell it differently."

    if len(candidates) == 1:
        c = candidates[0]
        return f"{c.code} - {c.name}, {c.city_name}, {c.country_name} ({c.level}-level match, {c.match_type})"

    lines = [f"'{place}' is ambiguous - {len(candidates)} matches found. Ask the user which one they meant:"]
    for c in candidates:
        lines.append(f"  {c.code} - {c.name}, {c.city_name}, {c.country_name} ({c.level}-level)")
    return "\n".join(lines)


if __name__ == "__main__":
    import asyncio

    async def _demo() -> None:
        await airport_lookup.connect()
        demo_queries = [
            "JFK",
            "NYC",
            "New York",
            "santiago",
            "san fran",
            "londn",
            "asdkjhasd",
        ]
        for q in demo_queries:
            print(f"\n{q!r} ->")
            for c in await airport_lookup.resolve(q):
                print(
                    f"  {c.code:>4}  ({c.level:7})  {c.name}, {c.country_name}  "
                    f"[{c.match_type}, score={c.score:.1f}]"
                )
        await airport_lookup.close()

    asyncio.run(_demo())
