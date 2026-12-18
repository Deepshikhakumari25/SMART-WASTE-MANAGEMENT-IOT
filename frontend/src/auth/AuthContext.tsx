/** Authentication state: session restore, login/register, logout, roles. */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { getMe, login as apiLogin, logout as apiLogout, register as apiRegister } from '../api/endpoints';
import {
  AUTH_CLEARED_EVENT,
  clearSession,
  getRefreshToken,
  hasStoredSession,
  refreshSession,
  setSession,
} from '../api/authStore';
import type { AuthUser, LoginPayload, RegisterPayload, UserRole } from '../api/types';

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (payload: LoginPayload) => Promise<AuthUser>;
  register: (payload: RegisterPayload) => Promise<AuthUser>;
  logout: () => Promise<void>;
  hasRole: (...roles: UserRole[]) => boolean;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

interface AuthProviderProps {
  children: ReactNode;
  /** Test/bootstrap override: skips the refresh-token restore (undefined = normal). */
  initialUser?: AuthUser | null;
}

export function AuthProvider({ children, initialUser }: AuthProviderProps) {
  const [user, setUser] = useState<AuthUser | null>(initialUser ?? null);
  const [loading, setLoading] = useState(initialUser === undefined);

  useEffect(() => {
    if (initialUser !== undefined) return;
    let cancelled = false;
    if (!hasStoredSession()) {
      setLoading(false);
      return;
    }
    void (async () => {
      const refreshed = await refreshSession();
      if (refreshed) {
        try {
          const me = await getMe();
          if (!cancelled) setUser(me);
        } catch {
          // 401 already cleared the session; nothing else to do.
        }
      }
      if (!cancelled) setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [initialUser]);

  // A failed refresh (expired/revoked session) clears the user, so protected
  // routes redirect to the login page.
  useEffect(() => {
    const handler = () => setUser(null);
    window.addEventListener(AUTH_CLEARED_EVENT, handler);
    return () => window.removeEventListener(AUTH_CLEARED_EVENT, handler);
  }, []);

  const login = useCallback(async (payload: LoginPayload) => {
    const response = await apiLogin(payload);
    setSession(response.access_token, response.refresh_token);
    setUser(response.user);
    return response.user;
  }, []);

  const register = useCallback(
    async (payload: RegisterPayload) => {
      await apiRegister(payload);
      return login({ username: payload.username, password: payload.password });
    },
    [login],
  );

  const logout = useCallback(async () => {
    const refresh = getRefreshToken();
    if (refresh) {
      try {
        await apiLogout(refresh);
      } catch {
        // Revoke locally even if the backend is unreachable.
      }
    }
    clearSession();
    setUser(null);
  }, []);

  const hasRole = useCallback(
    (...roles: UserRole[]) => user !== null && roles.includes(user.role),
    [user],
  );

  const refreshUser = useCallback(async () => {
    setUser(await getMe());
  }, []);

  const value = useMemo(
    () => ({ user, loading, login, register, logout, hasRole, refreshUser }),
    [user, loading, login, register, logout, hasRole, refreshUser],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}
