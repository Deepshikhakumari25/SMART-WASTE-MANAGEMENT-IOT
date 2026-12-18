/**
 * Token handling: the short-lived access token is kept in memory only, the
 * refresh token is persisted so a reload can restore the session. Refresh is
 * single-flight; a failed refresh clears the session and notifies listeners.
 */

import { apiBaseUrl } from './base';

const REFRESH_STORAGE_KEY = 'smartwaste.auth.refresh';
export const AUTH_CLEARED_EVENT = 'smartwaste:auth-cleared';

let accessToken: string | null = null;
let refreshToken: string | null = readStoredRefresh();
let refreshPromise: Promise<boolean> | null = null;

function readStoredRefresh(): string | null {
  try {
    return window.localStorage.getItem(REFRESH_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function getRefreshToken(): string | null {
  return refreshToken;
}

export function hasStoredSession(): boolean {
  return Boolean(refreshToken);
}

export function setSession(access: string, refresh: string): void {
  accessToken = access;
  refreshToken = refresh;
  try {
    window.localStorage.setItem(REFRESH_STORAGE_KEY, refresh);
  } catch {
    // Storage can be unavailable (private mode); the in-memory session still works.
  }
}

export function clearSession(): void {
  accessToken = null;
  refreshToken = null;
  try {
    window.localStorage.removeItem(REFRESH_STORAGE_KEY);
  } catch {
    // ignore
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(AUTH_CLEARED_EVENT));
  }
}

/** Rotate the refresh token once (shared by concurrent 401s). */
export async function refreshSession(): Promise<boolean> {
  if (!refreshToken) return false;
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const response = await fetch(`${apiBaseUrl()}/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!response.ok) {
          clearSession();
          return false;
        }
        const data = (await response.json()) as { access_token: string; refresh_token: string };
        setSession(data.access_token, data.refresh_token);
        return true;
      } catch {
        // Network failure: keep the refresh token so a later attempt can succeed.
        return false;
      } finally {
        refreshPromise = null;
      }
    })();
  }
  return refreshPromise;
}
