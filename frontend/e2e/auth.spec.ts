/** Authentication, session and role-based access E2E tests. */

import { expect, test } from './fixtures';
import { ACCOUNTS, NEW_ACCOUNT } from './support/accounts';

test.describe('Authentication', () => {
  test('protected pages redirect to login', async ({ page }) => {
    await page.goto('/bins');
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  });

  test('login with valid credentials', async ({ page }) => {
    await page.goto('/login');
    await page.getByLabel('Username').fill(ACCOUNTS.admin.username);
    await page.getByLabel('Password').fill(ACCOUNTS.admin.password);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(
      page.getByRole('heading', { level: 1, name: 'Operations overview' }),
    ).toBeVisible();
    await expect(page.locator('.role-chip')).toHaveText('ADMIN');
  });

  test('login rejects invalid credentials', async ({ page }) => {
    await page.goto('/login');
    await page.getByLabel('Username').fill(ACCOUNTS.admin.username);
    await page.getByLabel('Password').fill('definitely-wrong-password');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByText('Invalid username or password')).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
  });

  test('registration creates a VIEWER account', async ({ page }) => {
    await page.goto('/register');
    await page.getByLabel('Username').fill(NEW_ACCOUNT.username);
    await page.getByLabel('Password', { exact: true }).fill(NEW_ACCOUNT.password);
    await page.getByLabel('Confirm password').fill(NEW_ACCOUNT.password);
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(
      page.getByRole('heading', { level: 1, name: 'Operations overview' }),
    ).toBeVisible();
    await expect(page.locator('.role-chip')).toHaveText('VIEWER');
  });

  test('logout returns to login and blocks the dashboard', async ({ page, loginAs }) => {
    await loginAs('admin');
    await page.getByRole('button', { name: /Sign out/ }).click();
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    await page.goto('/alerts');
    await expect(page).toHaveURL(/\/login$/);
  });

  test('session is restored from the refresh token after reload', async ({ page, loginAs }) => {
    await loginAs('operator');
    await page.reload();
    await expect(page.getByRole('link', { name: 'Overview' })).toBeVisible();
    await expect(page.locator('.role-chip')).toHaveText('OPERATOR');
  });

  test('viewer gets read-only navigation and controls', async ({ page, loginAs }) => {
    await loginAs('viewer');
    await expect(page.getByRole('link', { name: 'Collection Planning' })).toHaveCount(0);
    await page.goto('/bins');
    await expect(page.getByRole('button', { name: /Register bin/ })).toHaveCount(0);
    await page.goto('/planning');
    await expect(page.getByText(/Read-only view/)).toBeVisible();
  });

  test('operator can plan routes but cannot administer the fleet', async ({ page, loginAs }) => {
    await loginAs('operator');
    await page.goto('/planning');
    await expect(page.getByRole('button', { name: /Plan route/ })).toBeVisible();
    await page.getByRole('tab', { name: /Fleet/ }).click();
    await expect(page.getByLabel('Vehicle code')).toHaveCount(0);
  });
});
