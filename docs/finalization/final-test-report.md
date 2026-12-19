# Final Test Report

Date: 2026-12-19 · Project: Smart Waste Management & Bin Level Detection System
Environment: Windows, PowerShell 5.1, Python 3.14.6 (`backend/.venv`),
Node.js 26.14.0, Docker Compose PostgreSQL 17 + Mosquitto 2, Microsoft Edge
(Playwright `channel: msedge`).

## Freshly executed in this finalization pass

| Suite | Command | Result |
| --- | --- | --- |
| Backend pytest | `backend: pytest tests -o addopts="" -q` | **530 passed** (278.26 s) |
| Frontend Vitest | `frontend: npm test` | **102 passed**, 8 files (105.96 s) |
| Simulator pytest | `pytest tests/simulator -q` | **134 passed** (12.80 s) |
| Playwright browser E2E | `npm run test:e2e` (via `e2e/support/run-e2e.ps1`) | **35 passed** (3.9 min) |
| Frontend typecheck | `npm run typecheck` | exit 0 |
| Frontend production build | `npm run build` | exit 0 |

## Failures investigated (not hidden)

- **Frontend, 1 failure during the first parallel run:** `pages.test.tsx ›
  Bin Detail page › renders live fill, prediction, profile, alerts, readings
  and collection history` timed out waiting for the `BIN001` heading while the
  backend suite was hammering the same machine. The test passed in isolation and
  the whole frontend suite then passed 102/102 on a clean rerun. This was CPU
  contention, not a code regression; no test was skipped or changed.
- **Playwright, first run after Phase 4:** the bootstrap click timed out waiting
  for the button to become "stable". Root cause: Playwright artifacts were
  written inside `frontend/`, which the Vite dev server watches, causing page
  churn. Artifacts were moved to `test-artifacts/` and the per-test timeout was
  restored to 90 s; the suite then passed 35/35. This was a genuine harness
  defect and was fixed, not worked around.

## Previously recorded (not rerun in this pass)

| Suite | Recorded result |
| --- | --- |
| Live system tests (isolated E2E backend) | 8 passed (earlier in this session) |
| Wokwi online compilation and execution | Compiled and ran; all four bands plus OUT_OF_RANGE and NO_ECHO observed (earlier in this session) |
| Wokwi → public broker → bridge → backend → dashboard chain | Verified with a Wokwi-generated reading (fill 54.68 %, MONITOR) |

## Skipped / not applicable

- Physical ESP32 + HC-SR04 hardware tests: no hardware available. The Wokwi
  runs are virtual hardware and are not physical validation.

## Environment limitations

- Docker must be running for the backend integration tests and the E2E stack.
- The browser E2E uses Edge only.
- Wokwi runs are anonymous (no saved project) and depend on the public Wokwi
  service.
