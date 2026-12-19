# End-to-End (Playwright) Testing

Browser tests for the Smart Waste dashboard and API. They run against a
**completely isolated stack**, never against your development servers or
database.

- Backend: `http://127.0.0.1:8012`
- Frontend (Vite): `http://127.0.0.1:5181`
- Database: `smartwaste_e2e` (PostgreSQL, reset and re-seeded on every run)

Your own services are untouched: the development backend stays on `8011`, the
development frontend on `5180`, and unrelated projects (for example the Smart
Home Energy Monitoring System on `8010`) are never stopped or modified.

## Prerequisites

- Docker Desktop with the project's PostgreSQL container (`smartwaste-postgres`)
  running (`docker compose up -d`).
- The backend virtual environment with its dependencies (`backend/.venv`).
- `@playwright/test` installed in `frontend/` (`npm install`). The tests use the
  already-installed Microsoft Edge (`channel: 'msedge'`), so no browser
  download is required.
- A root `.env` with `TEST_DATABASE_URL` configured (only the E2E launcher reads
  it; nothing is printed).

## Commands

From `frontend/`:

```powershell
npm run test:e2e            # full suite (setup + app), headless
npm run test:e2e:headed     # watch the browser
npm run screenshots         # regenerate docs/screenshots/phase-4/*.png
npx playwright test e2e/auth.spec.ts        # one spec
npx playwright test --project=setup         # bootstrap only
```

From the repository root (same thing):

```powershell
cd frontend; .\node_modules\.bin\playwright.cmd test
```

HTML report: `test-artifacts/playwright-report/index.html` (open after a run).
Traces and screenshots of failures: `test-artifacts/playwright/`.

## How it is wired

`frontend/playwright.config.ts` manages only the Vite dev server; the isolated
backend is started and stopped by `e2e/support/run-e2e.ps1` around the run:

| Piece | Purpose |
| --- | --- |
| `e2e/support/run-e2e.ps1` | Entry point (`npm run test:e2e`): starts the isolated backend, runs Playwright, stops only that backend. |
| `e2e/support/run-e2e-backend.py` | Refuses any database whose name is not `smartwaste_e2e`, applies Alembic migrations, seeds demo data, then serves the API on 8012. |
| `e2e/support/start-e2e-frontend.cmd` | Starts Vite on 5181 (`--bypass-lock` because the dev server on 5180 is running; `--strictPort` so a port clash fails loudly) proxying `/api` to 8012. |
| `e2e/bootstrap.spec.ts` (project `setup`) | Verifies the first registered account becomes ADMIN, then creates the OPERATOR and VIEWER test accounts. |
| `e2e/fixtures.ts` | `loginAs(role)` logs in through the real API and seeds the refresh token before loading the dashboard. |
| `e2e/support/accounts.ts` | Test-only accounts. Never personal credentials. |

Projects run in order: `setup` first, then `app` (dependency). Tests run with a
single worker because they share one E2E database.

## Test accounts (test-only)

| Role | Username | Password |
| --- | --- | --- |
| ADMIN | `e2e-admin` | `E2e-admin-pass-123` |
| OPERATOR | `e2e-operator` | `E2e-operator-pass-123` |
| VIEWER | `e2e-viewer` | `E2e-viewer-pass-123` |

These exist only in the disposable E2E database. They are not production
credentials.

## Seeded demo data

The launcher seeds `BIN001`–`BIN005` with the simulator's city locations and
realistic geometry, 48 h of fill readings, active/resolved alerts, collection
records, two vehicles, two crews, two schedules, two routes and one inactive
bin (`BIN006`).

## What the suite covers

| Spec | Coverage |
| --- | --- |
| `bootstrap.spec.ts` | First-user ADMIN bootstrap; OPERATOR/VIEWER accounts |
| `auth.spec.ts` | Login success/failure, registration, logout, redirect after logout, refresh-token session restore, role-based navigation/controls |
| `app.spec.ts` | Dashboard, bins listing/search/status filters/inactive filter, bin detail, metadata edit, activate/deactivate with history preservation, alert acknowledgement, Leaflet map + route overlay, planning tabs, route creation/start/stop collection, navigation |
| `responsive.spec.ts` | 1366×768, 768×1024 and 390×844: navigation/drawer, dashboard cards, tables, modals, map, planning tabs, login/registration |
| `screenshots.spec.ts` | Portfolio screenshots into `docs/screenshots/phase-4/` |

## Limitations

- All data is simulated; no physical ESP32/HC-SR04 hardware is involved and no
  hardware behaviour is claimed.
- The E2E suite uses Microsoft Edge (Chromium) only.
- The map tiles come from OpenStreetMap and need internet access; the map
  container and markers are asserted regardless.
- Route distances in the seeded data are straight-line estimates unless OSRM
  is configured; the UI labels this.
- The E2E database is disposable demonstration data, not a performance or
  soak test environment.

## Latest results (2026-12-18)

`npm run test:e2e` → **35 passed (3.9 min)**, with both servers cleaned up
automatically afterwards.

| Group | Tests | Result |
| --- | --- | --- |
| Bootstrap (first user ADMIN, role accounts) | 2 | passed |
| Authentication (login, logout, registration, session restore, role gating) | 8 | passed |
| Application (dashboard, bins, detail, edit, lifecycle, alerts, map, planning, navigation) | 12 | passed |
| Responsive (1366×768, 768×1024, 390×844) | 12 | passed |
| Portfolio screenshots | 3 | passed |

The existing live system suite (MQTT → backend → REST) also passed against the
isolated E2E backend: **8 passed**. A console log of the first full run is kept
in `docs/testing/playwright-run-2026-12-18.log`; the HTML report is regenerated
in `test-artifacts/playwright-report/` on each run.

### Responsive findings

The run exposed one genuine layout defect: `.icon-btn { display: inline-grid }`
was declared after `.topbar-menu` / `.sidebar-close { display: none }`, so the
mobile hamburger and drawer close button appeared on desktop. The hide rules
were given higher specificity (`.topbar .topbar-menu`, `.sidebar .sidebar-close`)
and all viewport tests now pass. No other overflow or clipping issue was found
at 1366×768, 768×1024 or 390×844.
