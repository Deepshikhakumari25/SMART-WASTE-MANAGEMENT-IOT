import {
  BookOpen,
  CheckCircle2,
  CircleOff,
  Clock,
  Database,
  FlaskConical,
  Gauge,
  Info,
  RotateCcw,
  Settings2,
  SlidersHorizontal,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { apiBaseUrl } from '../api/client';
import { getConfig, getHealth } from '../api/endpoints';
import { DataModeBadge } from '../components/DataModeBadge';
import { FillBar } from '../components/FillBar';
import { PageHeader } from '../components/PageHeader';
import {
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { StatusBadge } from '../components/StatusBadge';
import {
  DEFAULT_REFRESH_MS,
  REFRESH_OPTIONS,
  secondaryPollMs,
  useSettings,
} from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import {
  DATA_MODE_META,
  formatDateTime,
  formatMinutes,
  formatRelativeTime,
} from '../utils/format';

function formatSeconds(value: number): string {
  return `${Number.isInteger(value) ? value : value.toFixed(1)} s`;
}

function docsUrl(): string | null {
  const base = apiBaseUrl();
  if (/^https?:\/\//i.test(base)) {
    try {
      const url = new URL(base.replace(/\/api$/i, ''));
      return `${url.origin}/docs`;
    } catch {
      return null;
    }
  }
  return null;
}

function MetricsList({ metrics }: { metrics: Record<string, number> }) {
  const entries = Object.entries(metrics);
  if (entries.length === 0) {
    return <span className="muted">No MQTT metrics recorded yet.</span>;
  }
  return (
    <dl className="metrics-grid">
      {entries.map(([key, value]) => (
        <div key={key}>
          <dt>{key.replace(/_/g, ' ')}</dt>
          <dd>{value.toLocaleString('en-US')}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SettingsPage() {
  const { refreshMs, refreshLabel, setRefreshMs, resetSettings } = useSettings();
  const config = useResource(getConfig, secondaryPollMs(refreshMs, 15000));
  const health = useResource(getHealth, secondaryPollMs(refreshMs, 10000));

  const refreshAll = () => {
    config.refresh();
    health.refresh();
  };

  const header = (
    <PageHeader
      eyebrow="System"
      title="Settings"
      subtitle="Dashboard refresh preferences, read-only runtime configuration and live service health."
      actions={
        <button type="button" className="btn btn-secondary" onClick={refreshAll}>
          <RefreshIcon spinning={config.refreshing || health.refreshing} />
          Refresh
        </button>
      }
    />
  );

  const docs = docsUrl();
  const healthData = health.data;
  const healthTone =
    healthData?.status === 'ok' ? 'ok' : healthData?.status === 'degraded' ? 'warn' : 'danger';

  return (
    <>
      {header}

      <div className="page-stack">
        <div className="settings-grid">
          <section className="card" aria-labelledby="preferences-heading">
            <div className="card-head">
              <div>
                <h2 id="preferences-heading">Dashboard preferences</h2>
                <p className="card-subtitle">
                  Stored in this browser only. Changes apply immediately on every page.
                </p>
              </div>
              <SlidersHorizontal size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              <fieldset className="radio-group">
                <legend className="field-label">Auto-refresh interval (HTTP polling)</legend>
                {REFRESH_OPTIONS.map((option) => (
                  <label
                    key={option.value}
                    className={`radio-card${refreshMs === option.value ? ' radio-card-active' : ''}`}
                  >
                    <input
                      type="radio"
                      name="refresh-interval"
                      value={option.value}
                      checked={refreshMs === option.value}
                      onChange={() => setRefreshMs(option.value)}
                    />
                    <span className="radio-card-copy">
                      <strong>{option.label}</strong>
                      <small>{option.hint}</small>
                    </span>
                    {refreshMs === option.value && (
                      <CheckCircle2 size={18} className="radio-check" aria-hidden="true" />
                    )}
                  </label>
                ))}
              </fieldset>

              <div className="pref-summary">
                <span>
                  Current behaviour: <strong>{refreshLabel}</strong>
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={resetSettings}
                  disabled={refreshMs === DEFAULT_REFRESH_MS}
                >
                  <RotateCcw size={14} aria-hidden="true" />
                  Reset defaults
                </button>
              </div>

              <Notice tone="info">
                <span className="notice-inline-icon">
                  <Info size={14} aria-hidden="true" /> How updates work:
                </span>{' '}
                Pages re-fetch data from the backend on this interval while the browser tab is visible. Polling pauses
                automatically in hidden tabs. This dashboard uses HTTP polling, not WebSockets; telemetry is ingested
                over MQTT by the backend. Selecting <strong>Paused</strong> leaves manual Refresh buttons working.
              </Notice>
            </div>
          </section>

          <section className="card" aria-labelledby="runtime-heading">
            <div className="card-head">
              <div>
                <h2 id="runtime-heading">Runtime configuration</h2>
                <p className="card-subtitle">Read-only values reported by the backend.</p>
              </div>
              <Settings2 size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              {config.loading && !config.data ? (
                <LoadingState compact label="Loading configuration…" />
              ) : config.error && !config.data ? (
                <ErrorState compact message={config.error} onRetry={config.refresh} />
              ) : config.data ? (
                <>
                  <dl className="profile-list">
                    <div>
                      <dt>Application</dt>
                      <dd>
                        {config.data.app_name}{' '}
                        <span className="muted">
                          v{config.data.version} · {config.data.environment}
                        </span>
                      </dd>
                    </div>
                    <div>
                      <dt>Data source mode</dt>
                      <dd>
                        <span className="inline-pair">
                          <DataModeBadge mode={config.data.data_mode} />
                          <span className="muted">
                            {DATA_MODE_META[
                              config.data.data_mode === 'hardware' || config.data.data_mode === 'mixed'
                                ? config.data.data_mode
                                : 'simulation'
                            ].description}
                          </span>
                        </span>
                      </dd>
                    </div>
                    <div>
                      <dt>Realtime transport</dt>
                      <dd>{config.data.realtime_transport} (no WebSocket push)</dd>
                    </div>
                    <div>
                      <dt>Offline timeout</dt>
                      <dd>
                        {formatSeconds(config.data.offline_after_seconds)} without telemetry marks a bin OFFLINE
                      </dd>
                    </div>
                    <div>
                      <dt>Sensor median filter</dt>
                      <dd>
                        Rolling window of {config.data.sensor_median_window} distance samples
                      </dd>
                    </div>
                    <div>
                      <dt>Collection drop threshold</dt>
                      <dd>
                        {config.data.collection_drop_threshold_percentage} pp decrease (to ≤ 20% fill) resets the
                        filter and records a telemetry-detected collection
                      </dd>
                    </div>
                    <div>
                      <dt>MQTT data topic</dt>
                      <dd>
                        <code className="code-chip">{config.data.mqtt_topics.data ?? '—'}</code>
                      </dd>
                    </div>
                    <div>
                      <dt>MQTT alert topic</dt>
                      <dd>
                        <code className="code-chip">{config.data.mqtt_topics.alert ?? '—'}</code>
                      </dd>
                    </div>
                  </dl>

                  <h3 className="subheading">Fill-level status thresholds</h3>
                  <div className="table-wrap table-wrap-inner">
                    <table className="data-table compact-table threshold-table">
                      <caption className="sr-only">Fill-level status bands</caption>
                      <thead>
                        <tr>
                          <th scope="col">Status</th>
                          <th scope="col">Range</th>
                          <th scope="col">Example meter</th>
                        </tr>
                      </thead>
                      <tbody>
                        {config.data.status_thresholds.map((threshold) => {
                          const mid =
                            threshold.status === 'NORMAL'
                              ? 25
                              : threshold.status === 'MONITOR'
                                ? 65
                                : threshold.status === 'ALMOST_FULL'
                                  ? 85
                                  : 95;
                          return (
                            <tr key={threshold.status}>
                              <td>
                                <StatusBadge status={threshold.status} />
                              </td>
                              <td>
                                {threshold.min_fill}–{threshold.max_fill}%{' '}
                                <span className="muted">({threshold.label})</span>
                              </td>
                              <td className="fill-cell">
                                <FillBar
                                  value={mid}
                                  status={threshold.status}
                                  size="sm"
                                  label={`${threshold.status} example`}
                                />
                              </td>
                            </tr>
                          );
                        })}
                        <tr>
                          <td>
                            <StatusBadge status="OFFLINE" />
                          </td>
                          <td colSpan={2}>
                            No telemetry for more than {formatSeconds(config.data.offline_after_seconds)} (or a
                            sensor error on the latest reading)
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>

                  {config.data.notes.length > 0 && (
                    <>
                      <h3 className="subheading">Backend notes</h3>
                      <ul className="notes-list">
                        {config.data.notes.map((note) => (
                          <li key={note}>{note}</li>
                        ))}
                      </ul>
                    </>
                  )}
                </>
              ) : null}
            </div>
          </section>
        </div>

        <section className="card" aria-labelledby="health-heading">
          <div className="card-head">
            <div>
              <h2 id="health-heading">System health</h2>
              <p className="card-subtitle">
                Database, MQTT broker connection and offline-monitor status from <code>GET /api/health</code>.
              </p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={health.refresh}>
              <RefreshIcon spinning={health.refreshing} />
              Re-check
            </button>
          </div>
          <div className="card-body">
            {health.loading && !health.data ? (
              <LoadingState compact label="Checking service health…" />
            ) : health.error && !health.data ? (
              <ErrorState
                compact
                message={`${health.error} The backend may be down or reporting an unhealthy database.`}
                onRetry={health.refresh}
              />
            ) : healthData ? (
              <>
                {health.error && (
                  <Notice tone="warning">
                    Latest health refresh failed: {health.error} Showing the last successful check.
                  </Notice>
                )}
                <div className={`health-banner health-banner-${healthTone}`}>
                  {healthTone === 'ok' ? (
                    <CheckCircle2 size={20} aria-hidden="true" />
                  ) : (
                    <WifiOff size={20} aria-hidden="true" />
                  )}
                  <div>
                    <strong>
                      {healthTone === 'ok'
                        ? 'All core services are healthy'
                        : healthTone === 'warn'
                          ? 'Backend is degraded — MQTT is not connected'
                          : 'Backend reported an unhealthy state'}
                    </strong>
                    <span>
                      Status: <code>{healthData.status}</code> · {healthData.service} v{healthData.version} ·{' '}
                      {healthData.environment} · checked {formatDateTime(healthData.timestamp)}
                      {health.lastUpdatedAt ? ` (${formatRelativeTime(health.lastUpdatedAt.toISOString())})` : ''}
                    </span>
                  </div>
                </div>

                <div className="health-grid">
                  <div className="health-panel">
                    <h3>
                      <Database size={16} aria-hidden="true" /> Database (PostgreSQL)
                    </h3>
                    <dl className="kv-list">
                      <div>
                        <dt>Connected</dt>
                        <dd>
                          {healthData.database.connected ? (
                            <span className="ok-text">
                              <CheckCircle2 size={14} aria-hidden="true" /> Yes
                            </span>
                          ) : (
                            <span className="error-text">
                              <CircleOff size={14} aria-hidden="true" /> No
                            </span>
                          )}
                        </dd>
                      </div>
                      {healthData.database.error && (
                        <div>
                          <dt>Error</dt>
                          <dd className="error-text">{healthData.database.error}</dd>
                        </div>
                      )}
                    </dl>
                  </div>

                  <div className="health-panel">
                    <h3>
                      {healthData.mqtt.connected ? (
                        <Wifi size={16} aria-hidden="true" />
                      ) : (
                        <WifiOff size={16} aria-hidden="true" />
                      )}{' '}
                      MQTT subscriber
                    </h3>
                    <dl className="kv-list">
                      <div>
                        <dt>Enabled</dt>
                        <dd>{healthData.mqtt.enabled ? 'Yes' : 'No (disabled by configuration)'}</dd>
                      </div>
                      <div>
                        <dt>Connected</dt>
                        <dd>
                          {healthData.mqtt.connected ? (
                            <span className="ok-text">
                              <CheckCircle2 size={14} aria-hidden="true" /> Yes
                            </span>
                          ) : (
                            <span className="error-text">
                              <CircleOff size={14} aria-hidden="true" /> No
                            </span>
                          )}
                        </dd>
                      </div>
                      <div>
                        <dt>Broker</dt>
                        <dd>
                          <code>
                            {healthData.mqtt.broker}:{healthData.mqtt.port}
                          </code>
                        </dd>
                      </div>
                      <div>
                        <dt>Client ID</dt>
                        <dd>
                          <code>{healthData.mqtt.client_id}</code>
                        </dd>
                      </div>
                      <div>
                        <dt>Subscribed topics</dt>
                        <dd>
                          {healthData.mqtt.topics.map((topic) => (
                            <code key={topic} className="code-chip code-chip-block">
                              {topic}
                            </code>
                          ))}
                        </dd>
                      </div>
                      <div>
                        <dt>Last connected</dt>
                        <dd title={healthData.mqtt.last_connected_at ?? undefined}>
                          {healthData.mqtt.last_connected_at
                            ? `${formatDateTime(healthData.mqtt.last_connected_at)} (${formatRelativeTime(healthData.mqtt.last_connected_at)})`
                            : '—'}
                        </dd>
                      </div>
                      <div>
                        <dt>Last disconnected</dt>
                        <dd title={healthData.mqtt.last_disconnected_at ?? undefined}>
                          {healthData.mqtt.last_disconnected_at
                            ? `${formatDateTime(healthData.mqtt.last_disconnected_at)} (${formatRelativeTime(healthData.mqtt.last_disconnected_at)})`
                            : '—'}
                        </dd>
                      </div>
                      {healthData.mqtt.last_error && (
                        <div>
                          <dt>Last error</dt>
                          <dd className="error-text">{healthData.mqtt.last_error}</dd>
                        </div>
                      )}
                      <div>
                        <dt>Ingestion metrics</dt>
                        <dd>
                          <MetricsList metrics={healthData.mqtt.metrics} />
                        </dd>
                      </div>
                    </dl>
                  </div>

                  <div className="health-panel">
                    <h3>
                      <Clock size={16} aria-hidden="true" /> Offline monitor
                    </h3>
                    <dl className="kv-list">
                      <div>
                        <dt>Enabled</dt>
                        <dd>{healthData.offline_monitor.enabled ? 'Yes' : 'No'}</dd>
                      </div>
                      <div>
                        <dt>Running</dt>
                        <dd>
                          {healthData.offline_monitor.running ? (
                            <span className="ok-text">
                              <CheckCircle2 size={14} aria-hidden="true" /> Yes
                            </span>
                          ) : (
                            <span className="muted">No</span>
                          )}
                        </dd>
                      </div>
                      <div>
                        <dt>Check interval</dt>
                        <dd>{formatMinutes(Math.round(healthData.offline_monitor.interval_seconds))}</dd>
                      </div>
                      <div>
                        <dt>Offline after</dt>
                        <dd>{formatSeconds(healthData.offline_monitor.offline_after_seconds)}</dd>
                      </div>
                      <div>
                        <dt>Last run</dt>
                        <dd title={healthData.offline_monitor.last_run_at ?? undefined}>
                          {healthData.offline_monitor.last_run_at
                            ? formatDateTime(healthData.offline_monitor.last_run_at)
                            : 'Not run yet'}
                        </dd>
                      </div>
                      <div>
                        <dt>Bins marked offline on last run</dt>
                        <dd>{healthData.offline_monitor.last_marked_offline}</dd>
                      </div>
                    </dl>
                  </div>
                </div>
              </>
            ) : null}
          </div>
        </section>

        <div className="settings-grid">
          <section className="card" aria-labelledby="api-heading">
            <div className="card-head">
              <div>
                <h2 id="api-heading">API &amp; documentation</h2>
                <p className="card-subtitle">Where this dashboard sends its requests.</p>
              </div>
              <BookOpen size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              <dl className="profile-list">
                <div>
                  <dt>API base URL (browser)</dt>
                  <dd>
                    <code className="code-chip">{apiBaseUrl()}</code>
                  </dd>
                </div>
                <div>
                  <dt>Health endpoint</dt>
                  <dd>
                    <code className="code-chip">GET {apiBaseUrl()}/health</code>
                  </dd>
                </div>
                <div>
                  <dt>Interactive API docs</dt>
                  <dd>
                    {docs ? (
                      <a href={docs} target="_blank" rel="noreferrer" className="link-inline">
                        Open FastAPI Swagger UI <span aria-hidden="true">↗</span>
                      </a>
                    ) : (
                      <span>
                        Served by the backend at <code>/docs</code> (and <code>/redoc</code>). The Vite dev server
                        proxies only <code>/api</code>.
                      </span>
                    )}
                  </dd>
                </div>
              </dl>
            </div>
          </section>

          <section className="card" aria-labelledby="about-heading">
            <div className="card-head">
              <div>
                <h2 id="about-heading">About this dashboard</h2>
                <p className="card-subtitle">Project scope and data labelling.</p>
              </div>
              <Gauge size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              <ul className="notes-list notes-list-spaced">
                <li>
                  <strong>Data pipeline:</strong> HC-SR04 sensor (or simulator) → ESP32 / Python simulator →
                  Wi-Fi/MQTT → Mosquitto → FastAPI → PostgreSQL → this React dashboard.
                </li>
                <li>
                  <strong>Simulation transparency:</strong> simulated bins are labelled in the top bar, banners,
                  tables and bin details. A bin's source is fixed when it is registered.
                </li>
                <li>
                  <strong>Predictions:</strong> time-to-full values are statistical estimates (robust linear
                  regression) and are explicitly labelled — not machine learning and not guarantees.
                </li>
                <li>
                  <strong>Collections:</strong> record them manually on a bin's detail page. Automatic resets are
                  detected when telemetry shows a sharp drop from {config.data?.collection_drop_threshold_percentage ?? 25}{' '}
                  percentage points to ≤ 20% fill.
                </li>
                <li>
                  <strong>Quick links:</strong> <Link to="/live" className="link-inline">Live monitoring</Link>,{' '}
                  <Link to="/analytics" className="link-inline">Analytics &amp; predictions</Link>,{' '}
                  <Link to="/map" className="link-inline">Smart City Map</Link>.
                </li>
              </ul>
              {config.data && (
                <p className="footnote">
                  <FlaskConical size={13} aria-hidden="true" /> Status shown as{' '}
                  <DataModeBadge mode={config.data.data_mode} compact /> reflects registered bin sources.
                </p>
              )}
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
