-- FlyScout - schema: users, email_tokens, revoked_tokens, chats, chat_messages, user_preferences
--
-- Run against a fresh database, and re-run any time after pulling changes -
-- every statement is idempotent, which is also how an existing database
-- picks up newer columns/constraints:
--   psql "$DATABASE_URL" -f schema.sql
--
-- NOTE: airport/IATA lookup no longer lives here - it's an in-memory index
-- (data/airports.csv + a semantic-search embeddings index) built by
-- scripts/build_airport_index.py and loaded straight into the app process;
-- see airport_lookup.py. Postgres holds accounts, chat history and preferences.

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

-- Bumped to revoke every JWT issued to the user so far (sign out everywhere).
-- Separate ALTER so databases created before this column existed pick it up
-- by simply re-running this file.
ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0;

-- NULL until the user opens the link emailed to them.
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ;

-- One-time links we email out (email verification, password reset). Only a
-- hash of the token is stored; the raw value exists in the email alone.
CREATE TABLE IF NOT EXISTS email_tokens (
    token_hash  TEXT PRIMARY KEY,
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose     TEXT NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL
);

-- What the link is for, when it needs more than "this user": the new address
-- of a pending email change.
ALTER TABLE email_tokens ADD COLUMN IF NOT EXISTS payload TEXT;

CREATE INDEX IF NOT EXISTS idx_email_tokens_user_purpose ON email_tokens (user_id, purpose);

-- Individually revoked sign-ins (a plain "Sign out"): the token's `jti` claim,
-- kept until the token would have expired anyway (after that it's rejected by
-- its own expiry, so the row is dead weight and gets pruned). "Sign out of all
-- devices" doesn't use this - it bumps users.token_version instead.
CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti         TEXT PRIMARY KEY,
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at  TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON revoked_tokens (expires_at);

-- Case-insensitive uniqueness - "user@x.com" and "User@X.com" are the same account.
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (lower(email));

-- Chat history - persisted for display/resume only (sidebar list + reload).
-- NEVER read back into the agent's own context - see chats.py's module
-- docstring for why (stale flight data / expired booking tokens).
CREATE TABLE IF NOT EXISTS chats (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Sidebar listing is always "this user's chats, most recently active first".
CREATE INDEX IF NOT EXISTS idx_chats_user_updated ON chats (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chat_id     UUID NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    -- Mirrors the frontend's ChatItem union (web/src/components/ChatPanel.tsx)
    -- one-to-one, so a stored row needs no translation to become a ChatItem.
    kind        TEXT NOT NULL CHECK (kind IN ('user', 'assistant', 'flights', 'outbound_options', 'reseller_options', 'notice')),
    text        TEXT,     -- 'user' / 'assistant' / 'notice'
    payload     JSONB,    -- 'flights': {"outbound": ..., "flights": [...]}; 'outbound_options': {"options": [...]};
                          -- 'reseller_options': {"index": ..., "currency": ..., "sellers": [...]}
    tone        TEXT,     -- 'notice' only: 'system' | 'error'
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Re-running this file against an already-initialized database (e.g. after
-- adding 'outbound_options'/'reseller_options' above) needs an explicit
-- ALTER - CREATE TABLE IF NOT EXISTS above is a no-op once the table
-- already exists, so it alone would never widen an existing CHECK
-- constraint. Safe to re-run: DROP IF EXISTS handles both "not created
-- yet" and "already correct".
ALTER TABLE chat_messages DROP CONSTRAINT IF EXISTS chat_messages_kind_check;
ALTER TABLE chat_messages ADD CONSTRAINT chat_messages_kind_check
    CHECK (kind IN ('user', 'assistant', 'flights', 'outbound_options', 'reseller_options', 'notice'));

CREATE INDEX IF NOT EXISTS idx_chat_messages_chat_created ON chat_messages (chat_id, created_at);

-- Durable travel preferences - one row per user, unlike chat history above.
-- Safe (and correct) to feed back into the agent's own context every
-- connection: unlike flight results, these don't go stale - see
-- preferences.py's module docstring.
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id            UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    max_stops          SMALLINT,               -- NULL = no preference; else SerpAPI's `stops` value (1/2/3)
    preferred_cabin    TEXT,                   -- economy/premium_economy/business/first
    preferred_airlines TEXT[] NOT NULL DEFAULT '{}',
    avoided_airlines   TEXT[] NOT NULL DEFAULT '{}',
    max_price          INTEGER,
    notes              TEXT,                   -- freeform, non-enforceable reminders (e.g. seat type)
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
