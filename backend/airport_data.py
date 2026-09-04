"""
Shared CSV loader for the airports dataset (data/airports.csv).

Used by both scripts/build_airport_index.py (offline: builds the semantic
search index) and airport_lookup.py (runtime: builds the in-memory exact-
match indices). Kept in one place so the CSV<->column mapping and NULL/
numeric handling can't drift between the two.
"""

from __future__ import annotations

import csv
from pathlib import Path

CSV_PATH = Path(__file__).resolve().parent / "data" / "airports.csv"

# CSV column name -> the key each loaded row dict uses. Empty string in the
# CSV becomes None (not "") so `row["iata"] or ""` / `if row["city_iata"]`
# checks throughout airport_lookup.py behave as intended.
COLUMN_MAP = {
    "AirportName": "airport_name",
    "IATA": "iata",
    "ICAO": "icao",
    "TimeZone": "time_zone",
    "City_Name": "city_name",
    "City_IATA": "city_iata",
    "UTC_Offset_Hours": "utc_offset_hours",
    "UTC_Offset_Seconds": "utc_offset_seconds",
    "Country_CodeA2": "country_code_a2",
    "Country_CodeA3": "country_code_a3",
    "Country_Name": "country_name",
    "GeoPointLat": "geo_point_lat",
    "GeoPointLong": "geo_point_long",
}

NUMERIC_COLUMNS = {
    "utc_offset_hours",
    "utc_offset_seconds",
    "geo_point_lat",
    "geo_point_long",
}


def load_airport_rows(csv_path: Path | None = None) -> list[dict]:
    """Reads data/airports.csv into a list of row dicts (pg-style column
    names, matching the keys airport_lookup.py's Candidate builders expect)."""
    path = csv_path or CSV_PATH
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        csv_rows = [{k: (v or "").strip() for k, v in row.items()} for row in reader]

    rows: list[dict] = []
    for csv_row in csv_rows:
        row: dict = {}
        for csv_col, key in COLUMN_MAP.items():
            raw = csv_row[csv_col]
            if not raw:
                row[key] = None
            elif key in NUMERIC_COLUMNS:
                row[key] = float(raw)
            else:
                row[key] = raw
        rows.append(row)
    return rows
