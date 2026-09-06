# FlyScout — Frontend

React + Vite + Tailwind + shadcn/ui. This is the whole frontend for
FlyScout — landing page, JWT-gated login/register, and the chat dashboard
all live here. See the [project root README](../README.md) for the full
architecture, backend setup, and how to run both servers together.

## Structure

```
src/
  pages/         Landing, Login, Register, Dashboard
  components/    Sidebar, ChatPanel, FlightCard, EditProfileDialog,
                 shadcn/ui primitives under components/ui/
  lib/
    api.ts       axios client + typed calls to the backend's /api/auth/*
    auth.tsx     AuthProvider/useAuth - JWT storage, login/register/logout
    flights.ts   flight-card formatting (price/date/duration helpers)
    theme.ts     dark/light mode persistence
```

## Run

```bash
npm install
npm run dev
```

Opens on **http://localhost:5173**. Needs the backend running too (see the
[project root README](../README.md)) — the dev server proxies nothing
itself; `src/lib/api.ts` and `ChatPanel.tsx` talk to `VITE_API_BASE_URL`
directly (defaults to `http://127.0.0.1:8000`, set in `.env.development`).

Can also run in Docker (a static build served by nginx - see `Dockerfile`)
as part of the project root's `docker-compose.yml`; see the "run in Docker"
section of the [project root README](../README.md).

## Notable implementation details

- **Chat state bug (fixed, worth knowing about)**: don't mutate a `ref`
  inside a `setState` updater function. React (in StrictMode) invokes
  updater functions twice; a side effect in one leaks into the other,
  which silently dropped every assistant message here until it was found.
  See the comment in `ChatPanel.tsx`'s `onmessage` handler.
- **Enter-to-submit** is handled explicitly via `onKeyDown` +
  `form.requestSubmit()`, not left to the browser's implicit form
  submission - more reliable across input methods.
- **Round-trip flight cards**: the backend auto-picks the top-ranked
  outbound leg (shown as a non-bookable summary card via
  `<FlightCard variant="outbound-summary">`); the numbered, bookable cards
  are the return options, each already priced for the full round trip.

## Build tooling

Scaffolded with Vite's `react-ts` template. Linting is via
[Oxlint](https://oxc.rs) (`npm run lint`); no additional type-aware rules
configured beyond the template defaults.
