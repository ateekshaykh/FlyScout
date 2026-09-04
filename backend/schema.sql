-- Flight Booking Assistant - users table
--
-- Run once against a fresh database:
--   psql "$DATABASE_URL" -f schema.sql
--
-- NOTE: airport/IATA lookup no longer lives here - it's an in-memory index
-- (data/airports.csv + a semantic-search embeddings index) built by
-- scripts/build_airport_index.py and loaded straight into the app process;
-- see airport_lookup.py. Postgres is only used for user accounts now.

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
