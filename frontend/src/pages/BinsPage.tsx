import {
  ArrowRight,
  Bell,
  CircuitBoard,
  FilterX,
  FlaskConical,
  MapPin,
  Plus,
  Search,
  Trash2,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { BinCreatePayload, BinStatus } from '../api/types';
import { createBin, listBins } from '../api/endpoints';
import { DataModeBanner } from '../components/DataModeBadge';
import { FillBar } from '../components/FillBar';
import { Modal } from '../components/Modal';
import { PageHeader } from '../components/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { SensorBadge, StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../auth/AuthContext';
import { useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import { getErrorMessage } from '../api/client';
import {
  STATUS_META,
  STATUS_ORDER,
  formatDateTime,
  formatRelativeTime,
  pluralize,
  sourceLabel,
} from '../utils/format';
import { filterBinsBySearch } from '../utils/telemetry';

type SourceFilter = 'all' | 'simulated' | 'hardware';

function isBinStatus(value: string): value is BinStatus {
  return (STATUS_ORDER as string[]).includes(value);
}

interface RegisterFormState {
  bin_id: string;
  location: string;
  latitude: string;
  longitude: string;
  bin_depth_cm: string;
  sensor_min_cm: string;
  sensor_max_cm: string;
  installation_date: string;
  is_simulated: boolean;
}

const EMPTY_FORM: RegisterFormState = {
  bin_id: '',
  location: '',
  latitude: '12.9716',
  longitude: '77.5946',
  bin_depth_cm: '40',
  sensor_min_cm: '2',
  sensor_max_cm: '',
  installation_date: '',
  is_simulated: true,
};

function parseNumber(value: string): number | null {
  if (value.trim() === '') return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function validateBinForm(form: RegisterFormState): { payload?: BinCreatePayload; errors: string[] } {
  const errors: string[] = [];
  const binId = form.bin_id.trim();
  const location = form.location.trim();
  if (!binId) errors.push('Bin ID is required.');
  else if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(binId)) {
    errors.push('Bin ID must be 1–32 characters: letters, digits, underscore or hyphen, starting with a letter or digit.');
  }
  if (location.length < 2) errors.push('Location must contain at least 2 characters.');
  if (location.length > 255) errors.push('Location must be at most 255 characters.');

  const latitude = parseNumber(form.latitude);
  const longitude = parseNumber(form.longitude);
  if (latitude === null || latitude < -90 || latitude > 90) {
    errors.push('Latitude must be a number between -90 and 90.');
  }
  if (longitude === null || longitude < -180 || longitude > 180) {
    errors.push('Longitude must be a number between -180 and 180.');
  }

  const depth = parseNumber(form.bin_depth_cm);
  if (depth === null || depth <= 0 || depth > 400) {
    errors.push('Bin depth must be greater than 0 and at most 400 cm.');
  }
  const min = form.sensor_min_cm.trim() === '' ? 2 : parseNumber(form.sensor_min_cm);
  if (min === null || min < 0 || min > 400) {
    errors.push('Sensor minimum distance must be between 0 and 400 cm.');
  }
  const max = form.sensor_max_cm.trim() === '' ? null : parseNumber(form.sensor_max_cm);
  if (form.sensor_max_cm.trim() !== '' && (max === null || max <= 0 || max > 400)) {
    errors.push('Sensor maximum distance must be greater than 0 and at most 400 cm.');
  }
  if (depth !== null && min !== null && min >= depth) {
    errors.push('Sensor minimum distance must be less than the bin depth.');
  }
  if (min !== null && max !== null && max <= min) {
    errors.push('Sensor maximum distance must be greater than the sensor minimum distance.');
  }

  if (errors.length > 0) return { errors };

  const payload: BinCreatePayload = {
    bin_id: binId,
    location,
    latitude: latitude as number,
    longitude: longitude as number,
    bin_depth_cm: depth as number,
    sensor_min_cm: min as number,
    is_simulated: form.is_simulated,
  };
  if (max !== null) payload.sensor_max_cm = max;
  if (form.installation_date) payload.installation_date = form.installation_date;
  return { payload, errors };
}

interface RegisterBinModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (binId: string) => void;
}

function RegisterBinModal({ open, onClose, onCreated }: RegisterBinModalProps) {
  const [form, setForm] = useState<RegisterFormState>(EMPTY_FORM);
  const [errors, setErrors] = useState<string[]>([]);
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const reset = () => {
    setForm(EMPTY_FORM);
    setErrors([]);
    setServerError(null);
    setSubmitting(false);
  };

  const handleClose = () => {
    if (submitting) return;
    reset();
    onClose();
  };

  const update = <K extends keyof RegisterFormState>(key: K, value: RegisterFormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setServerError(null);
    const result = validateBinForm(form);
    setErrors(result.errors);
    if (!result.payload) return;

    setSubmitting(true);
    try {
      const created = await createBin(result.payload);
      reset();
      onCreated(created.bin_id);
    } catch (error) {
      setServerError(getErrorMessage(error));
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title="Register a bin"
      description="Creates a registry entry. A newly registered bin stays OFFLINE until its first valid telemetry message arrives."
      onClose={handleClose}
      size="lg"
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={handleClose} disabled={submitting}>
            Cancel
          </button>
          <button type="submit" form="register-bin-form" className="btn btn-primary" disabled={submitting}>
            {submitting ? 'Registering…' : 'Register bin'}
          </button>
        </>
      }
    >
      <form id="register-bin-form" className="form-grid" onSubmit={handleSubmit} noValidate>
        {errors.length > 0 && (
          <div className="form-span-2">
            <Notice tone="danger">
              <ul className="inline-error-list">
                {errors.map((error) => (
                  <li key={error}>{error}</li>
                ))}
              </ul>
            </Notice>
          </div>
        )}
        {serverError && (
          <div className="form-span-2">
            <Notice tone="danger">Registration failed: {serverError}</Notice>
          </div>
        )}

        <label className="field">
          <span className="field-label">Bin ID</span>
          <input
            className="input"
            value={form.bin_id}
            onChange={(event) => update('bin_id', event.target.value)}
            placeholder="e.g. BIN006"
            maxLength={32}
            required
          />
          <span className="field-hint">Letters, digits, underscore or hyphen; must be unique.</span>
        </label>

        <label className="field">
          <span className="field-label">Installation date (optional)</span>
          <input
            className="input"
            type="date"
            value={form.installation_date}
            onChange={(event) => update('installation_date', event.target.value)}
          />
        </label>

        <label className="field form-span-2">
          <span className="field-label">Location description</span>
          <input
            className="input"
            value={form.location}
            onChange={(event) => update('location', event.target.value)}
            placeholder="e.g. Botanical Garden - Main Entrance"
            maxLength={255}
            required
          />
        </label>

        <label className="field">
          <span className="field-label">Latitude</span>
          <input
            className="input"
            type="number"
            step="any"
            value={form.latitude}
            onChange={(event) => update('latitude', event.target.value)}
            required
          />
        </label>

        <label className="field">
          <span className="field-label">Longitude</span>
          <input
            className="input"
            type="number"
            step="any"
            value={form.longitude}
            onChange={(event) => update('longitude', event.target.value)}
            required
          />
        </label>

        <label className="field">
          <span className="field-label">Bin depth (cm)</span>
          <input
            className="input"
            type="number"
            step="any"
            min="0"
            value={form.bin_depth_cm}
            onChange={(event) => update('bin_depth_cm', event.target.value)}
            required
          />
          <span className="field-hint">Distance from the sensor to the empty bin bottom.</span>
        </label>

        <label className="field">
          <span className="field-label">Sensor minimum (cm)</span>
          <input
            className="input"
            type="number"
            step="any"
            min="0"
            value={form.sensor_min_cm}
            onChange={(event) => update('sensor_min_cm', event.target.value)}
          />
          <span className="field-hint">Must be less than the bin depth. Defaults to 2 cm.</span>
        </label>

        <label className="field">
          <span className="field-label">Sensor maximum (cm, optional)</span>
          <input
            className="input"
            type="number"
            step="any"
            min="0"
            value={form.sensor_max_cm}
            onChange={(event) => update('sensor_max_cm', event.target.value)}
            placeholder="Defaults to depth + 5 cm"
          />
          <span className="field-hint">Readings outside min–max are stored as sensor errors.</span>
        </label>

        <div className="field">
          <span className="field-label">Data source</span>
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={form.is_simulated}
              onChange={(event) => update('is_simulated', event.target.checked)}
            />
            <span>
              Simulated bin (demo data)
              <small>Uncheck for a physical ESP32 + HC-SR04 installation.</small>
            </span>
          </label>
        </div>
      </form>
    </Modal>
  );
}

export function BinsPage() {
  const { refreshMs } = useSettings();
  const { hasRole } = useAuth();
  const canRegister = hasRole('ADMIN');
  const [searchParams, setSearchParams] = useSearchParams();
  const statusParam = searchParams.get('status') ?? '';
  const statusFilter: BinStatus | '' = isBinStatus(statusParam) ? statusParam : '';
  const [search, setSearch] = useState('');
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all');
  const [showInactive, setShowInactive] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [createdNotice, setCreatedNotice] = useState<string | null>(null);

  const bins = useResource(
    (signal) => listBins({ include_inactive: showInactive }, signal),
    refreshMs,
    [showInactive],
  );

  const allItems = bins.data?.items ?? [];
  const filtered = useMemo(() => {
    let items = filterBinsBySearch(allItems, search);
    if (statusFilter) items = items.filter((bin) => bin.current_status === statusFilter);
    if (sourceFilter === 'simulated') items = items.filter((bin) => bin.is_simulated);
    if (sourceFilter === 'hardware') items = items.filter((bin) => !bin.is_simulated);
    return items;
  }, [allItems, search, statusFilter, sourceFilter]);

  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const bin of allItems) counts[bin.current_status] = (counts[bin.current_status] ?? 0) + 1;
    return counts;
  }, [allItems]);

  const hasFilters = Boolean(
    search.trim() || statusFilter || sourceFilter !== 'all' || showInactive,
  );

  const updateStatusFilter = (value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value) next.set('status', value);
    else next.delete('status');
    setSearchParams(next, { replace: true });
  };

  const clearFilters = () => {
    setSearch('');
    setSourceFilter('all');
    setShowInactive(false);
    const next = new URLSearchParams(searchParams);
    next.delete('status');
    setSearchParams(next, { replace: true });
  };

  const handleCreated = (binId: string) => {
    setModalOpen(false);
    setCreatedNotice(
      `Bin ${binId} registered. It will switch to an online status after its first valid telemetry reading.`,
    );
    bins.refresh();
  };

  const header = (
    <PageHeader
      eyebrow="Registry"
      title="All bins"
      subtitle="Every registered bin with its latest fill level, sensor state and active alerts."
      actions={
        <>
          <button className="btn btn-secondary" type="button" onClick={bins.refresh}>
            <RefreshIcon spinning={bins.refreshing} />
            Refresh
          </button>
          {canRegister && (
            <button
              className="btn btn-primary"
              type="button"
              onClick={() => {
                setCreatedNotice(null);
                setModalOpen(true);
              }}
            >
              <Plus size={16} aria-hidden="true" />
              Register bin
            </button>
          )}
        </>
      }
    />
  );

  return (
    <>
      {header}

      <div className="page-stack">
        {createdNotice && (
          <Notice tone="success">
            {createdNotice}{' '}
            <button type="button" className="link-btn" onClick={() => setCreatedNotice(null)}>
              Dismiss
            </button>
          </Notice>
        )}

        {bins.error && bins.data && (
          <Notice tone="warning">
            Refresh failed: {bins.error} Showing the last successfully loaded data.{' '}
            <button type="button" className="link-btn" onClick={bins.refresh}>
              Retry now
            </button>
          </Notice>
        )}

        {bins.data && (
          <DataModeBanner
            mode={bins.data.total === 0 ? 'simulation' : bins.data.hardware === 0 ? 'simulation' : bins.data.simulated === 0 ? 'hardware' : 'mixed'}
            simulatedBins={bins.data.simulated}
            hardwareBins={bins.data.hardware}
          />
        )}

        <section className="card" aria-label="Bin registry">
          <div className="filter-bar">
            <label className="search-field">
              <Search size={16} aria-hidden="true" />
              <span className="sr-only">Search bins by ID or location</span>
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search by bin ID or location…"
              />
            </label>

            <label className="select-field">
              <span className="sr-only">Filter by status</span>
              <select
                value={statusFilter}
                onChange={(event) => updateStatusFilter(event.target.value)}
                aria-label="Filter by status"
              >
                <option value="">All statuses ({allItems.length})</option>
                {STATUS_ORDER.map((status) => (
                  <option key={status} value={status}>
                    {STATUS_META[status].label} ({statusCounts[status] ?? 0})
                  </option>
                ))}
              </select>
            </label>

            <label className="select-field">
              <span className="sr-only">Filter by data source</span>
              <select
                value={sourceFilter}
                onChange={(event) => setSourceFilter(event.target.value as SourceFilter)}
                aria-label="Filter by data source"
              >
                <option value="all">All sources</option>
                <option value="simulated">Simulated</option>
                <option value="hardware">Hardware</option>
              </select>
            </label>

            <label className="checkbox-field checkbox-field-inline">
              <input
                type="checkbox"
                checked={showInactive}
                onChange={(event) => setShowInactive(event.target.checked)}
              />
              <span>Include inactive</span>
            </label>

            {hasFilters && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>
                <FilterX size={15} aria-hidden="true" />
                Clear filters
              </button>
            )}

            <span className="filter-summary" aria-live="polite">
              {bins.data
                ? `Showing ${filtered.length} of ${pluralize(bins.data.total, 'bin')}`
                : 'Loading bins…'}
            </span>
          </div>

          {bins.loading && !bins.data ? (
            <div className="card-body">
              <LoadingState label="Loading bin registry…" />
            </div>
          ) : bins.error && !bins.data ? (
            <div className="card-body">
              <ErrorState message={bins.error} onRetry={bins.refresh} />
            </div>
          ) : !bins.data || bins.data.total === 0 ? (
            <div className="card-body">
              <EmptyState
                icon={Trash2}
                title="No bins registered yet"
                message={
                  <>
                    Register your first bin here, or start the simulator which registers BIN001–BIN005
                    automatically: <code>python simulator/bin_simulator.py --list</code>
                  </>
                }
                action={
                  canRegister ? (
                    <button type="button" className="btn btn-primary" onClick={() => setModalOpen(true)}>
                      <Plus size={16} aria-hidden="true" />
                      Register bin
                    </button>
                  ) : undefined
                }
              />
            </div>
          ) : filtered.length === 0 ? (
            <div className="card-body">
              <EmptyState
                icon={FilterX}
                title="No bins match these filters"
                message="Try a different status, source or search term."
                action={
                  <button type="button" className="btn btn-secondary btn-sm" onClick={clearFilters}>
                    Clear filters
                  </button>
                }
              />
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table bins-table">
                <caption className="sr-only">Registered bins and their current telemetry state</caption>
                <thead>
                  <tr>
                    <th scope="col">Bin</th>
                    <th scope="col">Status</th>
                    <th scope="col">Fill level</th>
                    <th scope="col">Sensor</th>
                    <th scope="col">Last seen</th>
                    <th scope="col">Source</th>
                    <th scope="col" className="align-center">Alerts</th>
                    <th scope="col" className="align-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((bin) => (
                    <tr key={bin.bin_id}>
                      <td>
                        <Link to={`/bins/${bin.bin_id}`} className="bin-id-link">
                          {bin.bin_id}
                        </Link>
                        <span className="cell-sub">
                          <MapPin size={12} aria-hidden="true" /> {bin.location}
                        </span>
                        {!bin.active_status && <span className="muted-chip">Inactive</span>}
                      </td>
                      <td>
                        <StatusBadge status={bin.current_status} />
                      </td>
                      <td className="fill-cell">
                        <FillBar
                          value={bin.current_fill_percentage}
                          status={bin.current_status}
                          label={`${bin.bin_id} fill level`}
                          size="sm"
                        />
                      </td>
                      <td>
                        <SensorBadge status={bin.current_sensor_status} />
                      </td>
                      <td title={bin.last_seen_at ? formatDateTime(bin.last_seen_at) : 'No telemetry received yet'}>
                        {bin.last_seen_at ? formatRelativeTime(bin.last_seen_at) : 'Never'}
                        <span className="cell-sub">
                          {bin.last_reading_at ? `reading ${formatRelativeTime(bin.last_reading_at)}` : 'no reading'}
                        </span>
                      </td>
                      <td>
                        <span className={`source-chip source-${bin.is_simulated ? 'simulated' : 'hardware'}`}>
                          {bin.is_simulated ? (
                            <FlaskConical size={13} aria-hidden="true" />
                          ) : (
                            <CircuitBoard size={13} aria-hidden="true" />
                          )}
                          {sourceLabel(bin.is_simulated)}
                        </span>
                      </td>
                      <td className="align-center">
                        {bin.active_alert_count > 0 ? (
                          <Link
                            to={`/alerts?bin_id=${encodeURIComponent(bin.bin_id)}`}
                            className="alert-count-pill alert-count-link"
                            title={`${pluralize(bin.active_alert_count, 'active alert')}`}
                          >
                            <Bell size={12} aria-hidden="true" />
                            {bin.active_alert_count}
                          </Link>
                        ) : (
                          <span className="muted">0</span>
                        )}
                      </td>
                      <td className="align-right">
                        <Link to={`/bins/${bin.bin_id}`} className="btn btn-ghost btn-sm">
                          Details
                          <ArrowRight size={14} aria-hidden="true" />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <p className="page-footnote">
          <span className="legend-inline">
            <FlaskConical size={13} aria-hidden="true" /> Simulated
          </span>
          <span className="legend-inline">
            <CircuitBoard size={13} aria-hidden="true" /> Hardware
          </span>
          · Fill bands: NORMAL 0–49%, MONITOR 50–79%, ALMOST_FULL 80–89%, CRITICAL 90–100%.
        </p>
      </div>

      <RegisterBinModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onCreated={handleCreated}
      />
    </>
  );
}
