"""
IATA / city code lookup, backed by an in-memory index built from
data/airports.csv plus a precomputed semantic-search index
(data/airport_index.npz, built by scripts/build_airport_index.py) - no
database involved.

The CSV itself is always read fresh at load() time, so exact-match lookups
(IATA codes, city/airport names) can never go stale. Only the SEMANTIC tier
can - its embeddings are precomputed offline - so load() fingerprints the
CSV's current city/airport names and compares it against the fingerprint
the index was built with, raising a clear error (telling you to re-run
scripts/build_airport_index.py) rather than silently serving semantic
matches for a name list that no longer matches the CSV. See
airport_data.names_fingerprint.

Design:
- Everything resolve() needs lives in process memory once load() has run:
  the full CSV (a few thousand rows - trivial to hold in memory) for exact
  lookups, plus L2-normalized OpenAI embeddings for every distinct city name
  and airport name for the fuzzy tier. A small per-process result cache (see
  _cache below) still avoids repeating the exact same query twice - and, for
  the semantic tier, avoids a repeat embeddings API call for it.

- City names are NOT globally unique. "Santiago" is both Santiago, Chile
  (SCL) and Santiago de Compostela, Spain (SCQ). A name match can therefore
  return more than one Candidate - callers must treat len(result) > 1 as
  "ask the user which one they meant", not silently take result[0].

- Matching goes through a fixed order, cheapest/most-certain first:
    1. exact airport IATA code      ("JFK")
    2. exact city IATA code          ("NYC")
    3. exact city name                ("New York")
    4. exact airport name             ("John F Kennedy International Airport")
    5. semantic match - city names first, then airport names. The query
       text is embedded (OpenAI text-embedding-3-small, the same model the
       index was built with) and compared by cosine similarity against every
       distinct name's precomputed embedding, via a FAISS IndexFlatIP (exact
       nearest-neighbor search - not approximate - which is equivalent to a
       plain dot product since both sides are L2-normalized). This one step
       handles both typos
       ("tokio" -> Tokyo, similarity 0.90) and partial/colloquial names
       ("san fran" -> San Francisco, 0.74) that the exact tiers above miss -
       see scripts/build_airport_index.py for how the index itself is built.
       Below SEMANTIC_MIN_SIMILARITY we don't guess at all (rejects
       gibberish - "asdkjhasd" tops out around 0.35, well under the 0.45
       floor). Other names within SEMANTIC_KEEP_WITHIN of the best score are
       returned alongside it rather than dropped, so a genuinely close call
       becomes "ask the user" instead of a silent wrong guess - e.g. "londn"
       scores Londonderry 0.65 and London 0.58, too close to pick blind.
       This replaces the earlier two-tier SQL approach (ILIKE substring,
       then Postgres levenshtein()) with the one embedding lookup above.
  It stops at the first step that produces a result.
"""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from pathlib import Path

import faiss
import numpy as np
from agents import function_tool
from dotenv import load_dotenv
from openai import AsyncOpenAI

from airport_data import load_airport_rows, names_fingerprint

load_dotenv(Path(__file__).resolve().parent / ".env")

logger = logging.getLogger("flyscout")

INDEX_PATH = Path(__file__).resolve().parent / "data" / "airport_index.npz"
EMBEDDING_MODEL = "text-embedding-3-small"  # must match scripts/build_airport_index.py

SEMANTIC_MIN_SIMILARITY = 0.45  # below this cosine similarity, don't guess - see module docstring
# Widen a semantic hit into multiple candidates when another name scores
# within this much of the best one - the embedding analogue of an
# edit-distance tie. Empirically: real matches tend to separate by 0.1+
# ("san fran" -> San Francisco 0.74 vs San Jose 0.61), while a genuine close
# call like "londn" (Londonderry 0.65 vs London 0.58) sits well inside 0.08 -
# so 0.08 catches the latter without merging in unrelated names on the former.
SEMANTIC_KEEP_WITHIN = 0.08
SEMANTIC_TOP_N = 8  # candidate pool size, before SEMANTIC_KEEP_WITHIN narrows it


@dataclass(frozen=True)
class Candidate:
    code: str  # the IATA code to actually use for a flight search - airport- or city-level
    level: str  # "airport" | "city"
    name: str  # airport name (level="airport") or city name (level="city")
    city_name: str
    country_code: str
    country_name: str
    match_type: str  # "iata" | "city_iata" | "city_name" | "airport_name" | "semantic"
    score: float  # 100.0 for exact matches; a 0-100 confidence for semantic ones


Row = dict


def _normalize(text: str) -> str:
    """Collapse whitespace and casefold, so comparisons ignore case/spacing."""
    return " ".join(text.strip().split()).casefold()


class AirportLookup:
    """Answers place-name -> IATA code queries from an in-memory index."""

    def __init__(self) -> None:
        self._by_iata: dict[str, Row] = {}
        self._by_city_iata: dict[str, list[Row]] = {}
        self._by_city_name: dict[str, list[Row]] = {}  # casefolded city_name/first-comma-part -> rows
        self._by_airport_name: dict[str, list[Row]] = {}  # casefolded airport_name -> rows
        self._rows_by_city_name: dict[str, list[Row]] = {}  # exact city_name (unfolded) -> rows
        self._rows_by_airport_name: dict[str, list[Row]] = {}  # exact airport_name (unfolded) -> rows

        self._city_names: np.ndarray | None = None
        self._city_index: faiss.Index | None = None
        self._airport_names: np.ndarray | None = None
        self._airport_index: faiss.Index | None = None

        self._client: AsyncOpenAI | None = None
        self._cache: dict[str, tuple[Candidate, ...]] = {}

    def _index_rows(self, rows: list[Row]) -> None:
        """Builds the exact-match lookup tables from CSV rows (everything
        except the semantic index, which load() adds from the .npz)."""
        for row in rows:
            iata = (row["iata"] or "").upper()
            if iata:
                self._by_iata[iata] = row

            city_iata = (row["city_iata"] or "").upper()
            if city_iata:
                self._by_city_iata.setdefault(city_iata, []).append(row)

            city_name = row["city_name"]
            if city_name:
                self._rows_by_city_name.setdefault(city_name, []).append(row)
                self._by_city_name.setdefault(city_name.casefold(), []).append(row)
                first_part = city_name.split(",", 1)[0].strip()
                if first_part.casefold() != city_name.casefold():
                    self._by_city_name.setdefault(first_part.casefold(), []).append(row)

            airport_name = row["airport_name"]
            if airport_name:
                self._rows_by_airport_name.setdefault(airport_name, []).append(row)
                self._by_airport_name.setdefault(airport_name.casefold(), []).append(row)

    def load(self, index_path: Path | None = None) -> None:
        """Loads the CSV and the semantic-search index into memory. Call
        once at startup, before the first resolve()."""
        rows = load_airport_rows()
        self._index_rows(rows)

        data = np.load(index_path or INDEX_PATH)
        indexed_model = str(data["model"])
        if indexed_model != EMBEDDING_MODEL:
            raise RuntimeError(
                f"{INDEX_PATH} was built with embedding model {indexed_model!r}, but this "
                f"code expects {EMBEDDING_MODEL!r}. Re-run scripts/build_airport_index.py."
            )

        # Catches the drift README.md used to just warn developers to
        # remember to avoid by hand: a city/airport name added, removed, or
        # renamed in the CSV since this index was last built. Old indexes
        # (built before this check existed) have no source_fingerprint at
        # all - warn instead of failing outright, so upgrading doesn't break
        # an existing deployment's next restart.
        if "source_fingerprint" in data:
            current_fingerprint = names_fingerprint(rows)
            indexed_fingerprint = str(data["source_fingerprint"])
            if indexed_fingerprint != current_fingerprint:
                raise RuntimeError(
                    f"{INDEX_PATH} is out of date - a city or airport name in data/airports.csv "
                    "was added, removed, or renamed since this index was built, so semantic "
                    "search would silently miss it. Re-run scripts/build_airport_index.py to "
                    f"rebuild it (safe to re-run any time - it just overwrites {INDEX_PATH.name})."
                )
        else:
            logger.warning(
                "%s has no source_fingerprint (built before staleness checking was added) - "
                "can't verify it still matches data/airports.csv. Re-run "
                "scripts/build_airport_index.py once to get that safety check going forward.",
                INDEX_PATH,
            )

        self._city_names = data["city_names"]
        self._city_index = self._build_index(data["city_vectors"])
        self._airport_names = data["airport_names"]
        self._airport_index = self._build_index(data["airport_vectors"])

        self._client = AsyncOpenAI()

    @staticmethod
    def _build_index(vectors: np.ndarray) -> faiss.Index:
        """Vectors are already L2-normalized (see build_airport_index.py), so
        inner product == cosine similarity - IndexFlatIP does exact (not
        approximate) nearest-neighbor search, so results are identical to
        the plain numpy dot product this replaced."""
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return index

    # ------------------------------------------------------------------ #
    # Candidate construction (pure functions - no I/O)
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
        assert self._client is not None, "call load() before resolve()"
        code_key = key.upper()

        # 1. exact airport IATA code
        row = self._by_iata.get(code_key)
        if row is not None:
            return (self._airport_candidate(row, "iata", 100.0),)

        # 2. exact city IATA code
        rows = self._by_city_iata.get(code_key)
        if rows:
            return (self._city_candidate(rows, "city_iata", 100.0),)

        # 3. exact city name (also matches the part before a comma, e.g.
        # "Clovis" against the row whose real city_name is "Clovis, New Mexico")
        rows = self._by_city_name.get(key)
        if rows:
            return tuple(self._candidates_from_city_name_group(rows, "city_name"))

        # 4. exact airport name
        rows = self._by_airport_name.get(key)
        if rows:
            candidates = (self._airport_candidate(r, "airport_name", 100.0) for r in rows)
            # a few rows (mostly tiny regional strips) have no usable code at
            # all in this dataset - drop rather than return a blank code
            return tuple(c for c in candidates if c.code)

        # 5. semantic fallback - city names first, then airport names
        city_hit = await self._semantic_city(key)
        if city_hit:
            return city_hit

        return await self._semantic_airport(key)

    # ------------------------------------------------------------------ #
    # Semantic matching - see module docstring for the design/tuning notes
    # ------------------------------------------------------------------ #
    async def _embed_query(self, text: str) -> np.ndarray:
        assert self._client is not None
        resp = await self._client.embeddings.create(model=EMBEDDING_MODEL, input=[text])
        vector = np.array(resp.data[0].embedding, dtype=np.float32)
        return vector / np.linalg.norm(vector)

    @staticmethod
    def _top_within_margin(names: np.ndarray, index: faiss.Index, query_vector: np.ndarray) -> tuple[list[str], float]:
        """Runs the FAISS top-SEMANTIC_TOP_N search, then picks the
        best-scoring names, widening past the single best one to include any
        others within SEMANTIC_KEEP_WITHIN of it. Returns an empty list
        (rather than guessing) when even the best score is below
        SEMANTIC_MIN_SIMILARITY."""
        scores, idxs = index.search(query_vector.reshape(1, -1), SEMANTIC_TOP_N)
        scores, idxs = scores[0], idxs[0]
        best = float(scores[0]) if len(idxs) and idxs[0] != -1 else -1.0
        if best < SEMANTIC_MIN_SIMILARITY:
            return [], best
        close = [str(names[i]) for i, s in zip(idxs, scores) if i != -1 and s >= best - SEMANTIC_KEEP_WITHIN]
        return close, best

    async def _semantic_city(self, key: str) -> tuple[Candidate, ...]:
        assert self._city_index is not None and self._city_names is not None
        query_vector = await self._embed_query(key)
        close_names, best = self._top_within_margin(self._city_names, self._city_index, query_vector)
        if not close_names:
            return ()

        rows: list[Row] = []
        for name in close_names:
            rows.extend(self._rows_by_city_name.get(name, []))
        return tuple(self._candidates_from_rows_grouped_by_name(rows, "semantic", best * 100.0))

    async def _semantic_airport(self, key: str) -> tuple[Candidate, ...]:
        assert self._airport_index is not None and self._airport_names is not None
        query_vector = await self._embed_query(key)
        close_names, best = self._top_within_margin(self._airport_names, self._airport_index, query_vector)
        if not close_names:
            return ()

        rows: list[Row] = []
        for name in close_names:
            rows.extend(self._rows_by_airport_name.get(name, []))
        candidates = (self._airport_candidate(r, "semantic", best * 100.0) for r in rows)
        return self._dedupe_by_code(candidates)

    def _candidates_from_rows_grouped_by_name(
        self, rows: list[Row], match_type: str, score: float
    ) -> list[Candidate]:
        """Like _candidates_from_city_name_group, but rows may span several
        DIFFERENT city names (the semantic tier can match multiple names at
        once) - group by name first, then reuse the ambiguity-aware grouping
        per name."""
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


# Module-level singleton - call `airport_lookup.load()` once (e.g. in your
# app's startup hook) before the first resolve().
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
        airport_lookup.load()
        demo_queries = [
            "JFK",
            "NYC",
            "New York",
            "santiago",
            "san fran",
            "londn",
            "tokio",
            "asdkjhasd",
        ]
        for q in demo_queries:
            print(f"\n{q!r} ->")
            for c in await airport_lookup.resolve(q):
                print(
                    f"  {c.code:>4}  ({c.level:7})  {c.name}, {c.country_name}  "
                    f"[{c.match_type}, score={c.score:.1f}]"
                )

    asyncio.run(_demo())
