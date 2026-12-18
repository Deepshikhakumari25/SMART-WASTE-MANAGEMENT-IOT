import {
  Activity,
  Bell,
  ChartColumn,
  LayoutDashboard,
  LogOut,
  Map as MapIcon,
  Menu,
  RefreshCw,
  Recycle,
  Route as RouteIcon,
  Settings as SettingsIcon,
  Trash2,
  X,
} from 'lucide-react';
import { Suspense, useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import { getConfig, getHealth } from '../api/endpoints';
import { useAuth } from '../auth/AuthContext';
import { secondaryPollMs, useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import { formatRelativeTime } from '../utils/format';
import { DataModeBadge } from './DataModeBadge';
import { ErrorBoundary } from './ErrorBoundary';
import { LoadingState } from './StateViews';

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
}

export const PRIMARY_NAV: NavItem[] = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/bins', label: 'All Bins', icon: Trash2 },
  { to: '/live', label: 'Live Monitoring', icon: Activity },
  { to: '/alerts', label: 'Alerts', icon: Bell },
  { to: '/planning', label: 'Collection Planning', icon: RouteIcon },
  { to: '/analytics', label: 'Analytics', icon: ChartColumn },
  { to: '/map', label: 'Smart City Map', icon: MapIcon },
];

export const SYSTEM_NAV: NavItem[] = [{ to: '/settings', label: 'Settings', icon: SettingsIcon }];

const HEALTH_POLL_MS = 15000;
const CONFIG_POLL_MS = 30000;

function sectionTitle(pathname: string): string {
  if (pathname === '/') return 'Overview';
  if (pathname === '/bins') return 'All Bins';
  if (pathname.startsWith('/bins/')) return 'Bin Details';
  if (pathname === '/live') return 'Live Monitoring';
  if (pathname === '/alerts') return 'Alerts';
  if (pathname === '/planning') return 'Collection Planning';
  if (pathname === '/analytics') return 'Analytics';
  if (pathname === '/map') return 'Smart City Map';
  if (pathname === '/settings') return 'Settings';
  return 'Not found';
}

export function Layout() {
  const [navOpen, setNavOpen] = useState(false);
  const location = useLocation();
  const { refreshMs, refreshLabel } = useSettings();
  const { user, hasRole, logout } = useAuth();
  const canPlan = hasRole('ADMIN', 'OPERATOR');
  const navItems = PRIMARY_NAV.filter((item) => item.to !== '/planning' || canPlan);

  const health = useResource(getHealth, secondaryPollMs(refreshMs, HEALTH_POLL_MS));
  const config = useResource(getConfig, secondaryPollMs(refreshMs, CONFIG_POLL_MS));

  useEffect(() => {
    setNavOpen(false);
    window.scrollTo?.({ top: 0 });
  }, [location.pathname]);

  // Close the mobile drawer with Escape.
  useEffect(() => {
    if (!navOpen) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setNavOpen(false);
    };
    document.addEventListener('keydown', handleKey);
    return () => document.removeEventListener('keydown', handleKey);
  }, [navOpen]);

  let healthTone = 'neutral';
  let healthLabel = 'Checking system…';
  let healthTitle = 'Checking backend health…';
  if (health.error && !health.data) {
    healthTone = 'danger';
    healthLabel = 'API unreachable';
    healthTitle = health.error;
  } else if (health.data) {
    const { status, mqtt, database, offline_monitor: monitor } = health.data;
    if (status === 'ok') {
      healthTone = 'ok';
      healthLabel = 'Systems online';
    } else if (status === 'degraded') {
      healthTone = 'warn';
      healthLabel = 'MQTT disconnected';
    } else {
      healthTone = 'danger';
      healthLabel = 'Database issue';
    }
    healthTitle = [
      `Backend status: ${status}`,
      `Database: ${database.connected ? 'connected' : 'unavailable'}`,
      `MQTT: ${mqtt.enabled ? (mqtt.connected ? 'connected' : 'disconnected') : 'disabled'} (${mqtt.broker}:${mqtt.port})`,
      `Offline monitor: ${monitor.enabled ? (monitor.running ? 'running' : 'stopped') : 'disabled'}`,
      health.lastUpdatedAt ? `Checked ${formatRelativeTime(health.lastUpdatedAt.toISOString())}` : '',
    ]
      .filter(Boolean)
      .join('\n');
  }

  const renderNavItem = (item: NavItem) => {
    const Icon = item.icon;
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.end}
        className={({ isActive }) => `nav-link${isActive ? ' nav-link-active' : ''}`}
      >
        <Icon size={18} aria-hidden="true" />
        <span>{item.label}</span>
      </NavLink>
    );
  };

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {navOpen && (
        <div className="nav-overlay" onClick={() => setNavOpen(false)} aria-hidden="true" />
      )}

      <aside className={`sidebar${navOpen ? ' sidebar-open' : ''}`} aria-label="Primary navigation">
        <div className="sidebar-brand">
          <Link to="/" className="brand-link" aria-label="SmartWaste dashboard home">
            <span className="brand-mark" aria-hidden="true">
              <Recycle size={22} />
            </span>
            <span className="brand-text">
              <strong>SmartWaste</strong>
              <small>IoT Operations</small>
            </span>
          </Link>
          <button
            type="button"
            className="icon-btn sidebar-close"
            onClick={() => setNavOpen(false)}
            aria-label="Close navigation menu"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="sidebar-scroll">
          <div className="nav-section">
            <span className="nav-section-label">Monitoring</span>
            <nav className="nav-list">{navItems.map(renderNavItem)}</nav>
          </div>
          <div className="nav-section">
            <span className="nav-section-label">System</span>
            <nav className="nav-list">{SYSTEM_NAV.map(renderNavItem)}</nav>
          </div>
        </div>

        <div className="sidebar-footer">
          {user && (
            <div className="sidebar-user">
              <div className="sidebar-user-main">
                <strong>{user.username}</strong>
                <span className={`role-chip role-${user.role.toLowerCase()}`}>{user.role}</span>
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm sidebar-signout"
                onClick={() => void logout()}
                title="Sign out"
              >
                <LogOut size={14} aria-hidden="true" /> Sign out
              </button>
            </div>
          )}
          <div className="sidebar-footer-row">
            <span className="sidebar-status-dot" aria-hidden="true" />
            <span>HTTP polling architecture</span>
          </div>
          <small>Smart Waste Management · v{config.data?.version ?? '1.0.0'}</small>
        </div>
      </aside>

      <div className="app-main">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="icon-btn topbar-menu"
              onClick={() => setNavOpen(true)}
              aria-label="Open navigation menu"
              aria-expanded={navOpen}
            >
              <Menu size={20} aria-hidden="true" />
            </button>
            <span className="topbar-title">{sectionTitle(location.pathname)}</span>
          </div>

          <div className="topbar-right">
            <Link
              to="/settings"
              className="topbar-chip topbar-refresh"
              title="Change how often dashboard data refreshes in Settings"
            >
              <RefreshCw size={13} aria-hidden="true" />
              <span>{refreshMs === 0 ? 'Auto-refresh paused' : `Auto-refresh ${refreshLabel.toLowerCase()}`}</span>
            </Link>

            {config.data && (
              <Link to="/settings" className="topbar-chip topbar-chip-plain" title="Data source mode">
                <DataModeBadge mode={config.data.data_mode} compact />
              </Link>
            )}

            <Link to="/settings" className={`topbar-chip health-chip health-${healthTone}`} title={healthTitle}>
              <span className="health-dot" aria-hidden="true" />
              <span>{healthLabel}</span>
            </Link>
          </div>
        </header>

        <main id="main-content" className="main-content" tabIndex={-1}>
          <div className="content-inner">
            <ErrorBoundary key={location.pathname}>
              <Suspense fallback={<LoadingState label="Loading page…" />}>
                <Outlet />
              </Suspense>
            </ErrorBoundary>
          </div>
          <footer className="app-footer">
            <span>Smart Waste Management &amp; Bin Level Detection System</span>
            <span>
              {health.data
                ? `Backend v${health.data.version} · ${health.data.environment}`
                : 'Backend status unavailable'}
            </span>
          </footer>
        </main>
      </div>
    </div>
  );
}
