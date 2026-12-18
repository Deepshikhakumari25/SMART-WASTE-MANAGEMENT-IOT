/** User preferences persisted in localStorage (auto-refresh interval). */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';

export const STORAGE_KEY = 'smartwaste.settings.v1';
export const DEFAULT_REFRESH_MS = 5000;

/**
 * Interval for slower background resources (registry lists, health, config).
 * Never polls faster than ``floorMs`` and stays fully paused when the user
 * selected Paused (0), so the "Paused" preference means no automatic polling.
 */
export function secondaryPollMs(refreshMs: number, floorMs: number): number {
  return refreshMs === 0 ? 0 : Math.max(refreshMs, floorMs);
}

export interface RefreshOption {
  label: string;
  value: number;
  hint: string;
}

export const REFRESH_OPTIONS: RefreshOption[] = [
  { label: '3 seconds', value: 3000, hint: 'Fastest updates' },
  { label: '5 seconds', value: 5000, hint: 'Recommended for live monitoring' },
  { label: '10 seconds', value: 10000, hint: 'Lower network usage' },
  { label: '30 seconds', value: 30000, hint: 'Battery / low-traffic friendly' },
  { label: 'Paused', value: 0, hint: 'Manual refresh only' },
];

const ALLOWED_VALUES = new Set(REFRESH_OPTIONS.map((option) => option.value));

function readStoredRefreshMs(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_REFRESH_MS;
    const parsed = JSON.parse(raw) as { refreshMs?: unknown };
    if (typeof parsed.refreshMs === 'number' && ALLOWED_VALUES.has(parsed.refreshMs)) {
      return parsed.refreshMs;
    }
  } catch {
    // Storage unavailable or malformed: fall back to defaults.
  }
  return DEFAULT_REFRESH_MS;
}

interface SettingsContextValue {
  refreshMs: number;
  refreshLabel: string;
  setRefreshMs: (value: number) => void;
  resetSettings: () => void;
}

const SettingsContext = createContext<SettingsContextValue | null>(null);

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [refreshMs, setRefreshMsState] = useState<number>(() => readStoredRefreshMs());

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ refreshMs }));
    } catch {
      // Ignore quota / privacy-mode errors; settings still apply in memory.
    }
  }, [refreshMs]);

  const setRefreshMs = useCallback((value: number) => {
    if (!ALLOWED_VALUES.has(value)) return;
    setRefreshMsState(value);
  }, []);

  const resetSettings = useCallback(() => {
    setRefreshMsState(DEFAULT_REFRESH_MS);
  }, []);

  const value = useMemo<SettingsContextValue>(() => {
    const option = REFRESH_OPTIONS.find((candidate) => candidate.value === refreshMs);
    return {
      refreshMs,
      refreshLabel: refreshMs === 0 ? 'Paused' : `Every ${option?.label ?? `${refreshMs / 1000} seconds`}`,
      setRefreshMs,
      resetSettings,
    };
  }, [refreshMs, setRefreshMs, resetSettings]);

  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): SettingsContextValue {
  const context = useContext(SettingsContext);
  if (!context) {
    throw new Error('useSettings must be used inside a SettingsProvider');
  }
  return context;
}
