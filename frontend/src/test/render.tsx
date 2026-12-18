import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppRoutes } from '../App';
import type { AuthUser } from '../api/types';
import { AuthProvider } from '../auth/AuthContext';
import { SettingsProvider, STORAGE_KEY } from '../context/SettingsContext';
import { fixtureAdminUser } from './fixtures';

export interface RenderAppOptions {
  /** Seed the persisted auto-refresh interval before mounting. */
  refreshMs?: number;
  /**
   * Defaults to true: mount with an authenticated ADMIN so page tests focus on
   * their feature. Pass false to exercise the real login/restore flow.
   */
  authenticated?: boolean;
  /** Override the authenticated user (e.g. a VIEWER). */
  user?: AuthUser;
}

/**
 * Mount the full routed application inside a MemoryRouter so navigation,
 * layout chrome (health/config polling), authentication and every page are
 * exercised together.
 */
export function renderApp(initialPath = '/', options: RenderAppOptions = {}) {
  if (options.refreshMs !== undefined) {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ refreshMs: options.refreshMs }));
  }
  const authenticated = options.authenticated ?? true;
  return render(
    <SettingsProvider>
      <AuthProvider
        initialUser={authenticated ? (options.user ?? fixtureAdminUser) : undefined}
      >
        <MemoryRouter initialEntries={[initialPath]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    </SettingsProvider>,
  );
}
