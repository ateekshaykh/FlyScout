"""
One-time (or re-run-when-the-CSV-changes) loader: data/airports.csv -> Postgres.

Usage:
    cd backend
    .venv\\Scripts\\python.exe scripts\\load_airports.py

Reads DATABASE_URL from backend/.env (via python-dotenv), truncates the
airports table, and re-inserts every row from the CSV. Safe to re-run.
"""

import asyncio
import csv
from pathlib import Path

import asyncpg
from dotenv import load_dotenv
import os

load_dotenv()

CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "airports.csv"

# CSV column name -> Postgres column name. Empty string in the CSV becomes
# NULL in Postgres (not "") so `WHERE iata = $1` / the partial unique index /
# `IS NOT NULL` checks all behave as intended.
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


def _load_rows() -> list[tuple]:
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        csv_rows = [{k: (v or "").strip() for k, v in row.items()} for row in reader]

    pg_columns = list(COLUMN_MAP.values())
    rows = []
    for csv_row in csv_rows:
        values = []
        for csv_col, pg_col in COLUMN_MAP.items():
            raw = csv_row[csv_col]
            if not raw:
                values.append(None)
            elif pg_col in NUMERIC_COLUMNS:
                values.append(float(raw))
            else:
                values.append(raw)
        rows.append(tuple(values))
    return pg_columns, rows


async def main() -> None:
    dsn = os.environ["DATABASE_URL"]
    pg_columns, rows = _load_rows()

    conn = await asyncpg.connect(dsn)
    try:
        async with conn.transaction():
            await conn.execute("TRUNCATE TABLE airports RESTART IDENTITY")
            await conn.copy_records_to_table("airports", records=rows, columns=pg_columns)

        count = await conn.fetchval("SELECT count(*) FROM airports")
        print(f"Loaded {count} rows into airports (from {len(rows)} CSV rows).")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
