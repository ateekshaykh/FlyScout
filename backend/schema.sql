-- Flight Booking Assistant - airports table
--
-- Run once against a fresh database:
--   psql "$DATABASE_URL" -f schema.sql
-- or (from Python, e.g. inside scripts/load_airports.py) executed automatically.

-- pg_trgm gives us trigram similarity search - the Postgres equivalent of the
-- rapidfuzz fuzzy-matching step from the in-memory version. It lets us do
-- "which rows LOOK LIKE this text" queries efficiently, backed by an index.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS airports (
    id                  SERIAL PRIMARY KEY,
    airport_name        TEXT NOT NULL,
    iata                TEXT,                 -- 3-letter airport code; blank for ~20 rows (rail links, tiny strips)
    icao                TEXT,
    time_zone            TEXT,
    city_name            TEXT NOT NULL,
    city_iata            TEXT,                 -- metro-level code; blank for ~62 rows (single-airport cities)
    utc_offset_hours     NUMERIC,
    utc_offset_seconds   NUMERIC,
    country_code_a2      TEXT,
    country_code_a3      TEXT,
    country_name         TEXT,
    geo_point_lat        DOUBLE PRECISION,
    geo_point_long       DOUBLE PRECISION

    -- NOTE: deliberately NOT enforcing "iata IS NOT NULL OR city_iata IS NOT NULL"
    -- here. A handful of rows have neither and can never resolve to a bookable
    -- code - but keeping them is what makes an exact city-name match on one of
    -- them correctly return "no code available" instead of silently falling
    -- through to a wrong fuzzy guess (verified empirically - see conversation:
    -- deleting them caused "Vladimir" to fuzzy-match "Izmir, Turkey"). The
    -- application layer (resolve()) is responsible for filtering these out of
    -- what it returns, not the schema.
);

-- Exact-match lookups (steps 1-4 of resolve()) --------------------------------

-- IATA codes are unique in this dataset (verified earlier) and are the most
-- common lookup - a real unique index enforces that invariant going forward
-- instead of just hoping the data stays clean.
CREATE UNIQUE INDEX IF NOT EXISTS idx_airports_iata
    ON airports (iata) WHERE iata IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_airports_city_iata
    ON airports (city_iata) WHERE city_iata IS NOT NULL;

-- functional indexes on lower(...) so `WHERE lower(city_name) = $1` (case-insensitive
-- exact match) can use an index instead of scanning every row
CREATE INDEX IF NOT EXISTS idx_airports_city_name_lower
    ON airports (lower(city_name));

CREATE INDEX IF NOT EXISTS idx_airports_airport_name_lower
    ON airports (lower(airport_name));

-- Fuzzy lookups (step 5) -------------------------------------------------------

-- GIN + gin_trgm_ops lets Postgres use the index for both the `%` similarity
-- operator and `<->` distance-based ORDER BY (nearest-neighbor) queries.
CREATE INDEX IF NOT EXISTS idx_airports_city_name_trgm
    ON airports USING gin (city_name gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_airports_airport_name_trgm
    ON airports USING gin (airport_name gin_trgm_ops);

-- User accounts -----------------------------------------------------------

-- pgcrypto for gen_random_uuid() - explicit rather than relying on it being
-- a core builtin, so this schema works the same on any Postgres >= 13.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    email           TEXT NOT NULL,
    password_hash   TEXT NOT NULL,      -- bcrypt hash, never a plain password
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Case-insensitive uniqueness - "user@x.com" and "User@X.com" are the same account.
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (lower(email));
