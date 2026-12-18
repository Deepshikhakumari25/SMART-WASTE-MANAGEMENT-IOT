import { lazy } from 'react';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { AuthProvider } from './auth/AuthContext';
import { ProtectedRoute } from './auth/ProtectedRoute';
import { Layout } from './components/Layout';
import { SettingsProvider } from './context/SettingsContext';
import { AlertsPage } from './pages/AlertsPage';
import { BinsPage } from './pages/BinsPage';
import { LiveMonitorPage } from './pages/LiveMonitorPage';
import { LoginPage } from './pages/LoginPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { OverviewPage } from './pages/OverviewPage';
import { RegisterPage } from './pages/RegisterPage';
import { SettingsPage } from './pages/SettingsPage';

// Heavier, less frequently visited screens are code-split so the initial
// dashboard load does not ship the charting or mapping libraries.
const AnalyticsPage = lazy(() =>
  import('./pages/AnalyticsPage').then((module) => ({ default: module.AnalyticsPage })),
);
const CollectionPlanningPage = lazy(() =>
  import('./pages/CollectionPlanningPage').then((module) => ({
    default: module.CollectionPlanningPage,
  })),
);
const BinDetailPage = lazy(() =>
  import('./pages/BinDetailPage').then((module) => ({ default: module.BinDetailPage })),
);
const SmartMapPage = lazy(() =>
  import('./pages/MapPage').then((module) => ({ default: module.SmartMapPage })),
);

/**
 * Route table without a router so tests can mount it inside a MemoryRouter.
 * The production entry point wraps it in BrowserRouter, SettingsProvider and
 * AuthProvider.
 */
export function AppRoutes() {
  return (
    <Routes>
      <Route path="login" element={<LoginPage />} />
      <Route path="register" element={<RegisterPage />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<Layout />}>
          <Route index element={<OverviewPage />} />
          <Route path="bins" element={<BinsPage />} />
          <Route path="bins/:binId" element={<BinDetailPage />} />
          <Route path="live" element={<LiveMonitorPage />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="planning" element={<CollectionPlanningPage />} />
          <Route path="analytics" element={<AnalyticsPage />} />
          <Route path="map" element={<SmartMapPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <SettingsProvider>
      <AuthProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </SettingsProvider>
  );
}
