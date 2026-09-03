# Flight Booking Assistant

Step 1: a simple chat interface backed by the [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/).

- `backend/main.py` — FastAPI server. Each browser tab opens a WebSocket and
  gets its own `Agent` + in-memory `SQLiteSession`, so conversation context
  is kept turn to turn. No tools are registered on the agent yet — it's pure
  conversation for now.
- `frontend/index.html` — a single-page chat UI, no build step, served by
  the same FastAPI app. Streams tokens as they arrive.

Flight search / booking itself isn't wired in yet — that's next, as further
custom tools via `@function_tool`. What *is* built and live in the agent:
an IATA/city code lookup tool ([backend/airport_lookup.py](backend/airport_lookup.py)),
backed by Postgres, meant to sit ahead of that future flight-search tool
(SerpAPI's Google Flights API needs IATA codes, not free-text place names).

- `backend/main.py` — FastAPI server. Each browser tab opens a WebSocket and
  gets its own `Agent` + in-memory `SQLiteSession`, so conversation context
  is kept turn to turn. A FastAPI lifespan hook opens one shared Postgres
  connection pool (via `airport_lookup.connect()`) at startup and closes it
  at shutdown.
- `frontend/index.html` — a single-page chat UI, no build step, served by
  the same FastAPI app. Streams tokens as they arrive.
- `backend/airport_lookup.py` — resolves free text ("New York", "JFK", "san
  fran") to IATA codes by querying Postgres directly (exact-match steps, then
  a two-tier fuzzy fallback — substring match, then edit-distance — for typos
  and partial names). Exposes `lookup_airport_code`, a `@function_tool`
  registered on the agent, so it can look up real codes mid-conversation
  instead of guessing.
- `backend/tracing.py` — optional Langfuse tracing via OpenTelemetry
  (`openinference-instrumentation-openai-agents`). Every agent run, tool
  call, and handoff shows up as a trace in Langfuse automatically, with no
  code changes needed elsewhere. Opt-in: no keys set → tracing silently
  skipped, app behaves exactly as before.
- `backend/schema.sql` — the `airports` table + indexes (including
  `pg_trgm`/`fuzzystrmatch` for fuzzy search).
- `backend/scripts/load_airports.py` — one-time (or re-run-when-the-CSV-
  changes) loader from `data/airports.csv` into Postgres.
- `docker-compose.yml` — local Postgres for development.

## Prerequisites

**An OpenAI API key** with billing set up at platform.openai.com. The Agents
SDK reads it from `OPENAI_API_KEY` — **never put the key directly in code or
commit it to git.**

**Docker**, for local Postgres — [docker-compose.yml](docker-compose.yml) at
the project root starts it.

**Langfuse account** (optional) — sign up free at
[cloud.langfuse.com](https://cloud.langfuse.com), create a project, and grab
its API keys under Project Settings → API Keys. Skip this and tracing is
just disabled; nothing else changes.

## Setup

```bash
# 1. Python deps
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt

# 2. Local Postgres
cd ..
docker compose up -d

# 3. Environment variables - copy the template and fill in your key
cd backend
copy .env.example .env
notepad .env    # paste your real OPENAI_API_KEY; DATABASE_URL is already
                 # correct for the docker-compose Postgres above; leave the
                 # LANGFUSE_* lines blank to skip tracing, or paste your
                 # Langfuse project keys to enable it

# 4. Create the schema, then load the airport data
docker exec -i flight-assistant-db psql -U flightapp -d flight_assistant < schema.sql
.venv\Scripts\python.exe scripts\load_airports.py
```

`.env` is gitignored — your key and the DB connection string never get
committed. The Postgres credentials in `docker-compose.yml`/`.env.example`
are throwaway local-dev values; never reuse them for a real deployment.

## Run

```bash
cd backend
.venv\Scripts\activate
uvicorn main:app --reload --port 8000
```

Then open **http://localhost:8000** in your browser.

(If you ever stop the Postgres container, start it again with
`docker compose up -d` from the project root before running the server.)

## Next steps

- Add flight-search as a second custom tool, using the resolved IATA codes
  to call SerpAPI's Google Flights API.
- Add booking/checkout tools once search works, gated behind explicit user
  confirmation.
- Swap the in-memory `SQLiteSession` for a file-backed one
  (`SQLiteSession(session_id, "history.db")`) or a per-user session store if
  you want chats to survive a page reload / server restart.
- If `data/airports.csv` ever changes, re-run `scripts/load_airports.py` to
  reload Postgres (it truncates and re-inserts, safe to re-run).
