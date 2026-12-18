import {
  Activity,
  ArrowLeft,
  Bell,
  CheckCheck,
  CircuitBoard,
  Clock,
  FlaskConical,
  Gauge,
  History,
  Map as MapIcon,
  MapPin,
  Pencil,
  Power,
  PowerOff,
  Ruler,
  Thermometer,
  Trash2,
  Truck,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Link, useNavigate, useParams } from 'react-router-dom';
import type { Bin, BinUpdatePayload, CollectionCreatePayload, Reading } from '../api/types';
import { getErrorMessage } from '../api/client';
import {
  acknowledgeAlert,
  createCollection,
  deleteBin,
  getBin,
  getPredictions,
  listCollections,
  listReadings,
  updateBin,
} from '../api/endpoints';
import { FillBar } from '../components/FillBar';
import { Modal } from '../components/Modal';
import { PageHeader } from '../components/PageHeader';
import { PredictionStateBadge } from '../components/PredictionStateBadge';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { AlertTypeBadge, SensorBadge, StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../auth/AuthContext';
import { useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import {
  CONFIDENCE_LABELS,
  STATUS_META,
  formatDateTime,
  formatDuration,
  formatNumber,
  formatPercent,
  formatRate,
  formatRelativeTime,
  humanizeReason,
  pluralize,
  sourceLabel,
} from '../utils/format';
import { buildFillSeries } from '../utils/telemetry';

function readingFill(reading: Reading): string {
  return reading.fill_percentage === null ? '—' : formatPercent(reading.fill_percentage, 1);
}

function readingDistance(reading: Reading, key: 'distance_cm' | 'raw_distance_cm'): string {
  const value = reading[key];
  return value === null ? '—' : `${value.toFixed(1)} cm`;
}

interface CollectionModalProps {
  open: boolean;
  binId: string;
  onClose: () => void;
  onCreated: () => void;
}

function CollectionModal({ open, binId, onClose, onCreated }: CollectionModalProps) {
  const [collectedBy, setCollectedBy] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const reset = () => {
    setCollectedBy('');
    setNotes('');
    setError(null);
    setSubmitting(false);
  };

  const handleClose = () => {
    if (submitting) return;
    reset();
    onClose();
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    const payload: CollectionCreatePayload = {};
    if (collectedBy.trim()) payload.collected_by = collectedBy.trim();
    if (notes.trim()) payload.notes = notes.trim();
    try {
      await createCollection(binId, payload);
      reset();
      onCreated();
    } catch (err) {
      setError(getErrorMessage(err));
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`Record collection for ${binId}`}
      description="Creates a collection record and resolves all active alerts for this bin. Measured fill and status are not overwritten: they update when the next sensor reading arrives."
      onClose={handleClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={handleClose} disabled={submitting}>
            Cancel
          </button>
          <button type="submit" form="collection-form" className="btn btn-primary" disabled={submitting}>
            {submitting ? 'Recording…' : 'Record collection'}
          </button>
        </>
      }
    >
      <form id="collection-form" className="form-grid" onSubmit={handleSubmit}>
        {error && (
          <div className="form-span-2">
            <Notice tone="danger">Could not record the collection: {error}</Notice>
          </div>
        )}
        <label className="field form-span-2">
          <span className="field-label">Collected by (optional)</span>
          <input
            className="input"
            value={collectedBy}
            onChange={(event) => setCollectedBy(event.target.value)}
            placeholder="e.g. Crew 3 — A. Kumar"
            maxLength={100}
          />
        </label>
        <label className="field form-span-2">
          <span className="field-label">Notes (optional)</span>
          <textarea
            className="input textarea"
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            placeholder="e.g. Bin emptied and liner replaced."
            rows={3}
            maxLength={500}
          />
        </label>
      </form>
    </Modal>
  );
}

interface EditFormState {
  location: string;
  latitude: string;
  longitude: string;
  bin_depth_cm: string;
  sensor_min_cm: string;
  sensor_max_cm: string;
  installation_date: string;
}

function editFormFromBin(bin: Bin): EditFormState {
  return {
    location: bin.location,
    latitude: String(bin.latitude),
    longitude: String(bin.longitude),
    bin_depth_cm: String(bin.bin_depth_cm),
    sensor_min_cm: String(bin.sensor_min_cm),
    sensor_max_cm: String(bin.sensor_max_cm),
    installation_date: bin.installation_date,
  };
}

function validateEditForm(form: EditFormState): { payload?: BinUpdatePayload; errors: string[] } {
  const errors: string[] = [];
  const location = form.location.trim();
  if (location.length < 2) errors.push('Location must contain at least 2 characters.');
  if (location.length > 255) errors.push('Location must be at most 255 characters.');

  const parse = (value: string): number | null => {
    if (value.trim() === '') return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  };
  const latitude = parse(form.latitude);
  const longitude = parse(form.longitude);
  const depth = parse(form.bin_depth_cm);
  const min = parse(form.sensor_min_cm);
  const max = parse(form.sensor_max_cm);

  if (latitude === null || latitude < -90 || latitude > 90) {
    errors.push('Latitude must be a number between -90 and 90.');
  }
  if (longitude === null || longitude < -180 || longitude > 180) {
    errors.push('Longitude must be a number between -180 and 180.');
  }
  if (depth === null || depth <= 0 || depth > 400) {
    errors.push('Bin depth must be greater than 0 and at most 400 cm.');
  }
  if (min === null || min < 0 || min > 400) {
    errors.push('Sensor minimum must be between 0 and 400 cm.');
  }
  if (max === null || max <= 0 || max > 400) {
    errors.push('Sensor maximum must be greater than 0 and at most 400 cm.');
  }
  if (depth !== null && min !== null && min >= depth) {
    errors.push('Sensor minimum must be less than the bin depth.');
  }
  if (min !== null && max !== null && max <= min) {
    errors.push('Sensor maximum must be greater than the sensor minimum.');
  }
  if (errors.length > 0) return { errors };

  return {
    errors,
    payload: {
      location,
      latitude: latitude as number,
      longitude: longitude as number,
      bin_depth_cm: depth as number,
      sensor_min_cm: min as number,
      sensor_max_cm: max as number,
      installation_date: form.installation_date || undefined,
    },
  };
}

interface EditBinModalProps {
  open: boolean;
  bin: Bin;
  onClose: () => void;
  onSaved: (bin: Bin) => void;
}

function EditBinModal({ open, bin, onClose, onSaved }: EditBinModalProps) {
  const [form, setForm] = useState<EditFormState>(() => editFormFromBin(bin));
  const [errors, setErrors] = useState<string[]>([]);
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Reset only when the dialog opens: background polling must not wipe edits.
  useEffect(() => {
    if (!open) return;
    setForm(editFormFromBin(bin));
    setErrors([]);
    setServerError(null);
    setSubmitting(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const update = <K extends keyof EditFormState>(key: K, value: EditFormState[K]) =>
    setForm((previous) => ({ ...previous, [key]: value }));

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setServerError(null);
    const result = validateEditForm(form);
    setErrors(result.errors);
    if (!result.payload) return;
    setSubmitting(true);
    try {
      const updated = await updateBin(bin.bin_id, result.payload);
      onSaved(updated);
    } catch (error) {
      setServerError(getErrorMessage(error));
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`Edit ${bin.bin_id}`}
      description="Updates registry metadata. The bin ID is immutable; historical readings, alerts, collections and route stops are not modified."
      onClose={() => {
        if (!submitting) onClose();
      }}
      size="lg"
      footer={
        <>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onClose}
            disabled={submitting}
          >
            Cancel
          </button>
          <button
            type="submit"
            form="edit-bin-form"
            className="btn btn-primary"
            disabled={submitting}
          >
            {submitting ? 'Saving…' : 'Save changes'}
          </button>
        </>
      }
    >
      <form id="edit-bin-form" className="form-grid" onSubmit={handleSubmit} noValidate>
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
            <Notice tone="danger">Update failed: {serverError}</Notice>
          </div>
        )}
        <label className="field form-span-2">
          <span className="field-label">Location / name</span>
          <input
            className="input"
            value={form.location}
            onChange={(event) => update('location', event.target.value)}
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
        </label>
        <label className="field">
          <span className="field-label">Installation date</span>
          <input
            className="input"
            type="date"
            value={form.installation_date}
            onChange={(event) => update('installation_date', event.target.value)}
          />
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
            required
          />
        </label>
        <label className="field">
          <span className="field-label">Sensor maximum (cm)</span>
          <input
            className="input"
            type="number"
            step="any"
            min="0"
            value={form.sensor_max_cm}
            onChange={(event) => update('sensor_max_cm', event.target.value)}
            required
          />
        </label>
      </form>
    </Modal>
  );
}

type LifecycleAction = 'deactivate' | 'activate' | 'delete';

const LIFECYCLE_META: Record<
  LifecycleAction,
  { title: (binId: string) => string; description: string; confirm: string; tone: string }
> = {
  deactivate: {
    title: (binId) => `Deactivate ${binId}?`,
    description:
      'The bin is hidden from the default registry and excluded from new collection routes. Readings, alerts, collections and route history are preserved and it can be reactivated later.',
    confirm: 'Deactivate bin',
    tone: 'btn-secondary',
  },
  activate: {
    title: (binId) => `Activate ${binId}?`,
    description:
      'The bin becomes visible in the default registry again and can be included in new collection routes.',
    confirm: 'Activate bin',
    tone: 'btn-primary',
  },
  delete: {
    title: (binId) => `Permanently delete ${binId}?`,
    description:
      'Deletion is only allowed when the bin has no readings, alerts, collection records or route stops. Otherwise the API refuses it and you should deactivate the bin instead.',
    confirm: 'Delete bin permanently',
    tone: 'btn-danger',
  },
};

interface LifecycleModalProps {
  action: LifecycleAction | null;
  binId: string;
  onClose: () => void;
  onConfirm: () => Promise<void>;
}

function LifecycleModal({ action, binId, onClose, onConfirm }: LifecycleModalProps) {
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setError(null);
    setSubmitting(false);
  }, [action]);

  if (!action) return null;
  const meta = LIFECYCLE_META[action];

  const handleConfirm = async () => {
    setSubmitting(true);
    setError(null);
    try {
      await onConfirm();
      onClose();
    } catch (err) {
      setError(getErrorMessage(err));
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open
      title={meta.title(binId)}
      description={meta.description}
      onClose={() => {
        if (!submitting) onClose();
      }}
      footer={
        <>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onClose}
            disabled={submitting}
          >
            Cancel
          </button>
          <button
            type="button"
            className={`btn ${meta.tone}`}
            onClick={() => void handleConfirm()}
            disabled={submitting}
          >
            {submitting ? 'Applying…' : meta.confirm}
          </button>
        </>
      }
    >
      {error && <Notice tone="danger">{error}</Notice>}
      {!error && (
        <p className="footnote">
          Bin history is never removed by deactivation. Only a bin with no dependent records can
          be deleted.
        </p>
      )}
    </Modal>
  );
}

export function BinDetailPage() {
  const { binId = '' } = useParams<{ binId: string }>();
  const navigate = useNavigate();
  const { refreshMs } = useSettings();
  const { hasRole } = useAuth();
  const canOperate = hasRole('ADMIN', 'OPERATOR');
  const canAdmin = hasRole('ADMIN');
  const [collectionModalOpen, setCollectionModalOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [lifecycleAction, setLifecycleAction] = useState<LifecycleAction | null>(null);
  const [successNotice, setSuccessNotice] = useState<string | null>(null);
  const [ackPending, setAckPending] = useState<Set<number>>(new Set());
  const [ackError, setAckError] = useState<string | null>(null);

  const bin = useResource((signal) => getBin(binId, signal), refreshMs, [binId]);
  const readings = useResource(
    (signal) => listReadings({ bin_id: binId, page_size: 60 }, signal),
    refreshMs,
    [binId],
  );
  const collections = useResource(
    (signal) => listCollections(binId, 20, signal),
    refreshMs,
    [binId],
  );
  const predictions = useResource(
    (signal) => getPredictions({ bin_id: binId, window_hours: 24 }, signal),
    refreshMs,
    [binId],
  );

  const refreshAll = () => {
    bin.refresh();
    readings.refresh();
    collections.refresh();
    predictions.refresh();
  };

  const handleAcknowledge = async (alertId: number) => {    setAckError(null);
    setAckPending((previous) => new Set(previous).add(alertId));
    try {
      await acknowledgeAlert(alertId);
      bin.refresh();
    } catch (error) {
      setAckError(getErrorMessage(error));
    } finally {
      setAckPending((previous) => {
        const next = new Set(previous);
        next.delete(alertId);
        return next;
      });
    }
  };

  const handleLifecycleConfirm = async () => {
    const current = bin.data;
    if (!current) return;
    if (lifecycleAction === 'delete') {
      await deleteBin(current.bin_id);
      navigate('/bins');
      return;
    }
    const updated = await updateBin(current.bin_id, {
      active_status: lifecycleAction === 'activate',
    });
    setSuccessNotice(
      updated.active_status
        ? `Bin ${updated.bin_id} activated. It can be included in new collection routes again.`
        : `Bin ${updated.bin_id} deactivated. It is excluded from new routes; its readings, alerts, collections and route history are preserved.`,
    );
    refreshAll();
  };

  const backLink = (
    <Link to="/bins" className="back-link">
      <ArrowLeft size={15} aria-hidden="true" />
      Back to all bins
    </Link>
  );

  if (bin.loading && !bin.data) {
    return (
      <>
        {backLink}
        <PageHeader eyebrow="Bin details" title={binId || 'Bin'} subtitle="Loading bin details…" />
        <LoadingState label="Loading bin details…" />
      </>
    );
  }

  if (bin.error && !bin.data) {
    return (
      <>
        {backLink}
        <PageHeader eyebrow="Bin details" title={binId || 'Bin'} />
        {bin.errorStatus === 404 ? (
          <div className="card">
            <div className="card-body">
              <EmptyState
                icon={MapPin}
                title={`Bin ${binId} was not found`}
                message="Check the bin ID or return to the registry to see all registered bins."
                action={
                  <Link to="/bins" className="btn btn-primary btn-sm">
                    View all bins
                  </Link>
                }
              />
            </div>
          </div>
        ) : (
          <ErrorState message={bin.error} onRetry={refreshAll} />
        )}
      </>
    );
  }

  const data = bin.data;
  if (!data) return null;

  const series = readings.data ? buildFillSeries(readings.data.items) : [];
  const recentReadings = readings.data?.items.slice(0, 15) ?? [];
  const prediction = predictions.data?.predictions[0] ?? null;
  const collectionItems = collections.data ?? [];
  const latest = data.latest_reading;

  return (
    <>
      {backLink}
      <PageHeader
        eyebrow="Bin details"
        title={data.bin_id}
        subtitle={
          <span className="detail-subtitle">
            <span className="detail-location">
              <MapPin size={15} aria-hidden="true" /> {data.location}
            </span>
            <StatusBadge status={data.current_status} />
            <span className={`source-chip source-${data.is_simulated ? 'simulated' : 'hardware'}`}>
              {data.is_simulated ? (
                <FlaskConical size={13} aria-hidden="true" />
              ) : (
                <CircuitBoard size={13} aria-hidden="true" />
              )}
              {sourceLabel(data.is_simulated)} bin
            </span>
            {!data.active_status && <span className="muted-chip">Inactive</span>}
          </span>
        }
        actions={
          <>
            <button className="btn btn-secondary" type="button" onClick={refreshAll}>
              <RefreshIcon spinning={bin.refreshing || readings.refreshing} />
              Refresh
            </button>
            {canOperate && (
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => {
                  setSuccessNotice(null);
                  setCollectionModalOpen(true);
                }}
              >
                <Truck size={16} aria-hidden="true" />
                Record collection
              </button>
            )}
          </>
        }
      />

      <div className="page-stack">
        {successNotice && (
          <Notice tone="success">
            {successNotice}{' '}
            <button type="button" className="link-btn" onClick={() => setSuccessNotice(null)}>
              Dismiss
            </button>
          </Notice>
        )}
        {bin.error && (
          <Notice tone="warning">
            Refresh failed: {bin.error} Showing the last successfully loaded data.
          </Notice>
        )}
        {!data.active_status && (
          <Notice tone="warning">
            <strong>This bin is inactive.</strong> It is hidden from the default registry and
            excluded from new collection routes. Readings, alerts, collections and route history
            are preserved.
          </Notice>
        )}
        {data.is_simulated && (
          <div className="data-mode-banner banner-simulation" role="note">
            <FlaskConical size={18} aria-hidden="true" />
            <div>
              <strong>Simulated bin.</strong> Readings for this bin are generated by the simulator, not measured
              by a physical sensor.
            </div>
          </div>
        )}

        <div className="detail-top-grid">
          <section className="card fill-hero-card" aria-labelledby="fill-heading">
            <div className="card-head">
              <div>
                <h2 id="fill-heading">Current fill level</h2>
                <p className="card-subtitle">{STATUS_META[data.current_status].description}</p>
              </div>
              <Gauge size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              <div className="fill-hero-value">
                {data.current_fill_percentage !== null ? (
                  <>
                    {formatPercent(data.current_fill_percentage, 1)}
                    <small>full</small>
                  </>
                ) : (
                  <span className="fill-hero-empty">No valid fill reading</span>
                )}
              </div>
              <FillBar
                value={data.current_fill_percentage}
                status={data.current_status}
                size="lg"
                showValue={false}
                label={`${data.bin_id} current fill level`}
              />
              <dl className="mini-facts">
                <div>
                  <dt>Status</dt>
                  <dd>
                    <StatusBadge status={data.current_status} />
                  </dd>
                </div>
                <div>
                  <dt>Sensor</dt>
                  <dd>
                    <SensorBadge status={data.current_sensor_status} />
                  </dd>
                </div>
                <div>
                  <dt>Filtered distance</dt>
                  <dd>
                    {latest?.distance_cm !== null && latest?.distance_cm !== undefined
                      ? `${latest.distance_cm.toFixed(1)} cm`
                      : data.last_distance_cm !== null
                        ? `${data.last_distance_cm.toFixed(1)} cm`
                        : '—'}
                  </dd>
                </div>
                <div>
                  <dt>Raw distance</dt>
                  <dd>
                    {latest?.raw_distance_cm !== null && latest?.raw_distance_cm !== undefined
                      ? `${latest.raw_distance_cm.toFixed(1)} cm`
                      : '—'}
                  </dd>
                </div>
                <div>
                  <dt>Last reading (device time)</dt>
                  <dd title={data.last_reading_at ? formatDateTime(data.last_reading_at) : 'No reading received'}>
                    {data.last_reading_at ? formatRelativeTime(data.last_reading_at) : 'Never'}
                  </dd>
                </div>
                <div>
                  <dt>Last seen (server time)</dt>
                  <dd title={data.last_seen_at ? formatDateTime(data.last_seen_at) : 'No telemetry received'}>
                    {data.last_seen_at ? formatRelativeTime(data.last_seen_at) : 'Never'}
                  </dd>
                </div>
              </dl>
            </div>
          </section>

          <section className="card" aria-labelledby="prediction-detail-heading">
            <div className="card-head">
              <div>
                <h2 id="prediction-detail-heading">Time-to-full prediction</h2>
                <p className="card-subtitle">24-hour lookback · statistical estimate, not machine learning.</p>
              </div>
              <Clock size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              {predictions.loading && !predictions.data ? (
                <LoadingState compact label="Calculating prediction…" />
              ) : predictions.error && !predictions.data ? (
                <ErrorState compact message={predictions.error} onRetry={predictions.refresh} />
              ) : !prediction ? (
                <EmptyState compact icon={Clock} title="No prediction available" />
              ) : (
                <>
                  <div className="prediction-hero">
                    <PredictionStateBadge state={prediction.state} reason={prediction.reason} />
                    {prediction.is_prediction ? (
                      <>
                        <div className="prediction-hero-value">
                          {formatDuration(prediction.estimated_hours_to_full)}
                        </div>
                        <p className="prediction-hero-sub">
                          Estimated time to full
                          {prediction.estimated_full_at
                            ? ` · around ${formatDateTime(prediction.estimated_full_at)}`
                            : ''}
                        </p>
                      </>
                    ) : (
                      <p className="prediction-hero-sub">
                        {prediction.state === 'ALREADY_FULL'
                          ? 'The bin is at capacity; schedule a collection.'
                          : humanizeReason(prediction.reason)}
                      </p>
                    )}
                  </div>
                  <dl className="mini-facts mini-facts-single">
                    <div>
                      <dt>Fill rate</dt>
                      <dd>{formatRate(prediction.fill_rate_pp_per_hour)}</dd>
                    </div>
                    <div>
                      <dt>Remaining capacity</dt>
                      <dd>{formatPercent(prediction.remaining_capacity_percentage, 1)}</dd>
                    </div>
                    <div>
                      <dt>Readings used</dt>
                      <dd>
                        {formatNumber(prediction.readings_used)}
                        {prediction.confidence !== 'none' && (
                          <span className="muted"> · {CONFIDENCE_LABELS[prediction.confidence] ?? prediction.confidence} confidence</span>
                        )}
                      </dd>
                    </div>
                  </dl>
                  <p className="footnote">
                    Estimates use the robust linear-regression slope of valid fill readings after the latest
                    collection-style drop. A prediction is omitted when data is insufficient or the trend is
                    flat or falling.
                  </p>
                </>
              )}
            </div>
          </section>

          <section className="card" aria-labelledby="profile-heading">
            <div className="card-head">
              <div>
                <h2 id="profile-heading">Bin profile</h2>
                <p className="card-subtitle">Registered geometry and placement.</p>
              </div>
              <Ruler size={20} className="card-head-icon" aria-hidden="true" />
            </div>
            <div className="card-body">
              <dl className="profile-list">
                <div>
                  <dt>Location</dt>
                  <dd>{data.location}</dd>
                </div>
                <div>
                  <dt>Coordinates</dt>
                  <dd>
                    {data.latitude.toFixed(5)}, {data.longitude.toFixed(5)}{' '}
                    <Link to={`/map?bin=${encodeURIComponent(data.bin_id)}`} className="link-inline">
                      <MapIcon size={13} aria-hidden="true" /> View on map
                    </Link>
                  </dd>
                </div>
                <div>
                  <dt>Bin depth</dt>
                  <dd>{data.bin_depth_cm.toFixed(1)} cm</dd>
                </div>
                <div>
                  <dt>Valid sensor range</dt>
                  <dd>
                    {data.sensor_min_cm.toFixed(1)}–{data.sensor_max_cm.toFixed(1)} cm
                  </dd>
                </div>
                <div>
                  <dt>Installed</dt>
                  <dd>{data.installation_date}</dd>
                </div>
                <div>
                  <dt>Data source</dt>
                  <dd>{sourceLabel(data.is_simulated)}</dd>
                </div>
                <div>
                  <dt>Lifecycle</dt>
                  <dd>{data.active_status ? 'Active' : 'Inactive (deactivated)'}</dd>
                </div>
              </dl>
              <div className="planning-actions">
                {canOperate && (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setEditOpen(true)}
                  >
                    <Pencil size={14} aria-hidden="true" /> Edit bin
                  </button>
                )}
                {canAdmin && (
                  <>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() =>
                        setLifecycleAction(data.active_status ? 'deactivate' : 'activate')
                      }
                    >
                      {data.active_status ? (
                        <PowerOff size={14} aria-hidden="true" />
                      ) : (
                        <Power size={14} aria-hidden="true" />
                      )}
                      {data.active_status ? 'Deactivate' : 'Activate'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => setLifecycleAction('delete')}
                    >
                      <Trash2 size={14} aria-hidden="true" /> Delete
                    </button>
                  </>
                )}
              </div>
            </div>
          </section>
        </div>

        <section className="card" aria-labelledby="bin-alerts-heading">
          <div className="card-head">
            <div>
              <h2 id="bin-alerts-heading">
                Active alerts <span className="count-badge">{data.active_alerts.length}</span>
              </h2>
              <p className="card-subtitle">Unresolved alerts raised for this bin.</p>
            </div>
            <Link to={`/alerts?bin_id=${encodeURIComponent(data.bin_id)}`} className="link-inline">
              <Bell size={14} aria-hidden="true" /> Full alert history
            </Link>
          </div>
          <div className="card-body">
            {ackError && <Notice tone="danger">Could not acknowledge alert: {ackError}</Notice>}
            {data.active_alerts.length === 0 ? (
              <EmptyState
                compact
                icon={CheckCheck}
                title="No active alerts for this bin"
                message="Threshold alerts resolve automatically when readings return to a lower band; collections also resolve them."
              />
            ) : (
              <ul className="bin-alert-list">
                {data.active_alerts.map((alert) => {
                  const pending = ackPending.has(alert.id);
                  return (
                    <li key={alert.id} className="bin-alert-row">
                      <div className="bin-alert-main">
                        <AlertTypeBadge type={alert.alert_type} />
                        <p className="bin-alert-message">{alert.message}</p>
                        <span className="muted-time">
                          Raised {formatDateTime(alert.created_at)} ({formatRelativeTime(alert.created_at)})
                          {alert.fill_percentage !== null
                            ? ` · fill ${formatPercent(alert.fill_percentage, 1)}`
                            : ''}
                        </span>
                      </div>
                      {alert.acknowledged ? (
                        <span className="ack-done">
                          <CheckCheck size={14} aria-hidden="true" /> Acknowledged
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => void handleAcknowledge(alert.id)}
                          disabled={pending}
                        >
                          {pending ? 'Acknowledging…' : 'Acknowledge'}
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>

        <section className="card" aria-labelledby="history-heading">
          <div className="card-head">
            <div>
              <h2 id="history-heading">Fill history</h2>
              <p className="card-subtitle">
                Valid readings from the most recent {pluralize(series.length, 'reading')} returned (up to 60).
              </p>
            </div>
            <Activity size={20} className="card-head-icon" aria-hidden="true" />
          </div>
          <div className="card-body">
            {readings.loading && !readings.data ? (
              <LoadingState compact label="Loading readings…" />
            ) : readings.error && !readings.data ? (
              <ErrorState compact message={readings.error} onRetry={readings.refresh} />
            ) : series.length < 2 ? (
              <EmptyState
                compact
                icon={Activity}
                title="Not enough valid readings to plot a trend"
                message={
                  readings.data && readings.data.total > 0
                    ? 'At least two valid sensor readings are required. Sensor-error events are excluded from the chart.'
                    : 'Readings will appear here once the simulator or a physical bin publishes telemetry.'
                }
              />
            ) : (
              <div className="chart-box chart-box-md">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={series} margin={{ top: 10, right: 16, bottom: 4, left: -8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 11, fill: '#64748b' }}
                      interval="preserveStartEnd"
                      minTickGap={28}
                      tickLine={false}
                    />
                    <YAxis
                      domain={[0, 100]}
                      ticks={[0, 25, 50, 75, 100]}
                      tick={{ fontSize: 11, fill: '#64748b' }}
                      tickFormatter={(value: number) => `${value}%`}
                      tickLine={false}
                      axisLine={false}
                      width={46}
                    />
                    <Tooltip
                      formatter={(value) => [`${Number(value).toFixed(1)}%`, 'Fill level']}
                      labelFormatter={(label) => `Reading time ${String(label)}`}
                      contentStyle={{
                        borderRadius: 10,
                        border: '1px solid #e2e8f0',
                        fontSize: 12,
                        boxShadow: '0 8px 24px rgba(15, 23, 42, 0.12)',
                      }}
                    />
                    <ReferenceLine y={50} stroke="#ca8a04" strokeDasharray="4 4" />
                    <ReferenceLine y={80} stroke="#ea580c" strokeDasharray="4 4" />
                    <ReferenceLine y={90} stroke="#dc2626" strokeDasharray="4 4" />
                    <Line
                      type="monotone"
                      dataKey="fill"
                      name="Fill level"
                      stroke="#0f766e"
                      strokeWidth={2.5}
                      dot={{ r: 2.5, fill: '#0f766e', strokeWidth: 0 }}
                      activeDot={{ r: 5 }}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}

            {recentReadings.length > 0 && (
              <div className="table-wrap table-wrap-inner">
                <table className="data-table compact-table">
                  <caption className="sr-only">Most recent readings for {data.bin_id}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Recorded (device time)</th>
                      <th scope="col">Fill</th>
                      <th scope="col">Filtered dist.</th>
                      <th scope="col">Raw dist.</th>
                      <th scope="col">Sensor</th>
                      <th scope="col">Status</th>
                      <th scope="col">Temp / humidity</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recentReadings.map((reading) => (
                      <tr key={reading.id} className={reading.sensor_status !== 'OK' ? 'row-error' : undefined}>
                        <td title={formatDateTime(reading.recorded_at)}>
                          {formatDateTime(reading.recorded_at)}
                        </td>
                        <td>{readingFill(reading)}</td>
                        <td>{readingDistance(reading, 'distance_cm')}</td>
                        <td>{readingDistance(reading, 'raw_distance_cm')}</td>
                        <td>
                          <SensorBadge status={reading.sensor_status} />
                        </td>
                        <td>
                          <StatusBadge status={reading.status} />
                        </td>
                        <td>
                          {reading.temperature !== null || reading.humidity !== null ? (
                            <span className="inline-env">
                              <Thermometer size={13} aria-hidden="true" />
                              {reading.temperature !== null ? `${reading.temperature.toFixed(1)} °C` : '—'}
                              <span className="muted"> / </span>
                              {reading.humidity !== null ? `${reading.humidity.toFixed(0)} %` : '—'}
                            </span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {readings.data && readings.data.total > recentReadings.length && (
              <p className="footnote">
                Showing the {recentReadings.length} most recent of {formatNumber(readings.data.total)} stored
                readings for this bin.
              </p>
            )}
          </div>
        </section>

        <section className="card" aria-labelledby="collections-heading">
          <div className="card-head">
            <div>
              <h2 id="collections-heading">
                Collection history <span className="count-badge">{collectionItems.length}</span>
              </h2>
              <p className="card-subtitle">
                Manual collections and drops detected automatically from telemetry.
              </p>
            </div>
            <History size={20} className="card-head-icon" aria-hidden="true" />
          </div>
          <div className="card-body">
            {collections.loading && !collections.data ? (
              <LoadingState compact label="Loading collections…" />
            ) : collections.error && !collections.data ? (
              <ErrorState compact message={collections.error} onRetry={collections.refresh} />
            ) : collectionItems.length === 0 ? (
              <EmptyState
                compact
                icon={Truck}
                title="No collections recorded yet"
                message="Use “Record collection” after emptying the bin, or wait for the backend to detect a sharp fill drop in telemetry."
              />
            ) : (
              <div className="table-wrap table-wrap-inner">
                <table className="data-table compact-table">
                  <caption className="sr-only">Collection history for {data.bin_id}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Collected at</th>
                      <th scope="col">Source</th>
                      <th scope="col">Fill before</th>
                      <th scope="col">Fill after</th>
                      <th scope="col">Collected by</th>
                      <th scope="col">Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {collectionItems.map((record) => (
                      <tr key={record.id}>
                        <td title={formatDateTime(record.collected_at)}>
                          {formatDateTime(record.collected_at)}
                        </td>
                        <td>
                          <span
                            className={`source-chip source-${
                              record.source === 'telemetry_detected' ? 'auto' : 'hardware'
                            }`}
                          >
                            {record.source === 'telemetry_detected'
                              ? 'Telemetry detected'
                              : record.source === 'manual'
                                ? 'Manual'
                                : record.source}
                          </span>
                        </td>
                        <td>{formatPercent(record.fill_before_percentage, 1)}</td>
                        <td>{formatPercent(record.fill_after_percentage, 1)}</td>
                        <td>{record.collected_by || <span className="muted">—</span>}</td>
                        <td>{record.notes || <span className="muted">—</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      </div>

      <CollectionModal
        open={collectionModalOpen}
        binId={data.bin_id}
        onClose={() => setCollectionModalOpen(false)}
        onCreated={() => {
          setCollectionModalOpen(false);
          setSuccessNotice(
            `Collection recorded for ${data.bin_id}. Active alerts were resolved and the threshold state was reset; measured fill will update on the next sensor reading.`,
          );
          refreshAll();
        }}
      />
      <EditBinModal
        open={editOpen}
        bin={data}
        onClose={() => setEditOpen(false)}
        onSaved={(updated) => {
          setEditOpen(false);
          setSuccessNotice(`Bin ${updated.bin_id} updated.`);
          refreshAll();
        }}
      />
      <LifecycleModal
        action={lifecycleAction}
        binId={data.bin_id}
        onClose={() => setLifecycleAction(null)}
        onConfirm={handleLifecycleConfirm}
      />
    </>
  );
}
