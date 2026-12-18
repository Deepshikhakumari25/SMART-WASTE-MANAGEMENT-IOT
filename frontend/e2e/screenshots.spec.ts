/**
 * Portfolio screenshots captured from the running application.
 * Output: docs/screenshots/phase-4/ (desktop 1440x900, mobile 390x844).
 * Only demo/test data is shown; no credentials or tokens are rendered by the UI.
 */

import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from './fixtures';
import type { Page } from '@playwright/test';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUTPUT = path.resolve(HERE, '../../docs/screenshots/phase-4');

async function settle(page: Page): Promise<void> {
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await page.waitForTimeout(500);
}

async function shot(page: Page, name: string, fullPage = true): Promise<void> {
  await page.screenshot({ path: path.join(OUTPUT, name), fullPage });
}

test.describe('Portfolio screenshots', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('login and registration pages', async ({ page }) => {
    await page.goto('/login');
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    await settle(page);
    await shot(page, '01-login.png');

    await page.goto('/register');
    await expect(page.getByRole('heading', { name: 'Create an account' })).toBeVisible();
    await settle(page);
    await shot(page, '02-register.png');
  });

  test('desktop application pages', async ({ page, loginAs }) => {
    await loginAs('admin');
    await expect(page.locator('.stat-card').first()).toBeVisible();
    await settle(page);
    await shot(page, '03-dashboard.png');

    await page.goto('/bins');
    await expect(page.locator('.bins-table')).toBeVisible();
    await settle(page);
    await shot(page, '04-bins.png');

    await page.goto('/bins/BIN001');
    await expect(page.getByRole('heading', { name: /Collection history/ })).toBeVisible();
    await settle(page);
    await shot(page, '05-bin-detail.png');

    await page.goto('/alerts?status=active');
    await expect(page.locator('.alert-card').first()).toBeVisible();
    await settle(page);
    await shot(page, '06-alerts.png');

    await page.goto('/map');
    await expect(page.locator('.leaflet-container')).toBeVisible();
    await page.waitForTimeout(2000); // allow OSM tiles to load
    await settle(page);
    await shot(page, '07-map.png');

    await page.goto('/planning');
    await expect(page.getByRole('button', { name: /RT-00001/ })).toBeVisible();
    await settle(page);
    await shot(page, '08-collection-planning.png');

    await page.getByRole('button', { name: /RT-00001/ }).click();
    await expect(page.locator('.planning-summary')).toBeVisible();
    await settle(page);
    await shot(page, '09-route-detail.png');

    await page.getByRole('tab', { name: /Schedules/ }).click();
    await expect(page.getByText('Monday morning run')).toBeVisible();
    await settle(page);
    await shot(page, '10-schedules.png');

    await page.getByRole('tab', { name: /Fleet/ }).click();
    await expect(page.getByRole('heading', { name: 'Vehicles' })).toBeVisible();
    await settle(page);
    await shot(page, '11-fleet.png');
  });

  test('mobile dashboard', async ({ page, loginAs }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await loginAs('admin');
    await expect(page.locator('.stat-card').first()).toBeVisible();
    await settle(page);
    await shot(page, '12-mobile-dashboard.png', false);
  });
});
