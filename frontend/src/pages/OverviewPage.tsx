import {
  Activity,
  ArrowRight,
  Bell,
  ChartColumn,
  Gauge,
  Radio,
  Trash2,
  TrendingUp,
  Truck,
  Warehouse,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import type { BinStatus, Prediction } from '../api/types';
import { getOverview, getPredictions, listAlerts, listBins } from '../api/endpoints';
import { DataModeBanner } from '../components/DataModeBadge';
import { FillBar } from '../components/FillBar';
import { PageHeader } from '../components/PageHeader';
import { PredictionStateBadge } from '../components/PredictionStateBadge';
import { StatCard } from '../components/StatCard';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { AlertTypeBadge, StatusBadge } from '../components/StatusBadge';
import { useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import {
  STATUS_COLORS,
  STATUS_META,
  STATUS_ORDER,
  formatDateTime,
  formatDuration,
  formatNumber,
  formatPercent,
  formatRelativeTime,
  humanizeReason,
  pluralize,
} from '../utils/format';
import { binsNeedingAttention } from '../utils/telemetry';

function averageTone(average: number | null): 'good' | 'warn' | 'danger' | 'muted' {
  if (average === null) return 'muted';
  if (average < 50) return 'good';
  if (average < 80) return 'warn';
  return 'danger';
}

function sortPredictions(predictions: Prediction[]): Prediction[] {
  return predictions.slice().sort((a, b) => {
    if (a.is_prediction !== b.is_prediction) return a.is_prediction ? -1 : 1;
    if (a.is_prediction && b.is_prediction) {
      return (a.estimated_hours_to_full ?? Number.MAX_VALUE) - (b.estimated_hours_to_full ?? Number.MAX_VALUE);
    }
    return a.bin_id.localeCompare(b.bin_id);
  });
}

export function OverviewPage() {
  const { refreshMs } = useSettings();
  const overview = useResource(getOverview, refreshMs);
  const bins = useResource((signal) => listBins(undefined, signal), refreshMs);
  const alerts = useResource(
    (signal) => listAlerts({ status: 'active', page: 1, page_size: 5 }, signal),
    refreshMs,
  );
  const predictions = useResource(
    (signal) => getPredictions({ window_hours: 24 }, signal),
    refreshMs,
  );

  const refreshAll = () => {
    overview.refresh();
    bins.refresh();
    alerts.refresh();
    predictions.refresh();
  };

  const header = (
    <PageHeader
      eyebrow="Command centre"
      title="Operations overview"
      subtitle="Live fill levels, active alerts and collection priorities across the registered bin network."
      actions={
        <>
          <button className="btn btn-secondary" type="button" onClick={refreshAll}>
            <RefreshIcon spinning={overview.refreshing || bins.refreshing} />
            Refresh
          </button>
          <Link to="/live" className="btn btn-primary">
            <Radio size={16} aria-hidden="true" />
            Live monitor
          </Link>
        </>
      }
    />
  );

  if (overview.loading && !overview.data) {
    return (
      <>
        {header}
        <LoadingState label="Loading overview metrics…" />
      </>
    );
  }

  if (overview.error && !overview.data) {
    return (
      <>
        {header}
        <ErrorState message={overview.error} onRetry={refreshAll} />
      </>
    );
  }

  const data = overview.data;
  if (!data) return null;

  const attentionBins = bins.data ? binsNeedingAttention(bins.data.items, 5) : [];
  const attentionCount = bins.data
    ? bins.data.items.filter(
        (bin) => bin.current_status !== 'NORMAL' && bin.current_status !== 'MONITOR',
      ).length
    : 0;
  const totalForStatus = Math.max(data.total_bins, 1);
  const sortedPredictions = predictions.data ? sortPredictions(predictions.data.predictions) : [];
  const predictedBins = sortedPredictions.filter((item) => item.is_prediction);

  const highestTone: 'danger' | 'warn' | 'good' | 'muted' =
    data.highest_fill_bin === null
      ? 'muted'
      : data.highest_fill_bin.status === 'CRITICAL'
        ? 'danger'
        : data.highest_fill_bin.status === 'ALMOST_FULL' || data.highest_fill_bin.status === 'MONITOR'
          ? 'warn'
          : 'good';

  return (
    <>
      {header}

      <div className="page-stack">
        {overview.error && (
          <Notice tone="warning">
            Refresh failed: {overview.error} Showing the last successfully loaded data.{' '}
            <button type="button" className="link-btn" onClick={overview.refresh}>
              Retry now
            </button>
          </Notice>
        )}

        <DataModeBanner
          mode={data.data_mode}
          simulatedBins={data.simulated_bins}
          hardwareBins={data.hardware_bins}
        />

        <section className="stat-grid" aria-label="Key metrics">
          <StatCard
            label="Registered bins"
            value={formatNumber(data.total_bins)}
            icon={Warehouse}
            tone="info"
            hint={`${data.simulated_bins} simulated · ${data.hardware_bins} hardware`}
            to="/bins"
          />
          <StatCard
            label="Average fill level"
            value={formatPercent(data.average_fill_percentage, 1)}
            icon={Gauge}
            tone={averageTone(data.average_fill_percentage)}
            hint="Excludes offline bins from the average"
          />
          <StatCard
            label="Highest fill bin"
            value={data.highest_fill_bin ? data.highest_fill_bin.bin_id : '—'}
            icon={TrendingUp}
            tone={highestTone}
            hint={
              data.highest_fill_bin
                ? `${formatPercent(data.highest_fill_bin.fill_percentage, 1)} · ${data.highest_fill_bin.location}`
                : 'No valid fill readings yet'
            }
            to={data.highest_fill_bin ? `/bins/${data.highest_fill_bin.bin_id}` : undefined}
          />
          <StatCard
            label="Active alerts"
            value={formatNumber(data.active_alerts)}
            icon={Bell}
            tone={data.active_alerts > 0 ? 'danger' : 'good'}
            hint={
              data.active_alerts > 0
                ? `${data.unacknowledged_active_alerts} unacknowledged`
                : 'No open alerts'
            }
            to="/alerts"
          />
          <StatCard
            label="Readings (last 24 h)"
            value={formatNumber(data.readings_last_24h)}
            icon={Activity}
            tone="info"
            hint={`${formatNumber(data.total_readings)} stored in total`}
            to="/live"
          />
          <StatCard
            label="Collections (last 7 days)"
            value={formatNumber(data.collections_last_7_days)}
            icon={Truck}
            tone="default"
            hint="Manual and telemetry-detected drops"
            to="/analytics"
          />
        </section>

        <div className="grid-2 grid-2-wide-left">
          <section className="card" aria-labelledby="status-mix-heading">
            <div className="card-head">
              <div>
                <h2 id="status-mix-heading">Bin status distribution</h2>
                <p className="card-subtitle">Current state of all {pluralize(data.total_bins, 'registered bin')}.</p>
              </div>
              <Link to="/bins" className="link-inline">
                All bins <ArrowRight size={14} aria-hidden="true" />
              </Link>
            </div>
            <div className="card-body">
              {data.total_bins === 0 ? (
                <EmptyState
                  compact
                  icon={Trash2}
                  title="No bins registered yet"
                  message="Register bins through the form on the All Bins page or run the simulator to publish simulated telemetry."
                  action={
                    <Link to="/bins" className="btn btn-primary btn-sm">
                      Register bins
                    </Link>
                  }
                />
              ) : (
                <>
                  <div className="stacked-bar" role="img" aria-label="Bin counts by status">
                    {STATUS_ORDER.map((status) => {
                      const count = data.by_status[status] ?? 0;
                      if (count === 0) return null;
                      return (
                        <div
                          key={status}
                          className="stacked-bar-segment"
                          style={{
                            width: `${(count / totalForStatus) * 100}%`,
                            backgroundColor: STATUS_COLORS[status],
                          }}
                          title={`${STATUS_META[status].label}: ${count} ${pluralize(count, 'bin')}`}
                        />
                      );
                    })}
                  </div>
                  <ul className="status-breakdown">
                    {STATUS_ORDER.map((status: BinStatus) => {
                      const count = data.by_status[status] ?? 0;
                      const pct = data.total_bins > 0 ? Math.round((count / data.total_bins) * 100) : 0;
                      return (
                        <li key={status}>
                          <Link to={`/bins?status=${status}`} className="status-breakdown-row">
                            <span className="status-breakdown-name">
                              <span
                                className="legend-dot"
                                style={{ backgroundColor: STATUS_COLORS[status] }}
                                aria-hidden="true"
                              />
                              <span>
                                <strong>{STATUS_META[status].label}</strong>
                                <small>{STATUS_META[status].description}</small>
                              </span>
                            </span>
                            <span className="status-breakdown-count">
                              <strong>{count}</strong>
                              <small>{pct}%</small>
                            </span>
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </div>
          </section>

          <section className="card" aria-labelledby="attention-heading">
            <div className="card-head">
              <div>
                <h2 id="attention-heading">Needs attention</h2>
                <p className="card-subtitle">
                  {attentionCount > 0
                    ? `${pluralize(attentionCount, 'bin')} almost full, critical or offline.`
                    : 'Bins sorted by urgency.'}
                </p>
              </div>
              <Link to="/bins?status=CRITICAL" className="link-inline">
                Review bins <ArrowRight size={14} aria-hidden="true" />
              </Link>
            </div>
            <div className="card-body">
              {bins.loading && !bins.data ? (
                <LoadingState compact label="Loading bins…" />
              ) : bins.error && !bins.data ? (
                <ErrorState compact message={bins.error} onRetry={bins.refresh} />
              ) : attentionBins.length === 0 ? (
                <EmptyState
                  compact
                  icon={Gauge}
                  title="No bins need attention"
                  message={
                    bins.data && bins.data.total > 0
                      ? 'Every online bin is below the 80% almost-full threshold.'
                      : 'Register bins and start telemetry to see collection priorities here.'
                  }
                />
              ) : (
                <ul className="attention-list">
                  {attentionBins.map((bin) => (
                    <li key={bin.bin_id}>
                      <Link to={`/bins/${bin.bin_id}`} className="attention-row">
                        <div className="attention-main">
                          <div className="attention-title">
                            <strong>{bin.bin_id}</strong>
                            <StatusBadge status={bin.current_status} />
                            {bin.active_alert_count > 0 && (
                              <span className="alert-count-pill" title="Active alerts">
                                <Bell size={12} aria-hidden="true" />
                                {bin.active_alert_count}
                              </span>
                            )}
                          </div>
                          <span className="attention-location">{bin.location}</span>
                        </div>
                        <div className="attention-meter">
                          <FillBar
                            value={bin.current_fill_percentage}
                            status={bin.current_status}
                            label={`${bin.bin_id} fill level`}
                            size="sm"
                          />
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </div>

        <div className="grid-2">
          <section className="card" aria-labelledby="active-alerts-heading">
            <div className="card-head">
              <div>
                <h2 id="active-alerts-heading">Active alerts</h2>
                <p className="card-subtitle">Newest unresolved alerts across all bins.</p>
              </div>
              <Link to="/alerts" className="link-inline">
                View all <ArrowRight size={14} aria-hidden="true" />
              </Link>
            </div>
            <div className="card-body">
              {alerts.loading && !alerts.data ? (
                <LoadingState compact label="Loading alerts…" />
              ) : alerts.error && !alerts.data ? (
                <ErrorState compact message={alerts.error} onRetry={alerts.refresh} />
              ) : alerts.data && alerts.data.items.length === 0 ? (
                <EmptyState
                  compact
                  icon={Bell}
                  title="No active alerts"
                  message="Threshold, offline and sensor-error alerts will appear here as soon as they are raised."
                />
              ) : (
                <ul className="alert-preview-list">
                  {alerts.data?.items.map((alert) => (
                    <li key={alert.id} className="alert-preview-row">
                      <div className="alert-preview-top">
                        <AlertTypeBadge type={alert.alert_type} />
                        <Link to={`/bins/${alert.bin_id}`} className="bin-link">
                          {alert.bin_id}
                        </Link>
                        <span className="muted-time" title={formatDateTime(alert.created_at)}>
                          {formatRelativeTime(alert.created_at)}
                        </span>
                      </div>
                      <p className="alert-preview-message">{alert.message}</p>
                      <div className="alert-preview-meta">
                        {alert.fill_percentage !== null && (
                          <span>Fill at alert: {formatPercent(alert.fill_percentage, 1)}</span>
                        )}
                        <span className={alert.acknowledged ? 'ack-done' : 'ack-pending'}>
                          {alert.acknowledged ? 'Acknowledged' : 'Unacknowledged'}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="card" aria-labelledby="prediction-heading">
            <div className="card-head">
              <div>
                <h2 id="prediction-heading">Time-to-full estimates</h2>
                <p className="card-subtitle">
                  24-hour lookback · {pluralize(predictedBins.length, 'bin')} with a positive fill trend.
                </p>
              </div>
              <Link to="/analytics" className="link-inline">
                Analytics <ArrowRight size={14} aria-hidden="true" />
              </Link>
            </div>
            <div className="card-body">
              {predictions.loading && !predictions.data ? (
                <LoadingState compact label="Calculating estimates…" />
              ) : predictions.error && !predictions.data ? (
                <ErrorState compact message={predictions.error} onRetry={predictions.refresh} />
              ) : sortedPredictions.length === 0 ? (
                <EmptyState
                  compact
                  icon={ChartColumn}
                  title="No predictions yet"
                  message="Estimates need valid fill readings spread across at least 15 minutes."
                />
              ) : (
                <>
                  <ul className="prediction-list">
                    {sortedPredictions.slice(0, 4).map((prediction) => {
                      const severity = prediction.is_prediction
                        ? prediction.estimated_hours_to_full !== null &&
                          prediction.estimated_hours_to_full <= 6
                          ? 'urgent'
                          : 'normal'
                        : 'muted';
                      return (
                        <li key={prediction.bin_id} className="prediction-row">
                          <div className="prediction-main">
                            <Link to={`/bins/${prediction.bin_id}`} className="bin-link">
                              {prediction.bin_id}
                            </Link>
                            <span className="prediction-location">{prediction.location}</span>
                          </div>
                          <div className="prediction-meta">
                            {prediction.is_prediction ? (
                              <>
                                <strong className={`prediction-eta eta-${severity}`}>
                                  {formatDuration(prediction.estimated_hours_to_full)}
                                </strong>
                                {prediction.estimated_full_at && (
                                  <small>
                                    est. full {formatDateTime(prediction.estimated_full_at)}
                                  </small>
                                )}
                              </>
                            ) : (
                              <>
                                <PredictionStateBadge state={prediction.state} reason={prediction.reason} />
                                <small>{humanizeReason(prediction.reason)}</small>
                              </>
                            )}
                          </div>
                          <div className="prediction-fill">
                            {prediction.current_fill_percentage !== null ? (
                              <>
                                <strong>{formatPercent(prediction.current_fill_percentage, 1)}</strong>
                                <small>
                                  {prediction.fill_rate_pp_per_hour !== null
                                    ? `${prediction.fill_rate_pp_per_hour.toFixed(2)} pp/h`
                                    : 'rate n/a'}
                                </small>
                              </>
                            ) : (
                              <small>No fill data</small>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  <p className="footnote">
                    Statistical predictions from robust linear regression — not machine learning or a
                    guarantee. Bins without a qualifying trend are shown with an explicit state on the
                    Analytics page.
                  </p>
                </>
              )}
            </div>
          </section>
        </div>

        <p className="page-footnote">
          Status bands: NORMAL 0–49% · MONITOR 50–79% · ALMOST_FULL 80–89% · CRITICAL 90–100% · OFFLINE when no
          telemetry arrives in time.
        </p>
      </div>
    </>
  );
}
