# FlyScout — Flight Booking Assistant

An AI flight-search assistant: chat naturally about a trip, get real Google
Flights results back as rich cards (airline logos, times, live prices),
click through to book on the real seller's own site. Built on the
[OpenAI Agents SDK](https://openai.github.io/openai-agents-python/).

- **`backend/`** — FastAPI, API-only (JWT auth + one WebSocket for chat).
- **`web/`** — the frontend: React + Vite + Tailwind + shadcn/ui. This is
  the only frontend — landing page, login/register, and the chat dashboard
  all live here.

## Architecture

- **Chat**: each browser tab opens one `Agent` (OpenAI Agents SDK) + an
  in-memory `SQLiteSession` over a WebSocket (`/api/ws/chat?ticket=<single-use ticket>`, see
  *WebSocket auth* below - the JWT itself never goes in the URL),
  so conversation context is kept turn to turn for that tab.
- **Chat history** ([backend/chats.py](backend/chats.py), [backend/chats_routes.py](backend/chats_routes.py)):
  transcripts (text + flight-card results) are persisted to Postgres per
  chat, so the sidebar can list past chats and a page reload (the active
  chat lives in the URL, `/dashboard/<chat-id>`) restores one. This is
  **display-only** - it's never read back into the agent's own context.
  Flight prices, availability, and Google's booking tokens are all live and
  go stale within minutes, so a fresh `SQLiteSession` + tool-call state is
  built for every WebSocket connection regardless of which chat it's
  attached to; reopening an old chat shows you what happened, but a new
  message there always triggers a real re-search rather than answering
  from (possibly stale) memory.
- **Preferences** ([backend/preferences.py](backend/preferences.py), [backend/preferences_routes.py](backend/preferences_routes.py)):
  durable per-user settings - max stops, cabin class, preferred/avoided
  airlines, a budget ceiling, plus freeform notes for anything Google
  Flights has no filter for (seat type, meal preference, ...) - backed by
  a one-row-per-user `user_preferences` table. **Unlike chat history
  above, this IS safe to read back into the agent's own context** every
  connection: a preference like "prefers non-stop" doesn't go stale the
  way a price or booking token does. Two ways to change them:
  conversationally (the `save_preference` tool, triggered by durable
  language like "always"/"only"/"in general" - a partial merge, so
  mentioning one preference never clears the others) or via the settings
  dialog (`PUT /api/preferences`, always a full replace - the only way to
  actually clear a preference back to "none"). Either way, they're
  **never applied to a search automatically** - `search_flights` only
  ever uses what's explicitly passed as an arg, and the agent is
  instructed to apply a saved preference only when the user explicitly
  asks (their own words, or the exact phrase sent by the "Apply my
  preferences" button above the message box).
- **Tools available to the agent**:
  - `lookup_airport_code` ([backend/airport_lookup.py](backend/airport_lookup.py)) — resolves free text
    ("New York", "JFK", "san fran") to a real IATA code from an in-memory
    index built off `data/airports.csv`: exact match first, then a semantic
    (OpenAI-embeddings) fallback for typos/partial/colloquial names ("tokio"
    → Tokyo, "san fran" → San Francisco). No database involved - the
    embeddings index is a local file built by `scripts/build_airport_index.py`.
    Startup fingerprints the CSV against the index and refuses to boot (with
    an explicit message) if they've drifted apart, rather than silently
    serving stale semantic matches. Ambiguous names (e.g. "Santiago") come
    back as multiple candidates for the model to ask about, rather than
    guessing.
  - `search_flights` / `select_outbound_flight` / `get_booking_link` /
    `get_reseller_options` ([backend/flight_search.py](backend/flight_search.py)) — real flights via
    SerpAPI's Google Flights engine, one-way and round-trip. Booking links
    resolve to the *actual* vendor's own booking page (via a server-side
    redirect-resolution step); nothing here ever processes a payment or
    completes a purchase.
  - `save_preference` ([backend/preferences.py](backend/preferences.py)) — saves a DURABLE travel
    preference the user just stated in chat (a partial merge - only the
    field(s) actually mentioned). Never applied to a search automatically;
    see "Preferences" above for when it is.
- **No flight listing goes through the model's text response.** Times,
  prices, and booking links are sent to the frontend as structured card
  data over the WebSocket (a `{"type": "flights", ...}` message); the model
  only writes a short intro sentence. This is deliberate — early on, the
  model would paraphrase/duplicate the card data into prose despite prompt
  instructions not to, so the card data was removed from what it even sees.
- **Round trips**: Google Flights (and SerpAPI) commit to one outbound leg
  before it'll search RETURN options priced against it. `search_flights`
  shows all the outbound options as selectable cards (`{"type":
  "outbound_options", ...}`) and stops there - clicking Select sends a
  structured chat message the model recognizes, triggering
  `select_outbound_flight` to search returns priced against that specific
  choice. Showing the outbound choices costs nothing extra (they're already
  in `search_flights`'s own response); only the user's actual pick costs a
  further SerpAPI call.
- **Compare sellers**: SerpAPI's `booking_options` response for one
  itinerary is a LIST, not a single offer - the exact same flight is often
  bookable through the airline itself AND several real OTAs, at different
  prices, and NOT sorted by price. `search_flights`/`select_outbound_flight`
  already fetch this list (once per shown itinerary) to resolve each card's
  own link, and now pick the genuinely cheapest offer for it rather than
  just the first one SerpAPI listed. `get_reseller_options` shows the rest,
  cheapest first, each with its own real logo (also already in that same
  response) - triggered by the "Compare sellers" button on every card, costs
  **zero extra SerpAPI calls** (the data's already fetched; only real
  redirect-link resolution against Google's own click-redirector happens on
  demand, capped at the cheapest `_MAX_RESELLERS` so a 20-seller flight
  doesn't mean 20 redirect requests for one click).
- **Auth**: real JWT auth against a Postgres `users` table (bcrypt-hashed
  passwords) - see [backend/auth.py](backend/auth.py), [backend/auth_routes.py](backend/auth_routes.py), [backend/users.py](backend/users.py).
  - **Revocable tokens**: each JWT carries the user's `token_version` and a
    unique `jti`, and every request checks both against the database (one
    primary-key lookup). Two ways to end a session, both effective at once:
    - **Sign out** revokes just that sign-in (its `jti` goes into the
      `revoked_tokens` table until it would have expired anyway, then is
      pruned) - so a token copied out of browser storage is dead too, and the
      user's other devices stay signed in. The browser clears itself locally
      even if that request fails.
    - **Sign out of all devices** (`POST /api/auth/logout-all`, a button in
      Edit profile) bumps the version, which invalidates every outstanding
      token; a deleted user's tokens stop working too.
    - An **open chat** re-checks its sign-in before every message, so after
      either kind of sign-out the next message gets "Your session has ended"
      and the socket closes (code `4401`) - nothing is spent. A turn already
      running at that moment finishes. This works across workers, since the
      check is against the database. Tokens issued before `jti` existed can't
      be revoked one at a time (they obey sign-out-everywhere and expire
      within a week).
  - **Email verification**: registering emails a one-time link
    (`/verify-email#token=...`, valid 24 hours). The token is a random string
    stored only as a SHA-256 hash, single use, and in the URL *fragment* so it
    never reaches server logs. Nothing is blocked while an address is
    unverified - the dashboard just shows a banner with a "Resend email"
    button (3 per hour per user; asking again kills the previous link).
  - **Password reset**: "Forgot password?" on the sign-in page emails a link
    (`/reset-password#token=...`, valid 1 hour, single use, same hashed-token
    machinery as verification). `POST /api/auth/forgot-password` answers `204`
    whether or not the address has an account, and sends in a background task,
    so neither the reply nor its timing reveals who is registered. Setting the
    new password bumps the token version, so every existing session ends
    (the user signs in again), and marks the email verified - reading the
    message proves the address is theirs.
  - **Requiring a verified email** (optional): set `REQUIRE_VERIFIED_EMAIL=1`
    and an unverified account's chat messages are answered with a "confirm your
    email" notice instead of running, so unverified sign-ups can't spend
    OpenAI/SerpAPI quota. Off by default - turning it on blocks every existing
    unverified account until they use the emailed link. It re-reads the account
    each message, so verifying in another tab unblocks an open chat.
  - **Known trade-off**: registering with a taken email answers `409`, which
    reveals that the address has an account. Hiding that would mean not signing
    people in at registration (verify first, then sign in), a bigger change to
    the sign-up flow; the reset, change-email and delete flows don't leak this.
  - **Change email** (`POST /api/auth/change-email`, in Edit profile): asks
    for the password, then emails a one-hour link to the *new* address. The
    account keeps its current email until that link (`/confirm-email-change`)
    is opened; the new address then counts as verified and the *old* address
    gets a "your email was changed" notice. If the new address already has an
    account the answer is still `204` and nothing is sent, so the form can't be
    used to probe who is registered.
  - **Change password** (`POST /api/auth/change-password`, in Edit profile):
    asks for the current password (a wrong one is a `403` and limited to 5 per
    15 min per user), then bumps the token version - every other device is
    signed out, and this one is handed a fresh token so it stays in. The
    address on file gets a "your password was changed" email.
  - **Account deletion** (`POST /api/auth/delete-account`, "Delete account" in
    Edit profile): re-asks for the password, then deletes the user row, and
    the schema's `ON DELETE CASCADE` takes their chats, messages, preferences
    and pending email links with it. Every token dies with the row (other
    devices get a 401; an open chat closes at its next message), and the
    email can register again. A wrong password is a `403`, not a `401`, since
    the frontend reads any 401 as "your session ended" and signs out. Wrong
    passwords are limited to 5 per 15 min per user, so a stolen session can't
    brute-force the password through this door. A short "your account was
    deleted" email goes to the address on file, so a deletion by someone else
    isn't silent.
  - **Email delivery** ([backend/email_service.py](backend/email_service.py))
    goes through [Brevo](https://www.brevo.com)'s transactional API: set
    `BREVO_API_KEY`, `EMAIL_FROM_ADDRESS` (a sender verified in Brevo) and
    `APP_URL` (the frontend's address, for the links) in `backend/.env`. With
    no key set nothing is sent and the message - link included - is logged,
    which is how to try the flows locally. A Brevo failure is logged, never
    surfaced: emails go out as background tasks.
  - **WebSocket auth**: the JWT never goes in the WebSocket URL (URLs end up
    in logs). The frontend first calls `POST /api/auth/ws-ticket` for a
    30-second, single-use ticket and connects with `?ticket=`. Tickets live in
    Redis when `REDIS_URL` is set (redeemed with one atomic `GETDEL`, so a
    ticket works exactly once even across workers), else in backend memory.
- **Rate limiting** ([backend/rate_limit.py](backend/rate_limit.py)): sliding-window
  limits. Every chat message can spend OpenAI and SerpAPI quota, and login
  would otherwise allow unthrottled password guessing. Over a limit the API
  answers `429` with a `Retry-After` header, and the chat replies with an error
  notice and keeps the socket open.
  - Sign-in: 10 attempts per 5 min per IP, and 5 *failed* attempts per 15 min
    per (IP, email) - keyed on the pair so a stranger can't lock someone out
    of their own account. Registration: 5 per hour per IP. Verification-link redemption: 20 per hour per IP.
    Password reset: 10 requests per hour per IP and 3 per address (counted
    for unknown addresses too, so the limit can't be used to probe), and 20
    reset attempts per hour per IP. WebSocket tickets:
    30 per minute per user.
  - Chat, per user: 15 messages per minute and 200 per day, messages over
    2,000 characters refused, and at most 5 open sockets per backend process
    (close code `4429`). These are tunable via `CHAT_MESSAGES_PER_MINUTE`,
    `CHAT_MESSAGES_PER_DAY`, `CHAT_MAX_MESSAGE_CHARS` and
    `CHAT_MAX_SOCKETS_PER_USER` in `backend/.env`.
  - Behind a reverse proxy set `TRUST_PROXY_HEADERS=1` so the real client IP is
    read from `X-Forwarded-For` - only if the proxy overwrites that header, or
    callers could spoof their way past the per-IP limits.
  - A distributed attack from many IPs gets under per-IP limits by design;
    that needs a firewall or CDN in front of the app, not app code.
- **Shared state: Redis or memory** ([backend/shared_state.py](backend/shared_state.py)):
  rate-limit counters and the single-use WebSocket tickets live in Redis when
  `REDIS_URL` is set (`docker compose up -d redis`), so they hold across every
  backend worker and survive restarts - five failed sign-ins split across two
  workers still lock the account. Without `REDIS_URL` they live in the
  process's own memory, which is fine for one worker but resets on restart.
  If Redis is configured but goes down, each call falls back to in-memory
  counting (logged, at most once a minute) instead of failing or switching the
  limits off, and it rejoins Redis on its own when it's back. Redis only ever
  sees hashed keys - never an IP address, email or ticket in plaintext. The
  per-process socket cap is the one limit that stays per worker; the message
  limits that actually cost money are global.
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
  it burns through quota faster than it looks. A round trip's outbound
  search is 1 call regardless of how many options are shown; picking one
  (`select_outbound_flight`) costs up to 6 more (1 return search + up to 5
  booking-link resolutions) - so it's the same total shape as a one-way
  search, just deferred until the user actually picks an outbound.
  Clicking "Compare sellers" on any card (`get_reseller_options`) costs
  **nothing extra** against this quota - see "Compare sellers" under
  Architecture.
- **Docker** — for local Postgres (and optionally Redis, see "Shared state" under Architecture) ([docker-compose.yml](docker-compose.yml) at the project root); optionally the backend and frontend too, see "run everything in Docker" below.
- **Node.js** — for the `web/` frontend (unless you're running it via Docker instead).
- **Langfuse account** (optional) — free at [cloud.langfuse.com](https://cloud.langfuse.com). Skip it
  and tracing is just disabled.

## Setup

```bash
# 1. Backend deps
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt

# 2. Local Postgres (just this one service - see "run everything in
# Docker" below if you want the backend/frontend containerized too)
cd ..
docker compose up -d postgres        # add redis for shared rate limits: docker compose up -d postgres redis

# 3. Environment variables
cd backend
copy .env.example .env
notepad .env
# Fill in: OPENAI_API_KEY, SERPAPI_API_KEY. DATABASE_URL is already correct
# for the docker-compose Postgres above. JWT_SECRET_KEY needs any random
# value (e.g. `python -c "import secrets; print(secrets.token_hex(32))"`).
# Leave the LANGFUSE_* lines blank to skip tracing. Email (BREVO_API_KEY,
# EMAIL_FROM_ADDRESS, APP_URL) can stay blank locally: emails are logged instead.

# 4. Create the tables (safe to re-run - also how an existing database picks
# up newer columns, e.g. users.token_version)
docker exec -i flyscout-db psql -U flightapp -d flight_assistant < schema.sql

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
`docker compose up -d postgres` from the project root before running the
backend.)

### Tests

```bash
# Backend - from backend/
pip install -r requirements-dev.txt
pytest                 # add --cov for the coverage report

# Frontend - from web/
npm test                 # Vitest + Testing Library (jsdom)
npm run test:coverage    # with a coverage report (HTML in web/coverage/)
```

- **Backend** (`backend/tests/`): the flight tools with SerpAPI stubbed, the
  airport lookup (exact tiers, semantic fallback, startup staleness guards),
  auth/revocation/tickets, rate limits, the chat loop, and the Postgres-backed
  stores and REST routes. SerpAPI, OpenAI and the redirect step are always
  stubbed - no keys or quota needed.
- **Database tests** run against a throwaway `flyscout_test` database that
  the suite creates from `schema.sql` and drops afterwards - never your dev
  data. They use `TEST_DATABASE_URL`, else `DATABASE_URL` (env or
  `backend/.env`), so `docker compose up -d postgres` is all they need. With
  no Postgres reachable they are **skipped** (shown as `s`), not failed.
- **Coverage** is ~99% (line + branch) and CI fails below the floor in
  `backend/.coveragerc`. It includes the app's real startup/shutdown against the
  throwaway database, and the optional tracing setup.
- **Frontend** (`web/src/**/*.test.ts(x)`, ~97% line coverage, CI-enforced
  floor in `web/vite.config.ts`): every page, the sidebar, both dialogs, the
  flight card, the auth provider (session restore, 401 sign-out), `ChatPanel`
  driven through a fake WebSocket (streaming, tickets, reconnect backoff),
  `Dashboard`'s panel-remount logic, the API client, and the landing-page
  animation components. shadcn/ui primitives in `components/ui/` are excluded.
- **CI** (`.github/workflows/ci.yml`): every push and pull request runs the
  backend suite against a Postgres service, and the web lint, type-check,
  tests and build.

### Agent evals

The tests above stub the model out; these run the real one (`backend/evals/`)
to catch a prompt or model change that quietly breaks a behaviour.

```bash
# from backend/
python -m evals.run            # Langfuse experiment on the "flyscout-agent" dataset
python -m evals.run --local    # same cases and scores, nothing sent to Langfuse
```

SerpAPI, the booking redirect and Postgres are stubbed and "today" is fixed, so
a run costs only OpenAI calls. The cases live in `evals/cases.py`; the scores
are deterministic (`evals/scorers.py`), except three judged by a stronger model
(`evals/judge.py`): invented details, tone, and retelling the result cards. After
editing a judge prompt, run `python -m evals.judge` to check it on known examples. The command exits 1 if under 90% of
cases pass (`--min-pass`). Model output varies between runs, so compare a few
runs before reading much into one failure. Not part of CI.

### Or: run everything in Docker

`docker-compose.yml` has all four pieces - `postgres`, `redis`, `backend`
([backend/Dockerfile](backend/Dockerfile)), and `frontend`
([web/Dockerfile](web/Dockerfile), a static build served by nginx) - if you'd
rather not run Python or Node locally at all. Both app images bake in
whatever's on disk at build time, so do steps 1-5 above first (`backend/.env`
filled in, and the semantic-search index built) if you haven't, then:

```bash
docker compose up -d --build   # builds+starts all four containers
```

Open **http://localhost:5173** same as the non-Docker flow - that port now
serves the nginx-hosted frontend instead of the Vite dev server. The
backend container reads `backend/.env` the same as running it directly
(`OPENAI_API_KEY`, `SERPAPI_API_KEY`, `LANGFUSE_*`, etc.) - except
`DATABASE_URL`, which docker-compose overrides to point at the `postgres`
*container* (`postgres:5432`) instead of `localhost:5432`, since `localhost`
inside the backend container isn't the host machine.

Langfuse itself stays exactly as before - it's Langfuse Cloud, just two API
keys in `.env`, no container of its own needed.

Rebuild after changing backend or frontend code:

```bash
docker compose up -d --build backend
docker compose up -d --build frontend
```

Logs / stop:

```bash
docker compose logs -f backend    # or: frontend, postgres, redis
docker compose down                # stops all four, keeps the DB and Redis volumes
```

Mix-and-match works too - e.g. `docker compose up -d postgres backend` plus
`npm run dev` in `web/` if you want to iterate on the frontend with hot
reload while the backend runs in Docker.

### Security headers and the Content-Security-Policy

The login token is kept in the browser's `localStorage`, so the main risk to it
is a script running on the page. Two layers guard against that:

- **Nothing untrusted becomes a link.** Booking and seller URLs (from the server
  and from stored chat history) and links in the assistant's replies are only
  ever rendered when they are absolute `http(s)` URLs - never `javascript:`,
  `data:` or relative ones (`web/src/lib/safeUrl.ts`). The backend refuses such a
  redirect before it ever reaches the browser. Raw HTML in replies is never
  rendered.
- **The frontend container sends a strict CSP and security headers**
  (`web/nginx.conf.template`): only the app's own scripts run (no inline, no
  eval), no inline styles, the page may talk only to itself and your API, and it
  can't be framed. So even a script that slipped in could not run or ship the
  token to another host. The tests in `web/tests/deploy.test.ts` pin this down.

The policy names the API's address, which differs per deployment, so set
**`API_ORIGIN`** on the frontend container to the backend's public origin *as
the browser reaches it* - it must match `VITE_API_BASE_URL` from the build
(the WebSocket address is derived from it). The default is the local setup.

```bash
# docker-compose: reads API_ORIGIN from your shell or a .env next to the compose file
API_ORIGIN=https://api.example.com docker compose up -d frontend
# plain docker
docker run -e API_ORIGIN=https://api.example.com -p 80:80 flyscout-web
```

These headers come from nginx, so they apply to the Docker image, not to the
Vite dev server. `Strict-Transport-Security` belongs on whatever terminates TLS
in front of the container. The planned next step for the token itself is an
`httpOnly` cookie (JavaScript couldn't read it at all), which depends on serving
the app and API from the same site - best decided once the domain is known.

### Link previews (Slack, iMessage, X, WhatsApp)

`web/index.html` carries the title, description and Open Graph basics, and
`web/public/og-image.png` (1200x630) is the preview image. Crawlers need an
**absolute** URL for the image and the page, which only exists once you have a
domain - so those tags (`og:image`, `og:url`, `canonical`, `twitter:image`, and
the large X card) are added at build time from `VITE_SITE_URL`, and are simply
absent when it isn't set (nothing is ever guessed):

```bash
VITE_SITE_URL=https://flyscout.example npm run build      # from web/
VITE_SITE_URL=https://flyscout.example docker compose up -d --build frontend
```

Check the result with the platforms' own tools (e.g. Facebook's Sharing Debugger
or LinkedIn's Post Inspector) once it's live. The image is generated from the
app's own font and brand by `web/scripts/generate-og-image.py` - re-run it if
the branding changes.

## Project layout

```
backend/
  main.py            FastAPI app: CORS, auth routes, the chat WebSocket
  agent.py           builds the Agent - instructions, model, tool wiring
  auth.py            JWT issue/verify/revoke, single-use WebSocket tickets
  rate_limit.py      sliding-window limiters + the app's limits (see Architecture)
  shared_state.py    memory/Redis backends for rate-limit counters and WS tickets
  auth_routes.py      /api/auth/register, /login, /me (GET + PATCH), /verify-email, /resend-verification, /forgot-password, /reset-password, /change-email, /confirm-email-change, /change-password, /delete-account, /ws-ticket, /logout, /logout-all
  email_service.py   transactional email through Brevo (verification, reset, email/password change and deletion notices)
  users.py           Postgres-backed user accounts (bcrypt)
  chats.py           Postgres-backed chat history (display-only - see Architecture)
  chats_routes.py    /api/chats, /api/chats/{id}/messages
  preferences.py     save_preference tool, Preferences/PreferenceStore (see Architecture)
  preferences_routes.py /api/preferences (GET, PUT) - the settings-dialog side
  airlines.py        airline names -> the IATA codes the search filters need
  airport_data.py    shared CSV loader (data/airports.csv)
  airport_lookup.py  IATA/city code lookup tool - in-memory + semantic search
  flight_search.py   search_flights / select_outbound_flight / get_booking_link /
                     get_reseller_options tools, flight-card builders
  tracing.py         optional Langfuse wiring
  evals/             agent evals: cases, stubs, scorers, Langfuse experiment runner
  schema.sql         users, email_tokens, revoked_tokens, chats, chat_messages, user_preferences tables
  data/airports.csv           source airport/city data
  data/airport_index.npz      generated embeddings index (gitignored)
  scripts/build_airport_index.py   CSV -> embeddings index builder - re-run whenever
                                    airports.csv changes; airport_lookup.py detects a
                                    stale index at startup and refuses to boot with an
                                    explicit message telling you to re-run this
web/
  src/pages/         Landing, Login, Register, Dashboard
  src/components/     Sidebar, ChatPanel, FlightCard, PreferencesDialog, auth dialog, shadcn/ui primitives
  src/lib/           api client, auth + toast providers (and their hooks), flight-card formatting helpers
  Dockerfile         build the Vite app, serve it via nginx
  nginx.conf         SPA fallback (routes like /login -> index.html)
docker-compose.yml   postgres + redis + backend + frontend
```
