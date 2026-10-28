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
                 PreferencesDialog, ProtectedRoute, ThemeToggle,
                 shadcn/ui primitives under components/ui/
  lib/
    api.ts       axios client + typed calls to the backend's /api/*
    auth.tsx     AuthProvider - JWT storage, login/register, logout (revokes the
                 token server-side, never blocking on it), sign out everywhere,
                 drops the session on a 401
    auth-context.ts  AuthContext + useAuth (split out so auth.tsx only
                 exports a component - keeps Vite fast-refresh working)
    toast.tsx / toast-context.ts  same split for the toast provider/useToast
    flights.ts   flight-card formatting (price/date/duration helpers)
    safeUrl.ts   the only way a server/model-provided URL becomes a link (http(s) only)
    theme.ts     dark/light mode persistence
vite-plugins/    site-meta.ts - injects the absolute-URL link-preview tags at build time
tests/           deploy.test.ts - guards the nginx CSP/security headers and entrypoint script
nginx.conf.template  rendered at container start (envsubst): SPA fallback + security headers
docker-entrypoint.d/ 16-api-origins.envsh - derives the WebSocket origin from API_ORIGIN
scripts/         generate-og-image.py - regenerates public/og-image.png + the touch icon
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
- **Round-trip flight cards**: a search first shows the outbound options as
  selectable cards (`<FlightCard variant="outbound-option">`); picking one
  sends a structured chat message, and the backend then returns the
  numbered, bookable return options - each already priced for the full
  round trip - under a non-bookable summary of the chosen outbound
  (`variant="outbound-summary"`).
- **Chat socket auth**: `ChatPanel` asks `POST /api/auth/ws-ticket` for a
  single-use ticket before every connect (including auto-reconnects) and
  opens the socket with `?ticket=` - the JWT never goes in the URL.

## Build tooling

Scaffolded with Vite's `react-ts` template. Linting is via
[Oxlint](https://oxc.rs) (`npm run lint`); no additional type-aware rules
configured beyond the template defaults.
