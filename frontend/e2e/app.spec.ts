/** Main application E2E tests: dashboard, bins, alerts, map and planning. */

import { expect, test } from './fixtures';

test.describe('Dashboard', () => {
  test('loads metrics with simulated-data labelling', async ({ page, loginAs }) => {
    await loginAs('admin');
    await expect(
      page.getByRole('heading', { level: 1, name: 'Operations overview' }),
    ).toBeVisible();
    await expect(page.getByText(/Simulated data/).first()).toBeVisible();
    await expect(page.locator('.stat-card').first()).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Time-to-full estimates' })).toBeVisible();
  });
});

test.describe('Bins', () => {
  test('lists, searches and filters bins including inactive ones', async ({ page, loginAs }) => {
    await loginAs('viewer');
    await page.goto('/bins');
    await expect(page.getByRole('heading', { level: 1, name: 'All bins' })).toBeVisible();

    const search = page.getByPlaceholder('Search by bin ID or location…');
    await search.fill('BIN003');
    await expect(page.getByRole('link', { name: 'BIN003', exact: true })).toBeVisible();
    await expect(page.getByRole('link', { name: 'BIN001', exact: true })).toHaveCount(0);

    await search.fill('');
    await page.getByLabel('Filter by status').selectOption('CRITICAL');
    await expect(page.getByRole('link', { name: 'BIN001', exact: true })).toBeVisible();
    await expect(page.getByRole('link', { name: 'BIN003', exact: true })).toHaveCount(0);
    await page.getByLabel('Filter by status').selectOption('');

    await expect(page.getByText('BIN006')).toHaveCount(0);
    await page.getByRole('checkbox', { name: /Include inactive/ }).check();
    await expect(page.getByText('BIN006')).toBeVisible();
    await expect(page.getByText('Inactive').first()).toBeVisible();
  });

  test('bin detail shows profile, history and prediction', async ({ page, loginAs }) => {
    await loginAs('viewer');
    await page.goto('/bins/BIN001');
    await expect(page.getByRole('heading', { level: 1, name: 'BIN001' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Current fill level' })).toBeVisible();
    await expect(page.getByRole('heading', { name: /Fill history/ })).toBeVisible();
    await expect(page.getByRole('heading', { name: /Collection history/ })).toBeVisible();
    await expect(page.getByRole('heading', { name: /Time-to-full prediction/ })).toBeVisible();
  });

  test('admin can edit bin metadata', async ({ page, loginAs }) => {
    await loginAs('admin');
    await page.goto('/bins/BIN005');
    await page.getByRole('button', { name: /Edit bin/ }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Location / name').fill('Updated Tech Park - Block C');
    await dialog.getByRole('button', { name: 'Save changes' }).click();

    await expect(page.getByText('Bin BIN005 updated.')).toBeVisible();
    await expect(page.getByText('Updated Tech Park - Block C').first()).toBeVisible();
  });

  test('deactivation keeps history and can be reversed', async ({ page, loginAs }) => {
    await loginAs('admin');
    await page.goto('/bins/BIN004');
    await expect(page.getByText('Morning pickup')).toBeVisible();

    await page.getByRole('button', { name: /^Deactivate$/ }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Deactivate bin' }).click();
    await expect(page.getByText(/This bin is inactive/)).toBeVisible();
    // Historical collection records are still listed.
    await expect(page.getByText('Morning pickup')).toBeVisible();

    await page.getByRole('button', { name: /^Activate$/ }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Activate bin' }).click();
    await expect(page.getByText(/This bin is inactive/)).toHaveCount(0);
  });
});

test.describe('Alerts', () => {
  test('operator can acknowledge an alert', async ({ page, loginAs }) => {
    await loginAs('operator');
    await page.goto('/alerts?status=active');
    const acknowledge = page.getByRole('button', { name: 'Acknowledge' }).first();
    await expect(acknowledge).toBeVisible();
    await acknowledge.click();
    await expect(page.locator('.ack-done').first()).toBeVisible();
  });
});

test.describe('Map', () => {
  test('renders the Leaflet map with bin markers and a route overlay', async ({ page, loginAs }) => {
    await loginAs('viewer');
    await page.goto('/map');
    await expect(page.locator('.leaflet-container')).toBeVisible();
    await expect(page.locator('.leaflet-interactive').first()).toBeVisible();

    await page.goto('/map?route=1');
    await expect(page.locator('.map-route-panel')).toContainText('RT-00001');
    await expect(page.locator('.leaflet-overlay-pane path').first()).toBeVisible();
  });
});

test.describe('Collection planning', () => {
  test('shows Routes, Schedules and Fleet tabs with seeded data', async ({ page, loginAs }) => {
    await loginAs('operator');
    await page.goto('/planning');
    await expect(page.getByRole('tab', { name: /Routes/ })).toBeVisible();
    await page.getByRole('tab', { name: /Schedules/ }).click();
    await expect(page.getByText('Monday morning run')).toBeVisible();
    await page.getByRole('tab', { name: /Fleet/ }).click();
    await expect(page.getByRole('heading', { name: 'Vehicles' })).toBeVisible();
    await expect(page.getByText('TRUCK-1').first()).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Crews' })).toBeVisible();
  });

  test('operator plans a route, starts it and collects a stop', async ({ page, loginAs }) => {
    await loginAs('operator');
    await page.goto('/planning');
    await page.getByRole('button', { name: /^Plan route$/ }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('button', { name: /Plan route/ }).click();

    await expect(page.getByText('Route planned.')).toBeVisible();
    await expect(page.getByText('RT-00003').first()).toBeVisible();

    await page.getByRole('button', { name: /Start route/ }).click();
    await expect(page.locator('.planning-pill-progress').first()).toBeVisible();

    await page.getByRole('button', { name: /Collect/ }).first().click();
    const collectDialog = page.getByRole('dialog');
    await collectDialog.getByRole('button', { name: 'Confirm collection' }).click();
    await expect(page.getByText('Stop collected.')).toBeVisible();
    await expect(page.locator('table .planning-pill-done').first()).toBeVisible();
  });
});

test.describe('Navigation', () => {
  test('every primary page opens from the sidebar', async ({ page, loginAs }) => {
    await loginAs('admin');
    const destinations: [string, string][] = [
      ['Overview', 'Operations overview'],
      ['All Bins', 'All bins'],
      ['Live Monitoring', 'Live monitoring'],
      ['Alerts', 'Alerts'],
      ['Collection Planning', 'Collection planning'],
      ['Analytics', 'Analytics & predictions'],
      ['Smart City Map', 'Smart City Map'],
      ['Settings', 'Settings'],
    ];
    for (const [link, heading] of destinations) {
      await page.getByRole('link', { name: link, exact: true }).click();
      await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible();
    }
  });
});
