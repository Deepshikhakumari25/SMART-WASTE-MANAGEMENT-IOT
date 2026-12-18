# Frontend — Smart Waste Dashboard

React 19 + TypeScript + Vite single-page dashboard for the Smart Waste
Management & Bin Level Detection System.

## Stack

- React 19.3, TypeScript ~5.9, Vite 8.4
- React Router 7 (client-side routes: `/`, `/bins`, `/bins/:binId`, `/live`,
  `/alerts`, `/analytics`, `/map`, `/settings`, `*` → not found)
- Recharts 3.11 (fill trends, waste generation, per-bin series, comparisons)
- Leaflet 1.9 + react-leaflet 5 with OpenStreetMap tiles (Smart City Map)
- lucide-react icons
- Tests: Vitest 5 + Testing Library 16 + jsdom 31

## Getting started

From this directory:

```powershell
npm install
npm run dev
```

The dev server binds `127.0.0.1` on the port from `VITE_DEV_PORT` in the
repository root `.env` (default `5173`; this workspace's local `.env` uses
`5180` because 5173 was occupied on the host). `/api` requests are proxied to
`VITE_API_PROXY_TARGET` (default `http://127.0.0.1:8000`; local `.env` uses
`http://127.0.0.1:8010`).

### Environment variables (root `.env`)

Only `VITE_*` variables are exposed to browser code (`vite.config.ts` uses
`loadEnv(mode, rootDir, '')`).

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_URL` | `/api` | Browser-facing API base path used by `api/client.ts`. |
| `VITE_API_PROXY_TARGET` | `http://127.0.0.1:8000` | Where the Vite dev/preview server forwards `/api`. |
| `VITE_DEV_PORT` | `5173` | Dev server port (auto-increments if busy unless changed). |

### Scripts

| Script | Description |
| --- | --- |
| `npm run dev` | Start Vite dev server with `/api` proxy. |
| `npm run build` | `tsc --noEmit && vite build` — type-check and production bundle in `dist/`. |
| `npm run preview` | Preview the production build on `127.0.0.1:4173` with the same `/api` proxy. |
| `npm test` | Run the Vitest suite once (82 tests). |
| `npm run test:watch` | Watch mode. |
| `npm run test:coverage` | Coverage run (requires `@vitest/coverage-v8` if not installed). |
| `npm run typecheck` | `tsc --noEmit`. |

## Pages

| Route | Component | Behaviour |
| --- | --- | --- |
| `/` | `OverviewPage` | KPI stat cards (bins, online/offline, average fill, readings, alerts, collections), stacked bar of bins by status, "Needs attention" list sorted by severity, active alerts card, predicted collections card. |
| `/bins` | `BinsPage` | Search by bin ID/location, status and simulated/hardware filters, data table with fill bars and active alert counts, "Register a bin" modal (`POST /api/bins`) with inline validation and API error display. |
| `/bins/:binId` | `BinDetailPage` (lazy) | Current fill level, active alerts, time-to-full prediction, manual collection form (`POST /api/bins/{id}/collections`), bin profile, fill history chart, collection records. Shows not-found/error state for unknown bins. |
| `/live` | `LiveMonitorPage` | Auto-refreshing live tiles per bin with status filter chips, live pulse indicator (telemetry within 15 s), critical alert chips, and a "Latest telemetry events" table from `GET /api/readings`. |
| `/alerts` | `AlertsPage` | Active / resolved / all tabs, filters by bin, alert type and acknowledgement, acknowledge button (`POST /api/alerts/{id}/acknowledge`), pagination (`page`, `page_size`), status badges. Acknowledging keeps the alert active until telemetry/collection resolves it. |
| `/analytics` | `AnalyticsPage` (lazy) | Controls for trend period (days) and prediction window (hours) / bin, daily fill trend chart, waste-generation estimate, per-bin series, comparison table and predictions table with state badges (`PREDICTED`, `INSUFFICIENT_DATA`, `NOT_FILLING`, `ALREADY_FULL`, `NO_DATA`) and methodology note ("not machine learning"). |
| `/map` | `MapPage` (lazy) | Leaflet + OpenStreetMap map with markers coloured by bin status, legend, popups with fill/status and a side list; selecting a bin focuses the map; loading/error/empty states. |
| `/settings` | `SettingsPage` | Refresh interval preference (3 s / 5 s / 10 s / 30 s / Paused, default 5 s), read-only runtime config from `GET /api/config`, status thresholds, service health from `GET /api/health`, API/docs links and about section. |

Every data page handles **loading**, **empty** and **error** states (with a
retry action) through shared components in `components/StateViews.tsx`.
Simulated data is labelled in the top bar by `DataModeBadge`
(`Simulation mode` / `Hardware data` / `Mixed data mode`).

## Implementation notes

- `src/api/client.ts` — typed `apiGet`/`apiPost` wrapper with `AbortSignal`
  support and normalised error messages; `src/api/endpoints.ts` contains one
  typed helper per backend route; `src/api/types.ts` mirrors backend schemas.
- `src/hooks/useResource.ts` — polling loader (`useResource(loader, refreshMs,
  deps)`): aborts in-flight requests on unmount/dependency change, skips
  polling while the tab is hidden, refreshes immediately on manual reload.
  `secondaryPollMs(refreshMs, floorMs)` keeps slower background resources from
  polling faster than intended and disables secondary polling entirely when
  the user selects Paused (0).
- `src/context/SettingsContext.tsx` — persists `{ refreshMs }` in
  `localStorage` under `smartwaste.settings.v1`; invalid values fall back to
  5000 ms. Paused stops all automatic polling; manual refresh buttons remain.
- Code splitting: `AnalyticsPage`, `BinDetailPage` and `MapPage` are loaded via
  `React.lazy` behind `Suspense` in `Layout`; an `ErrorBoundary` keyed by
  pathname isolates page crashes.
- `components/Modal.tsx` — accessible modal with Escape/backdrop close, focus
  handling and a ref-stable close callback so typing in modal forms is not
  interrupted by focus resets on parent re-render.
- Responsive layout: collapsible sidebar on small screens, wrapping stat/card
  grids, horizontally scrollable tables, and a responsive map/list split.
- Accessibility: semantic landmarks, labelled controls, `aria-label`s on
  region sections, visible focus styles.

## Tests

```powershell
npm test
```

Last recorded run: **6 test files, 82 tests passed** (~25 s):

| File | Tests | Focus |
| --- | --- | --- |
| `src/test/pages.test.tsx` | 30 | Routing and each page: loading/empty/error/success, filters, pagination, register-bin modal, acknowledge, manual collection, settings persistence, live/analytics/map pages. |
| `src/test/components.test.tsx` | 13 | Modal focus/escape/backdrop, pagination, error boundary, badges, state views, fill bar. |
| `src/test/hooks.test.tsx` | 12 | `useResource` polling, abort on unmount, hidden-tab pause, error/reload; `secondaryPollMs`; settings context. |
| `src/test/apiClient.test.ts` | 10 | URL/query building, JSON parsing, error normalisation, abort handling. |
| `src/test/telemetry.test.ts` | 9 | Status/band helpers, freshness/live pulse, sorting/formatting. |
| `src/test/format.test.ts` | 8 | Date/number/percentage/duration formatting. |

Tests mock the backend with an in-memory handler (`src/test/mockApi.ts`) that
mirrors the real API semantics (acknowledgement does not resolve; manual
collection resets alerts; unique bin fields; manual per-key failure injection);
network polling is disabled or set to `refreshMs: 5000` where a test drives
multiple refresh cycles. Page tests mount the full routed app inside
`MemoryRouter` (`src/test/render.tsx`).

Production build (`npm run build`): TypeScript type-check passes and Vite emits
the code-split bundle in `dist/` with separate lazy chunks for analytics
(`AnalyticsPage`, shared `LineChart` dependency), bin detail and map.

## Limitations

- Live updates use **HTTP polling** (default every 5 s) rather than
  WebSockets/SSE; polling pauses when the tab is hidden or the user selects
  Paused.
- There are no browser end-to-end tests (Playwright/Cypress); the Vitest suite
  runs in jsdom against a mocked API, while full-stack behaviour is covered by
  `tests/system/` against the real backend, database and broker.
- The map uses OpenStreetMap public tiles, which require internet access in the
  browser.
- No authentication/authorisation UI; the dashboard assumes a trusted local
  network as described in the deployment guide.
