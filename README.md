# FlyScout — Flight Booking Assistant

An AI flight-search assistant: chat naturally about a trip, get real Google
Flights results back as rich cards (airline logos, times, live prices),
click through to book on the airline's own site. Built on the
[OpenAI Agents SDK](https://openai.github.io/openai-agents-python/).

- **`backend/`** — FastAPI, API-only (JWT auth + one WebSocket for chat).
- **`web/`** — the frontend: React + Vite + Tailwind + shadcn/ui. This is
  the only frontend — landing page, login/register, and the chat dashboard
  all live here.

## Architecture

- **Chat**: each browser tab opens one `Agent` (OpenAI Agents SDK) + an
  in-memory `SQLiteSession` over a WebSocket (`/api/ws/chat?token=<JWT>`),
  so conversation context is kept turn to turn for that tab.
- **Tools available to the agent**:
  - `lookup_airport_code` ([backend/airport_lookup.py](backend/airport_lookup.py)) — resolves free text
    ("New York", "JFK", "san fran") to a real IATA code from an in-memory
    index built off `data/airports.csv`: exact match first, then a semantic
    (OpenAI-embeddings) fallback for typos/partial/colloquial names ("tokio"
    → Tokyo, "san fran" → San Francisco). No database involved - the
    embeddings index is a local file built once by
    `scripts/build_airport_index.py`. Ambiguous names (e.g. "Santiago") come
    back as multiple candidates for the model to ask about, rather than
    guessing.
  - `search_flights` / `get_booking_link` ([backend/flight_search.py](backend/flight_search.py)) — real
    flights via SerpAPI's Google Flights engine, one-way and round-trip.
    Booking links resolve to the *actual* vendor's own booking page (via a
    server-side redirect-resolution step); nothing here ever processes a
    payment or completes a purchase.
- **No flight listing goes through the model's text response.** Times,
  prices, and booking links are sent to the frontend as structured card
  data over the WebSocket (a `{"type": "flights", ...}` message); the model
  only writes a short intro sentence. This is deliberate — early on, the
  model would paraphrase/duplicate the card data into prose despite prompt
  instructions not to, so the card data was removed from what it even sees.
- **Round trips**: Google Flights (and SerpAPI) commit to one outbound leg
  first (auto-picked, the top-ranked option, shown as a non-bookable
  summary card), then search again for RETURN options - each already
  priced for the *full* round trip and independently bookable. Picking a
  different outbound isn't supported yet.
- **Auth**: real JWT auth against a Postgres `users` table (bcrypt-hashed
  passwords) - see [backend/auth.py](backend/auth.py), [backend/auth_routes.py](backend/auth_routes.py), [backend/users.py](backend/users.py).
- **Tracing** ([backend/tracing.py](backend/tracing.py)): optional Langfuse tracing via
  OpenTelemetry. Every agent run, tool call, and handoff shows up
  automatically when configured; opt-in - no keys set, tracing is silently
  skipped and the app behaves exactly the same.

## Prerequisites

- **OpenAI API key** — platform.openai.com, billing set up. Never put it
  directly in code or commit it to git.
- **SerpAPI key** — [serpapi.com](https://serpapi.com/manage-api-key), powers `search_flights`. Has a
  monthly search quota on the free tier - a single one-way search can cost
  up to 6 SerpAPI calls (1 search + up to 5 booking-link resolutions), so
  it burns through quota faster than it looks.
- **Docker** — for local Postgres ([docker-compose.yml](docker-compose.yml) at the project root), which now only backs user accounts.
- **Node.js** — for the `web/` frontend.
- **Langfuse account** (optional) — free at [cloud.langfuse.com](https://cloud.langfuse.com). Skip it
  and tracing is just disabled.

## Setup

```bash
# 1. Backend deps
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt

# 2. Local Postgres
cd ..
docker compose up -d

# 3. Environment variables
cd backend
copy .env.example .env
notepad .env
# Fill in: OPENAI_API_KEY, SERPAPI_API_KEY. DATABASE_URL is already correct
# for the docker-compose Postgres above. JWT_SECRET_KEY needs any random
# value (e.g. `python -c "import secrets; print(secrets.token_hex(32))"`).
# Leave the LANGFUSE_* lines blank to skip tracing.

# 4. Create the users table
docker exec -i flight-assistant-db psql -U flightapp -d flight_assistant < schema.sql

# 5. Build the airport semantic-search index (reads data/airports.csv, calls
# the OpenAI embeddings API, writes data/airport_index.npz - a few minutes
# and a small one-time API cost; not committed, so run this once per clone)
.venv\Scripts\python.exe scripts\build_airport_index.py

# 6. Frontend deps
cd ..\web
npm install
```

`.env` is gitignored — your keys and the DB connection string never get
committed. The Postgres credentials in `docker-compose.yml`/`.env.example`
are throwaway local-dev values; never reuse them for a real deployment.

## Run

Two servers, both need to be running:

```bash
# Backend (API + WebSocket) - from backend/
.venv\Scripts\activate
uvicorn main:app --reload --port 8000

# Frontend - from web/, in a separate terminal
npm run dev
```

Open **http://localhost:5173** — that's the whole app (landing page, sign
up/in, dashboard). The backend on `:8000` is API-only; visiting it directly
just returns a JSON health check.

(If you ever stop the Postgres container, start it again with
`docker compose up -d` from the project root before running the backend.)

## Project layout

```
backend/
  main.py            FastAPI app: CORS, auth routes, the chat WebSocket
  auth.py            JWT issue/verify
  auth_routes.py      /api/auth/register, /login, /me (GET + PATCH)
  users.py           Postgres-backed user accounts (bcrypt)
  airport_data.py    shared CSV loader (data/airports.csv)
  airport_lookup.py  IATA/city code lookup tool - in-memory + semantic search
  flight_search.py   search_flights / get_booking_link tools, flight-card builders
  tracing.py         optional Langfuse wiring
  schema.sql         users table
  data/airports.csv           source airport/city data
  data/airport_index.npz      generated embeddings index (gitignored)
  scripts/build_airport_index.py   one-time CSV -> embeddings index builder
web/
  src/pages/         Landing, Login, Register, Dashboard
  src/components/     Sidebar, ChatPanel, FlightCard, auth dialog, shadcn/ui primitives
  src/lib/           api client, auth context, flight-card formatting helpers
docker-compose.yml   local Postgres (user accounts only)
```

## Next steps

- Let the user pick a different outbound leg for round trips (currently
  only the top-ranked one is searched).
- Mobile responsiveness hasn't been specifically tested.
- Persist chat history across a page reload (currently in-memory per
  WebSocket connection only).
- If `backend/data/airports.csv` ever changes, re-run
  `scripts/build_airport_index.py` to rebuild the embeddings index (it
  overwrites `data/airport_index.npz`, safe to re-run).
