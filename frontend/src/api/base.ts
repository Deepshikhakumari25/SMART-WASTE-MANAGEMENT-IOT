/** API base URL shared by the HTTP client and the auth token store. */

export const DEFAULT_API_BASE = '/api';

export function apiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_URL as string | undefined;
  const base = (configured && configured.trim()) || DEFAULT_API_BASE;
  return base.replace(/\/+$/, '');
}
