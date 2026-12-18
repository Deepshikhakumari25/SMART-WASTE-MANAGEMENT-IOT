/**
 * Runs first (project "setup", serial, isolated database):
 * - the very first registered account must become ADMIN;
 * - then the OPERATOR and VIEWER accounts used by the rest of the suite.
 */

import { expect, test } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { BACKEND_URL } from './support/config';

test.describe.configure({ mode: 'serial' });

test('the first registered account becomes ADMIN', async ({ page }) => {
  await page.goto('/register');
  await page.getByLabel('Username').fill(ACCOUNTS.admin.username);
  await page.getByLabel('Password', { exact: true }).fill(ACCOUNTS.admin.password);
  await page.getByLabel('Confirm password').fill(ACCOUNTS.admin.password);
  await page.getByRole('button', { name: 'Create account' }).click();

  await expect(page.getByRole('heading', { level: 1, name: 'Operations overview' })).toBeVisible();
  await expect(page.locator('.role-chip')).toHaveText('ADMIN');
});

test('creates the OPERATOR and VIEWER accounts used by the suite', async ({ request }) => {
  const login = await request.post(`${BACKEND_URL}/api/auth/login`, { data: ACCOUNTS.admin });
  expect(login.ok()).toBeTruthy();
  const { access_token: adminToken } = await login.json();
  const adminHeaders = { Authorization: `Bearer ${adminToken}` };

  for (const role of ['operator', 'viewer'] as const) {
    const created = await request.post(`${BACKEND_URL}/api/auth/register`, {
      data: ACCOUNTS[role],
    });
    expect(created.status()).toBe(201);
  }

  const usersResponse = await request.get(`${BACKEND_URL}/api/auth/users`, {
    headers: adminHeaders,
  });
  expect(usersResponse.ok()).toBeTruthy();
  const users = (await usersResponse.json()) as { id: number; username: string }[];
  const operator = users.find((user) => user.username === ACCOUNTS.operator.username);
  expect(operator).toBeTruthy();
  const promoted = await request.patch(`${BACKEND_URL}/api/auth/users/${operator!.id}`, {
    headers: adminHeaders,
    data: { role: 'OPERATOR' },
  });
  expect(promoted.ok()).toBeTruthy();
});
