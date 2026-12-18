import {
  Activity,
  Bell,
  CircuitBoard,
  FlaskConical,
  Info,
  Radio,
  RadioTower,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import type { BinStatus, Reading } from '../api/types';
import { listBins, listReadings } from '../api/endpoints';
import { DataModeBadge, DataModeBanner } from '../components/DataModeBadge';
import { FillBar } from '../components/FillBar';
import { PageHeader } from '../components/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { SensorBadge, StatusBadge } from '../components/StatusBadge';
import { useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import {
  STATUS_COLORS,
  STATUS_META,
  STATUS_ORDER,
  formatDateTime,
  formatPercent,
  formatRelativeTime,
  pluralize,
  sourceLabel,
} from '../utils/format';

function isFresh(lastSeenAt: string | null, now: number): boolean {
  if (!lastSeenAt) return false;
  const seen = new Date(lastSeenAt).getTime();
  if (Number.isNaN(seen)) return false;
  return now - seen <= 15000;
}

function readingFill(reading: Reading): string {
  return reading.fill_percentage === null ? '—' : formatPercent(reading.fill_percentage, 1);
}

export function LiveMonitorPage() {
  const { refreshMs, refreshLabel } = useSettings();
  const [statusFilter, setStatusFilter] = useState<BinStatus | 'ALL'>('ALL');

  const bins = useResource((signal) => listBins({}, signal), refreshMs);
  const readings = useResource(
    (signal) => listReadings({ page: 1, page_size: 20 }, signal),
    refreshMs,
  );

  const refreshAll = () => {
    bins.refresh();
    readings.refresh();
  };

  const allBins = bins.data?.items ?? [];
  const counts = useMemo(() => {
    const next: Record<string, number> = {};
    for (const bin of allBins) next[bin.current_status] = (next[bin.current_status] ?? 0) + 1;
    return next;
  }, [allBins]);

  const visibleBins = useMemo(
    () => (statusFilter === 'ALL' ? allBins : allBins.filter((bin) => bin.current_status === statusFilter)),
    [allBins, statusFilter],
  );

  const now = Date.now();
  const liveCount = allBins.filter((bin) => isFresh(bin.last_seen_at, now)).length;
  const lastUpdated = bins.lastUpdatedAt ?? readings.lastUpdatedAt;
  const paused = refreshMs === 0;

  const dataMode = !bins.data || bins.data.total === 0
    ? 'simulation'
    : bins.data.hardware === 0
      ? 'simulation'
      : bins.data.simulated === 0
        ? 'hardware'
        : 'mixed';

  const header = (
    <PageHeader
      eyebrow="Real-time view"
      title="Live monitoring"
      subtitle="Current fill, sensor health and connectivity for every registered bin."
      actions={
        <>
          <button type="button" className="btn btn-secondary" onClick={refreshAll}>
            <RefreshIcon spinning={bins.refreshing || readings.refreshing} />
            Refresh
          </button>
          <Link to="/bins" className="btn btn-primary">
            <Trash2 size={15} aria-hidden="true" />
            Manage bins
          </Link>
        </>
      }
    />
  );

  if (bins.loading && !bins.data) {
    return (
      <>
        {header}
        <LoadingState label="Loading live bin state…" />
      </>
    );
  }

  if (bins.error && !bins.data) {
    return (
      <>
        {header}
        <ErrorState message={bins.error} onRetry={refreshAll} />
      </>
    );
  }

  return (
    <>
      {header}

      <div className="page-stack">
        {bins.error && bins.data && (
          <Notice tone="warning">
            Refresh failed: {bins.error} Showing the last successfully loaded state.
          </Notice>
        )}

        <div className={`live-status-bar${paused ? ' live-status-paused' : ''}`}>
          <div className="live-status-main">
            <span className={`live-dot${paused ? ' live-dot-paused' : ''}`} aria-hidden="true" />
            <div>
              <strong>{paused ? 'Auto-refresh paused' : 'Live polling active'}</strong>
              <span>
                {paused
                  ? 'Use Refresh to fetch the latest state manually.'
                  : `Fetching latest state ${refreshLabel.toLowerCase()}.`}{' '}
                {lastUpdated ? `Last updated ${formatRelativeTime(lastUpdated.toISOString())}.` : ''}
              </span>
            </div>
          </div>
          <div className="live-status-chips">
            <span className="live-chip">
              <RadioTower size={14} aria-hidden="true" />
              {pluralize(liveCount, 'bin')} seen in the last 15 s
            </span>
            {bins.data && <DataModeBadge mode={dataMode} />}
          </div>
        </div>

        <Notice tone="info" icon>
          <span className="notice-inline-icon">
            <Info size={14} aria-hidden="true" /> Transport note:
          </span>{' '}
          Bins publish telemetry over MQTT; this dashboard does not use WebSockets and reads the latest
          backend state via HTTP polling. {paused ? 'Polling is currently paused in Settings.' : `Polling interval: ${refreshLabel.toLowerCase()}.`}
        </Notice>

        {bins.data && (
          <DataModeBanner
            mode={dataMode}
            simulatedBins={bins.data.simulated}
            hardwareBins={bins.data.hardware}
          />
        )}

        {allBins.length === 0 ? (
          <div className="card">
            <div className="card-body">
              <EmptyState
                icon={Radio}
                title="No bins to monitor yet"
                message="Register bins on the All Bins page, then start the simulator or connect an ESP32 node to see live telemetry here."
                action={
                  <Link to="/bins" className="btn btn-primary btn-sm">
                    Go to bin registry
                  </Link>
                }
              />
            </div>
          </div>
        ) : (
          <>
            <div className="filter-chips" role="group" aria-label="Filter bins by status">
              <button
                type="button"
                className={`filter-chip${statusFilter === 'ALL' ? ' filter-chip-active' : ''}`}
                onClick={() => setStatusFilter('ALL')}
                aria-pressed={statusFilter === 'ALL'}
              >
                All{' '}
                <span className="chip-count">{allBins.length}</span>
              </button>
              {STATUS_ORDER.map((status) => (
                <button
                  key={status}
                  type="button"
                  className={`filter-chip${statusFilter === status ? ' filter-chip-active' : ''}`}
                  onClick={() => setStatusFilter(status)}
                  aria-pressed={statusFilter === status}
                >
                  <span
                    className="legend-dot"
                    style={{ backgroundColor: STATUS_COLORS[status] }}
                    aria-hidden="true"
                  />
                  {STATUS_META[status].label}{' '}
                  <span className="chip-count">{counts[status] ?? 0}</span>
                </button>
              ))}
            </div>

            {visibleBins.length === 0 ? (
              <div className="card">
                <div className="card-body">
                  <EmptyState
                    compact
                    icon={Activity}
                    title={`No bins are currently ${statusFilter === 'ALL' ? 'available' : STATUS_META[statusFilter].label.toLowerCase()}`}
                    message="Choose another status filter to see the rest of the network."
                    action={
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setStatusFilter('ALL')}
                      >
                        Show all bins
                      </button>
                    }
                  />
                </div>
              </div>
            ) : (
              <section className="live-grid" aria-label="Live bin cards">
                {visibleBins.map((bin) => {
                  const fresh = isFresh(bin.last_seen_at, now) && bin.current_status !== 'OFFLINE';
                  return (
                    <article
                      key={bin.bin_id}
                      className={`live-card live-card-${bin.current_status.toLowerCase()}`}
                    >
                      <div className="live-card-head">
                        <div>
                          <Link to={`/bins/${bin.bin_id}`} className="live-card-id">
                            {bin.bin_id}
                          </Link>
                          <p className="live-card-location">{bin.location}</p>
                        </div>
                        <div className="live-card-badges">
                          <StatusBadge status={bin.current_status} />
                          {fresh && (
                            <span className="live-pulse-label" title="Telemetry received within the last 15 seconds">
                              <span className="live-dot live-dot-sm" aria-hidden="true" />
                              live
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="live-card-fill">
                        <div className="live-card-fill-value">
                          {bin.current_fill_percentage !== null ? (
                            <>
                              {formatPercent(bin.current_fill_percentage, 1)}
                              <small>full</small>
                            </>
                          ) : (
                            <span className="fill-hero-empty">No valid fill</span>
                          )}
                        </div>
                        <FillBar
                          value={bin.current_fill_percentage}
                          status={bin.current_status}
                          size="md"
                          showValue={false}
                          label={`${bin.bin_id} fill level`}
                        />
                      </div>

                      <dl className="live-card-facts">
                        <div>
                          <dt>Sensor</dt>
                          <dd>
                            <SensorBadge status={bin.current_sensor_status} />
                          </dd>
                        </div>
                        <div>
                          <dt>Filtered distance</dt>
                          <dd>
                            {bin.last_distance_cm !== null ? `${bin.last_distance_cm.toFixed(1)} cm` : '—'}
                          </dd>
                        </div>
                        <div>
                          <dt>Last seen</dt>
                          <dd title={bin.last_seen_at ? formatDateTime(bin.last_seen_at) : 'No telemetry received'}>
                            {bin.last_seen_at ? formatRelativeTime(bin.last_seen_at) : 'Never'}
                          </dd>
                        </div>
                        <div>
                          <dt>Source</dt>
                          <dd>
                            <span className={`source-chip source-${bin.is_simulated ? 'simulated' : 'hardware'}`}>
                              {bin.is_simulated ? (
                                <FlaskConical size={12} aria-hidden="true" />
                              ) : (
                                <CircuitBoard size={12} aria-hidden="true" />
                              )}
                              {sourceLabel(bin.is_simulated)}
                            </span>
                          </dd>
                        </div>
                      </dl>

                      <div className="live-card-foot">
                        {bin.active_alert_count > 0 ? (
                          <Link
                            to={`/alerts?bin_id=${encodeURIComponent(bin.bin_id)}`}
                            className="alert-count-pill alert-count-link"
                          >
                            <Bell size={12} aria-hidden="true" />
                            {pluralize(bin.active_alert_count, 'active alert')}
                          </Link>
                        ) : (
                          <span className="muted small">No active alerts</span>
                        )}
                        <Link to={`/bins/${bin.bin_id}`} className="link-inline">
                          Details
                        </Link>
                      </div>
                    </article>
                  );
                })}
              </section>
            )}

            <section className="card" aria-labelledby="telemetry-events-heading">
              <div className="card-head">
                <div>
                  <h2 id="telemetry-events-heading">Latest telemetry events</h2>
                  <p className="card-subtitle">
                    Most recent readings across all bins, newest first (including sensor-error events).
                  </p>
                </div>
                <RefreshCw
                  size={18}
                  className={`card-head-icon${readings.refreshing ? ' spin' : ''}`}
                  aria-hidden="true"
                />
              </div>
              <div className="card-body">
                {readings.loading && !readings.data ? (
                  <LoadingState compact label="Loading telemetry events…" />
                ) : readings.error && !readings.data ? (
                  <ErrorState compact message={readings.error} onRetry={readings.refresh} />
                ) : !readings.data || readings.data.items.length === 0 ? (
                  <EmptyState
                    compact
                    icon={RadioTower}
                    title="No telemetry received yet"
                    message="Publish simulated telemetry (simulator/bin_simulator.py) or connect a hardware node to see events here."
                  />
                ) : (
                  <div className="table-wrap table-wrap-inner">
                    <table className="data-table compact-table">
                      <caption className="sr-only">Latest telemetry readings</caption>
                      <thead>
                        <tr>
                          <th scope="col">Recorded</th>
                          <th scope="col">Bin</th>
                          <th scope="col">Fill</th>
                          <th scope="col">Filtered dist.</th>
                          <th scope="col">Raw dist.</th>
                          <th scope="col">Sensor</th>
                          <th scope="col">Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {readings.data.items.map((reading) => (
                          <tr key={reading.id} className={reading.sensor_status !== 'OK' ? 'row-error' : undefined}>
                            <td title={formatDateTime(reading.recorded_at)}>
                              {formatRelativeTime(reading.recorded_at)}
                              <span className="cell-sub">{formatDateTime(reading.recorded_at)}</span>
                            </td>
                            <td>
                              <Link to={`/bins/${reading.bin_id}`} className="bin-link">
                                {reading.bin_id}
                              </Link>
                            </td>
                            <td>{readingFill(reading)}</td>
                            <td>{reading.distance_cm !== null ? `${reading.distance_cm.toFixed(1)} cm` : '—'}</td>
                            <td>
                              {reading.raw_distance_cm !== null ? `${reading.raw_distance_cm.toFixed(1)} cm` : '—'}
                            </td>
                            <td>
                              <SensorBadge status={reading.sensor_status} />
                            </td>
                            <td>
                              <StatusBadge status={reading.status} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {readings.data && readings.data.total > readings.data.items.length && (
                  <p className="footnote">
                    Showing the {readings.data.items.length} most recent of {readings.data.total} stored readings.
                  </p>
                )}
              </div>
            </section>
          </>
        )}
      </div>
    </>
  );
}
