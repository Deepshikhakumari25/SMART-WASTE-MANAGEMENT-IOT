import {
  Bell,
  BellRing,
  CheckCheck,
  CircleCheck,
  FilterX,
  Info,
  RefreshCw,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { Alert, AlertStatusFilter, AlertType } from '../api/types';
import { getErrorMessage } from '../api/client';
import { acknowledgeAlert, listAlerts, listBins } from '../api/endpoints';
import { DataModeBanner } from '../components/DataModeBadge';
import { PageHeader } from '../components/PageHeader';
import { Pagination } from '../components/Pagination';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { AlertTypeBadge } from '../components/StatusBadge';
import { useAuth } from '../auth/AuthContext';
import { secondaryPollMs, useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import {
  ALERT_TYPES,
  ALERT_TYPE_META,
  formatDateTime,
  formatPercent,
  formatRelativeTime,
  pluralize,
} from '../utils/format';

const PAGE_SIZE = 10;

const STATUS_TABS: { value: AlertStatusFilter; label: string }[] = [
  { value: 'active', label: 'Active' },
  { value: 'resolved', label: 'Resolved' },
  { value: 'all', label: 'All' },
];

const ACK_OPTIONS: { value: 'all' | 'unacknowledged' | 'acknowledged'; label: string }[] = [
  { value: 'all', label: 'Any acknowledgement' },
  { value: 'unacknowledged', label: 'Unacknowledged only' },
  { value: 'acknowledged', label: 'Acknowledged only' },
];

function parseStatus(value: string | null): AlertStatusFilter {
  return value === 'resolved' || value === 'all' ? value : 'active';
}

function parseAlertType(value: string | null): AlertType | '' {
  return (ALERT_TYPES as string[]).includes(value ?? '') ? (value as AlertType) : '';
}

function parseAck(value: string | null): 'all' | 'unacknowledged' | 'acknowledged' {
  return value === 'acknowledged' || value === 'unacknowledged' ? value : 'all';
}

function parsePage(value: string | null): number {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed >= 1 ? parsed : 1;
}

function alertTone(type: AlertType): string {
  return type.toLowerCase();
}

export function AlertsPage() {
  const { refreshMs } = useSettings();
  const { hasRole } = useAuth();
  const canOperate = hasRole('ADMIN', 'OPERATOR');
  const [searchParams, setSearchParams] = useSearchParams();

  const statusFilter = parseStatus(searchParams.get('status'));
  const binFilter = searchParams.get('bin_id') ?? '';
  const typeFilter = parseAlertType(searchParams.get('type'));
  const ackFilter = parseAck(searchParams.get('ack'));
  const page = parsePage(searchParams.get('page'));

  const [ackPending, setAckPending] = useState<Set<number>>(new Set());
  const [ackError, setAckError] = useState<string | null>(null);
  const [ackNotice, setAckNotice] = useState<string | null>(null);

  const bins = useResource((signal) => listBins({}, signal), secondaryPollMs(refreshMs, 15000));
  const alerts = useResource(
    (signal) =>
      listAlerts(
        {
          status: statusFilter,
          bin_id: binFilter || undefined,
          alert_type: typeFilter || undefined,
          acknowledged: ackFilter === 'all' ? undefined : ackFilter === 'acknowledged',
          page,
          page_size: PAGE_SIZE,
        },
        signal,
      ),
    refreshMs,
    [statusFilter, binFilter, typeFilter, ackFilter, page],
  );

  // If resolving alerts shrinks the result set below the current page, jump back.
  useEffect(() => {
    if (alerts.data && alerts.data.pages > 0 && page > alerts.data.pages) {
      const next = new URLSearchParams(searchParams);
      next.set('page', String(alerts.data.pages));
      setSearchParams(next, { replace: true });
    }
  }, [alerts.data, page, searchParams, setSearchParams]);

  const updateParams = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === '') next.delete(key);
      else next.set(key, value);
    }
    if (!('page' in patch)) next.delete('page');
    setSearchParams(next, { replace: true });
  };

  const clearFilters = () => {
    setSearchParams(new URLSearchParams(), { replace: true });
  };

  const hasFilters = Boolean(binFilter || typeFilter || ackFilter !== 'all' || statusFilter !== 'active');

  const handleAcknowledge = async (alert: Alert) => {
    setAckError(null);
    setAckNotice(null);
    setAckPending((previous) => new Set(previous).add(alert.id));
    try {
      await acknowledgeAlert(alert.id);
      setAckNotice(`Alert #${alert.id} for ${alert.bin_id} acknowledged.`);
      alerts.refresh();
    } catch (error) {
      setAckError(getErrorMessage(error));
    } finally {
      setAckPending((previous) => {
        const next = new Set(previous);
        next.delete(alert.id);
        return next;
      });
    }
  };

  const dataMode = useMemo(() => {
    if (!bins.data || bins.data.total === 0) return 'simulation';
    if (bins.data.hardware === 0) return 'simulation';
    if (bins.data.simulated === 0) return 'hardware';
    return 'mixed';
  }, [bins.data]);

  const header = (
    <PageHeader
      eyebrow="Incident queue"
      title="Alerts"
      subtitle="Threshold, connectivity and sensor-error alerts. Acknowledge alerts once an operator has seen them; they resolve automatically from telemetry or a recorded collection."
      actions={
        <button type="button" className="btn btn-secondary" onClick={() => alerts.refresh()}>
          <RefreshIcon spinning={alerts.refreshing} />
          Refresh
        </button>
      }
    />
  );

  const items = alerts.data?.items ?? [];

  return (
    <>
      {header}

      <div className="page-stack">
        {ackNotice && (
          <Notice tone="success">
            {ackNotice}{' '}
            <button type="button" className="link-btn" onClick={() => setAckNotice(null)}>
              Dismiss
            </button>
          </Notice>
        )}
        {ackError && <Notice tone="danger">Could not acknowledge alert: {ackError}</Notice>}
        {alerts.error && alerts.data && (
          <Notice tone="warning">
            Refresh failed: {alerts.error} Showing the last successfully loaded alerts.{' '}
            <button type="button" className="link-btn" onClick={alerts.refresh}>
              Retry now
            </button>
          </Notice>
        )}

        {bins.data && (
          <DataModeBanner
            mode={dataMode}
            simulatedBins={bins.data.simulated}
            hardwareBins={bins.data.hardware}
          />
        )}

        <section className="card" aria-label="Alert filters and list">
          <div className="alert-toolbar">
            <div className="tab-group" role="tablist" aria-label="Alert status">
              {STATUS_TABS.map((tab) => (
                <button
                  key={tab.value}
                  type="button"
                  role="tab"
                  aria-selected={statusFilter === tab.value}
                  className={`tab-btn${statusFilter === tab.value ? ' tab-btn-active' : ''}`}
                  onClick={() => updateParams({ status: tab.value === 'active' ? null : tab.value })}
                >
                  {tab.label}
                  {tab.value === 'active' && alerts.data && (
                    <span className="tab-count">{alerts.data.active_count}</span>
                  )}
                </button>
              ))}
            </div>

            <div className="alert-filters">
              <label className="select-field">
                <span className="sr-only">Filter by bin</span>
                <select
                  aria-label="Filter by bin"
                  value={binFilter}
                  onChange={(event) => updateParams({ bin_id: event.target.value || null })}
                >
                  <option value="">All bins</option>
                  {bins.data?.items.map((bin) => (
                    <option key={bin.bin_id} value={bin.bin_id}>
                      {bin.bin_id} — {bin.location}
                    </option>
                  ))}
                  {binFilter && !bins.data?.items.some((bin) => bin.bin_id === binFilter) && (
                    <option value={binFilter}>{binFilter}</option>
                  )}
                </select>
              </label>

              <label className="select-field">
                <span className="sr-only">Filter by alert type</span>
                <select
                  aria-label="Filter by alert type"
                  value={typeFilter}
                  onChange={(event) => updateParams({ type: event.target.value || null })}
                >
                  <option value="">All alert types</option>
                  {ALERT_TYPES.map((type) => (
                    <option key={type} value={type}>
                      {ALERT_TYPE_META[type].label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="select-field">
                <span className="sr-only">Filter by acknowledgement</span>
                <select
                  aria-label="Filter by acknowledgement"
                  value={ackFilter}
                  onChange={(event) =>
                    updateParams({ ack: event.target.value === 'all' ? null : event.target.value })
                  }
                >
                  {ACK_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>

              {hasFilters && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>
                  <FilterX size={15} aria-hidden="true" />
                  Reset filters
                </button>
              )}
            </div>
          </div>

          <div className="alert-list-summary" aria-live="polite">
            {alerts.data ? (
              <>
                <span>
                  <strong>{pluralize(alerts.data.total, 'alert')}</strong> match the current filters
                </span>
                <span className="muted">
                  {alerts.data.active_count} active for {binFilter ? binFilter : 'all bins'}
                </span>
              </>
            ) : (
              <span className="muted">Loading alerts…</span>
            )}
          </div>

          {alerts.loading && !alerts.data ? (
            <div className="card-body">
              <LoadingState label="Loading alerts…" />
            </div>
          ) : alerts.error && !alerts.data ? (
            <div className="card-body">
              <ErrorState message={alerts.error} onRetry={alerts.refresh} />
            </div>
          ) : items.length === 0 ? (
            <div className="card-body">
              {hasFilters ? (
                <EmptyState
                  icon={FilterX}
                  title="No alerts match these filters"
                  message="Try another status tab, bin, alert type or acknowledgement filter."
                  action={
                    <button type="button" className="btn btn-secondary btn-sm" onClick={clearFilters}>
                      Reset filters
                    </button>
                  }
                />
              ) : statusFilter === 'active' ? (
                <EmptyState
                  icon={Bell}
                  title="No active alerts"
                  message="Nothing needs attention right now. Threshold alerts are raised when fill crosses 50%, 80% or 90%, and connectivity/sensor alerts when telemetry stops or reports an error."
                />
              ) : (
                <EmptyState
                  icon={BellRing}
                  title="No alerts recorded yet"
                  message="Alerts appear here once telemetry crosses a threshold or a sensor/connectivity problem is detected."
                />
              )}
            </div>
          ) : (
            <ul className="alert-list">
              {items.map((alert) => {
                const pending = ackPending.has(alert.id);
                return (
                  <li key={alert.id} className={`alert-card alert-tone-${alertTone(alert.alert_type)}`}>
                    <div className="alert-card-main">
                      <div className="alert-card-head">
                        <AlertTypeBadge type={alert.alert_type} />
                        <Link to={`/bins/${alert.bin_id}`} className="bin-id-link">
                          {alert.bin_id}
                        </Link>
                        <span className="alert-id">Alert #{alert.id}</span>
                        {alert.resolved_at === null ? (
                          <span className="state-pill state-pill-active">Active</span>
                        ) : (
                          <span className="state-pill state-pill-resolved">Resolved</span>
                        )}
                      </div>
                      <p className="alert-card-message">{alert.message}</p>
                      <dl className="alert-card-meta">
                        <div>
                          <dt>Raised</dt>
                          <dd title={formatDateTime(alert.created_at)}>
                            {formatDateTime(alert.created_at)}{' '}
                            <span className="muted">({formatRelativeTime(alert.created_at)})</span>
                          </dd>
                        </div>
                        <div>
                          <dt>Fill at alert</dt>
                          <dd>{alert.fill_percentage !== null ? formatPercent(alert.fill_percentage, 1) : '—'}</dd>
                        </div>
                        <div>
                          <dt>Resolved</dt>
                          <dd>
                            {alert.resolved_at ? (
                              <span title={formatDateTime(alert.resolved_at)}>
                                {formatDateTime(alert.resolved_at)}{' '}
                                <span className="muted">({formatRelativeTime(alert.resolved_at)})</span>
                              </span>
                            ) : (
                              <span className="muted">Still active</span>
                            )}
                          </dd>
                        </div>
                      </dl>
                    </div>
                    <div className="alert-card-actions">
                      {alert.acknowledged ? (
                        <div className="ack-block ack-done">
                          <CheckCheck size={16} aria-hidden="true" />
                          <div>
                            <strong>Acknowledged</strong>
                            {alert.acknowledged_at && (
                              <small title={formatDateTime(alert.acknowledged_at)}>
                                {formatDateTime(alert.acknowledged_at)}
                              </small>
                            )}
                          </div>
                        </div>
                      ) : (
                        canOperate && (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => void handleAcknowledge(alert)}
                            disabled={pending}
                          >
                          {pending ? (
                            <>
                              <RefreshCw size={14} className="spin" aria-hidden="true" />
                              Acknowledging…
                            </>
                          ) : (
                            <>
                              <CircleCheck size={15} aria-hidden="true" />
                              Acknowledge
                            </>
                          )}
                        </button>
                        )
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {alerts.data && alerts.data.total > 0 && (
            <div className="card-body card-body-tight-top">
              <Pagination
                page={alerts.data.page}
                pages={alerts.data.pages}
                total={alerts.data.total}
                pageSize={alerts.data.page_size}
                itemLabel="alerts"
                onPageChange={(nextPage) =>
                  updateParams({ page: nextPage <= 1 ? null : String(nextPage) })
                }
              />
            </div>
          )}
        </section>

        <Notice tone="info">
          <span className="notice-inline-icon">
            <Info size={14} aria-hidden="true" /> Alert rules:
          </span>{' '}
          Threshold alerts are raised on a band change: MONITOR at 50%, ALMOST_FULL at 80%, CRITICAL at 90%. They
          resolve when readings return to NORMAL or when a collection is recorded. A bin with no telemetry for the
          configured timeout is marked OFFLINE and raises an OFFLINE alert; invalid sensor readings raise
          SENSOR_ERROR instead of falsely reporting a full bin.
        </Notice>
      </div>
    </>
  );
}
