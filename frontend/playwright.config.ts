import { defineConfig } from '@playwright/test';

const FRONTEND_URL = 'http://127.0.0.1:5181';

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  globalTimeout: 15 * 60_000,
  expect: { timeout: 10_000 },
  // Artifacts live outside frontend/ so the Vite dev server does not watch
  // them and reload the page while a test is running.
  outputDir: '../test-artifacts/playwright',
  reporter: [
    ['list'],
    ['html', { outputFolder: '../test-artifacts/playwright-report', open: 'never' }],
  ],
  use: {
    baseURL: FRONTEND_URL,
    channel: 'msedge',
    headless: true,
    viewport: { width: 1366, height: 768 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
  },
  projects: [
    { name: 'setup', testMatch: /bootstrap\.spec\.ts/ },
    {
      name: 'app',
      testIgnore: /bootstrap\.spec\.ts/,
      dependencies: ['setup'],
    },
  ],
  // The isolated E2E backend (127.0.0.1:8012, smartwaste_e2e database) is
  // started and stopped by e2e/support/run-e2e.ps1, so Playwright only manages
  // the Vite dev server here. This avoids the Windows teardown wait on a
  // separately exec'd backend process.
  webServer: {
    command: 'e2e\\support\\start-e2e-frontend.cmd',
    url: FRONTEND_URL,
    timeout: 120_000,
    reuseExistingServer: false,
    gracefullyShutdown: false,
  },
});
