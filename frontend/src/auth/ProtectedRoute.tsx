/** Route guard: requires an authenticated user, remembers the requested path. */

import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { LoadingState } from '../components/StateViews';
import { useAuth } from './AuthContext';

export function ProtectedRoute() {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) return <LoadingState label="Restoring session…" />;
  if (!user) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}` }}
      />
    );
  }
  return <Outlet />;
}
