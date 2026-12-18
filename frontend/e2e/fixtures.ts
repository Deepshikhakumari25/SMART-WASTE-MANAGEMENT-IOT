/** Playwright fixtures: role login that injects a real refresh token. */

import { test as base, expect } from '@playwright/test';
import type { APIRequestContext, Page } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import type { Role } from './support/accounts';
import { BACKEND_URL } from './support/config';

interface PlanningFixtures {
  /** Authenticate the page as the given role using the real backend. */
  loginAs: (role: Role) => Promise<void>;
}

export const test = base.extend<PlanningFixtures>({
  loginAs: async ({ page, request }: { page: Page; request: APIRequestContext }, use) => {
    await use(async (role: Role) => {
      const response = await request.post(`${BACKEND_URL}/api/auth/login`, {
        data: ACCOUNTS[role],
      });
      if (!response.ok()) {
        throw new Error(`login failed for ${role}: HTTP ${response.status()}`);
      }
      const { refresh_token: refreshToken } = (await response.json()) as {
        refresh_token: string;
      };
      // The SPA keeps the access token in memory and restores from the
      // persisted refresh token, so seed it before loading the dashboard.
      await page.goto('/login');
      await page.evaluate(
        (token) => window.localStorage.setItem('smartwaste.auth.refresh', token),
        refreshToken,
      );
      await page.goto('/');
      await expect(page.getByRole('link', { name: 'Overview' })).toBeVisible();
    });
  },
});

export { expect };
