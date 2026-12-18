/** Responsive layout checks at desktop, tablet and mobile viewports. */

import { expect, test } from './fixtures';
import type { Page } from '@playwright/test';

const VIEWPORTS = [
  { name: 'desktop', width: 1366, height: 768 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'mobile', width: 390, height: 844 },
] as const;

async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow, 'page must not scroll horizontally').toBeLessThanOrEqual(1);
}

for (const viewport of VIEWPORTS) {
  test.describe(`${viewport.name} ${viewport.width}x${viewport.height}`, () => {
    test.use({ viewport: { width: viewport.width, height: viewport.height } });

    test('navigation and dashboard layout', async ({ page, loginAs }) => {
      await loginAs('admin');
      const menu = page.locator('.topbar-menu');
      const sidebar = page.locator('.sidebar');
      if (viewport.width <= 960) {
        await expect(menu).toBeVisible();
        await expect(sidebar).not.toHaveClass(/sidebar-open/);
        await menu.click();
        await expect(sidebar).toHaveClass(/sidebar-open/);
        await page.keyboard.press('Escape');
        await expect(sidebar).not.toHaveClass(/sidebar-open/);
      } else {
        await expect(menu).toBeHidden();
        await expect(sidebar).toBeVisible();
      }
      await expect(page.locator('.stat-card').first()).toBeVisible();
      await expectNoHorizontalOverflow(page);
    });

    test('tables, forms and modals fit', async ({ page, loginAs }) => {
      await loginAs('admin');
      await page.goto('/bins');
      await expect(page.locator('.table-wrap').first()).toBeVisible();
      await expectNoHorizontalOverflow(page);

      await page.getByRole('button', { name: /Register bin/ }).click();
      const dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      const box = await dialog.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.width).toBeLessThanOrEqual(viewport.width);
      expect(box!.x).toBeGreaterThanOrEqual(0);
      await page.keyboard.press('Escape');
      await expect(dialog).toHaveCount(0);
    });

    test('map and collection planning tabs', async ({ page, loginAs }) => {
      await loginAs('operator');
      await page.goto('/map');
      await expect(page.locator('.leaflet-container')).toBeVisible();
      await expectNoHorizontalOverflow(page);

      await page.goto('/planning');
      await expect(page.getByRole('tab', { name: /Routes/ })).toBeVisible();
      for (const tab of [/Schedules/, /Fleet/]) {
        await page.getByRole('tab', { name: tab }).click();
        await expectNoHorizontalOverflow(page);
      }
    });

    test('login and registration fit the viewport', async ({ page }) => {
      await page.goto('/login');
      await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
      await expectNoHorizontalOverflow(page);
      const card = await page.locator('.auth-card').boundingBox();
      expect(card!.width).toBeLessThanOrEqual(viewport.width);

      await page.goto('/register');
      await expect(page.getByRole('heading', { name: 'Create an account' })).toBeVisible();
      await expectNoHorizontalOverflow(page);
    });
  });
}
