import {
  CalendarClock,
  CheckCircle2,
  MapPin,
  Play,
  Plus,
  Route as RouteIcon,
  SkipForward,
  Truck,
  Users,
  XCircle,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { getErrorMessage } from '../api/client';
import {
  collectStop,
  createCrew,
  createRoute,
  createRouteFromSchedule,
  createSchedule,
  createVehicle,
  getRoute,
  listBins,
  listCrews,
  listRoutes,
  listSchedules,
  listVehicles,
  skipStop,
  updateCrew,
  updateRoute,
  updateSchedule,
  updateVehicle,
} from '../api/endpoints';
import type {
  Bin,
  Crew,
  CrewCreatePayload,
  PriorityBand,
  RouteCreatePayload,
  RouteStatus,
  RouteStop,
  ScheduleCreatePayload,
  StopStatus,
  Vehicle,
  VehicleCreatePayload,
  VehicleStatus,
} from '../api/types';
import { Modal } from '../components/Modal';
import { PageHeader } from '../components/PageHeader';
import { EmptyState, ErrorState, LoadingState, Notice, RefreshIcon } from '../components/StateViews';
import { useAuth } from '../auth/AuthContext';
import { secondaryPollMs, useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import { formatDateTime, formatPercent } from '../utils/format';

type Tab = 'routes' | 'schedules' | 'fleet';

const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

const ROUTE_STATUS_META: Record<RouteStatus, { label: string; tone: string }> = {
  PLANNED: { label: 'Planned', tone: 'planned' },
  IN_PROGRESS: { label: 'In progress', tone: 'progress' },
  COMPLETED: { label: 'Completed', tone: 'done' },
  CANCELLED: { label: 'Cancelled', tone: 'cancelled' },
};

const STOP_STATUS_META: Record<StopStatus, { label: string; tone: string }> = {
  PENDING: { label: 'Pending', tone: 'planned' },
  COLLECTED: { label: 'Collected', tone: 'done' },
  SKIPPED: { label: 'Skipped', tone: 'cancelled' },
};

const PRIORITY_META: Record<PriorityBand, { label: string; tone: string }> = {
  URGENT: { label: 'Urgent', tone: 'urgent' },
  HIGH: { label: 'High', tone: 'high' },
  MEDIUM: { label: 'Medium', tone: 'medium' },
  LOW: { label: 'Low', tone: 'low' },
};

function dayName(index: number): string {
  return DAY_NAMES[index] ?? `Day ${index}`;
}

function km(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : `${value.toFixed(2)} km`;
}

function distanceMethodLabel(method: string): string {
  return method === 'osrm' ? 'OSRM road distances' : 'Straight-line (Haversine) estimate';
}

function Pill({ tone, children }: { tone: string; children: ReactNode }) {
  return <span className={`planning-pill planning-pill-${tone}`}>{children}</span>;
}

interface RouteFormProps {
  bins: Bin[];
  vehicles: Vehicle[];
  crews: Crew[];
  submitting: boolean;
  onSubmit: (payload: RouteCreatePayload) => void;
  onCancel: () => void;
}

function RouteForm({ bins, vehicles, crews, submitting, onSubmit, onCancel }: RouteFormProps) {
  const [name, setName] = useState('Morning collection route');
  const [vehicleId, setVehicleId] = useState('');
  const [crewId, setCrewId] = useState('');
  const [scheduledFor, setScheduledFor] = useState('');
  const [optimize, setOptimize] = useState(true);
  const [selected, setSelected] = useState<string[]>(() => bins.map((bin) => bin.bin_id));
  const [localError, setLocalError] = useState<string | null>(null);

  const toggleBin = (binId: string) => {
    setSelected((current) =>
      current.includes(binId) ? current.filter((item) => item !== binId) : [...current, binId],
    );
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (selected.length === 0) {
      setLocalError('Select at least one bin for the route.');
      return;
    }
    setLocalError(null);
    onSubmit({
      name,
      vehicle_id: vehicleId ? Number(vehicleId) : null,
      crew_id: crewId ? Number(crewId) : null,
      scheduled_for: scheduledFor ? new Date(scheduledFor).toISOString() : undefined,
      bin_ids: selected,
      optimize,
    });
  };

  return (
    <form onSubmit={submit} className="planning-stack">
      <div className="form-grid">
        <label className="field form-span-2">
          <span className="field-label">Route name</span>
          <input
            className="input"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            minLength={2}
            maxLength={100}
          />
        </label>
        <label className="field">
          <span className="field-label">Vehicle (optional)</span>
          <select className="input" value={vehicleId} onChange={(event) => setVehicleId(event.target.value)}>
            <option value="">No vehicle</option>
            {vehicles.map((vehicle) => (
              <option key={vehicle.id} value={vehicle.id}>
                {vehicle.vehicle_code} · {vehicle.name}
                {vehicle.depot_latitude !== null ? ' (depot start)' : ''}
              </option>
            ))}
          </select>
          <span className="field-hint">A vehicle depot becomes the route start point when set.</span>
        </label>
        <label className="field">
          <span className="field-label">Crew (optional)</span>
          <select className="input" value={crewId} onChange={(event) => setCrewId(event.target.value)}>
            <option value="">No crew</option>
            {crews
              .filter((crew) => crew.active)
              .map((crew) => (
                <option key={crew.id} value={crew.id}>
                  {crew.crew_code} · {crew.name}
                </option>
              ))}
          </select>
        </label>
        <label className="field">
          <span className="field-label">Scheduled for (optional)</span>
          <input
            className="input"
            type="datetime-local"
            value={scheduledFor}
            onChange={(event) => setScheduledFor(event.target.value)}
          />
        </label>
        <label className="field field-inline">
          <input
            type="checkbox"
            checked={optimize}
            onChange={(event) => setOptimize(event.target.checked)}
          />
          <span>Optimise stop order</span>
        </label>
      </div>

      <div>
        <div className="planning-checkbox-head">
          <span className="field-label">Bins to include ({selected.length} selected)</span>
          <div className="planning-inline-actions">
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setSelected(bins.map((bin) => bin.bin_id))}
            >
              Select all
            </button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelected([])}>
              Clear
            </button>
          </div>
        </div>
        <div className="planning-checkbox-list">
          {bins.map((bin) => (
            <label key={bin.bin_id} className="planning-checkbox">
              <input
                type="checkbox"
                checked={selected.includes(bin.bin_id)}
                onChange={() => toggleBin(bin.bin_id)}
              />
              <span>
                <strong>{bin.bin_id}</strong> · {bin.location}
                {bin.current_fill_percentage !== null
                  ? ` · ${formatPercent(bin.current_fill_percentage, 0)}`
                  : ''}
              </span>
            </label>
          ))}
        </div>
      </div>

      {localError && <Notice tone="warning">{localError}</Notice>}

      <div className="planning-form-actions">
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={submitting}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" disabled={submitting}>
          <RouteIcon size={15} aria-hidden="true" />
          {submitting ? 'Planning…' : 'Plan route'}
        </button>
      </div>
    </form>
  );
}

interface ScheduleFormProps {
  vehicles: Vehicle[];
  crews: Crew[];
  submitting: boolean;
  onSubmit: (payload: ScheduleCreatePayload) => void;
}

function ScheduleForm({ vehicles, crews, submitting, onSubmit }: ScheduleFormProps) {
  const [name, setName] = useState('Weekly city centre run');
  const [day, setDay] = useState('0');
  const [time, setTime] = useState('07:00');
  const [vehicleId, setVehicleId] = useState('');
  const [crewId, setCrewId] = useState('');

  return (
    <form
      className="planning-inline-form"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit({
          name,
          day_of_week: Number(day),
          departure_time: time.length === 5 ? `${time}:00` : time,
          vehicle_id: vehicleId ? Number(vehicleId) : null,
          crew_id: crewId ? Number(crewId) : null,
        });
      }}
    >
      <label className="field">
        <span className="field-label">Schedule name</span>
        <input
          className="input"
          value={name}
          onChange={(event) => setName(event.target.value)}
          required
          minLength={2}
        />
      </label>
      <label className="field">
        <span className="field-label">Day</span>
        <select className="input" value={day} onChange={(event) => setDay(event.target.value)}>
          {DAY_NAMES.map((label, index) => (
            <option key={label} value={index}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span className="field-label">Departure</span>
        <input
          className="input"
          type="time"
          value={time}
          onChange={(event) => setTime(event.target.value)}
          required
        />
      </label>
      <label className="field">
        <span className="field-label">Vehicle</span>
        <select className="input" value={vehicleId} onChange={(event) => setVehicleId(event.target.value)}>
          <option value="">None</option>
          {vehicles.map((vehicle) => (
            <option key={vehicle.id} value={vehicle.id}>
              {vehicle.vehicle_code}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span className="field-label">Crew</span>
        <select className="input" value={crewId} onChange={(event) => setCrewId(event.target.value)}>
          <option value="">None</option>
          {crews.map((crew) => (
            <option key={crew.id} value={crew.id}>
              {crew.crew_code}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" className="btn btn-primary" disabled={submitting}>
        <Plus size={15} aria-hidden="true" />
        Add schedule
      </button>
    </form>
  );
}

interface VehicleFormProps {
  submitting: boolean;
  onSubmit: (payload: VehicleCreatePayload) => void;
}

function VehicleForm({ submitting, onSubmit }: VehicleFormProps) {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [capacity, setCapacity] = useState('');
  const [latitude, setLatitude] = useState('');
  const [longitude, setLongitude] = useState('');

  return (
    <form
      className="planning-inline-form"
      onSubmit={(event) => {
        event.preventDefault();
        const payload: VehicleCreatePayload = { vehicle_code: code, name };
        if (capacity) payload.capacity_kg = Number(capacity);
        if (latitude && longitude) {
          payload.depot_latitude = Number(latitude);
          payload.depot_longitude = Number(longitude);
        }
        onSubmit(payload);
      }}
    >
      <label className="field">
        <span className="field-label">Vehicle code</span>
        <input
          className="input"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          placeholder="TRUCK-1"
          required
          pattern="[A-Za-z0-9][A-Za-z0-9_-]*"
        />
      </label>
      <label className="field">
        <span className="field-label">Name</span>
        <input
          className="input"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="Compactor 12"
          required
          minLength={2}
        />
      </label>
      <label className="field">
        <span className="field-label">Capacity (kg, optional)</span>
        <input
          className="input"
          type="number"
          min={1}
          value={capacity}
          onChange={(event) => setCapacity(event.target.value)}
        />
      </label>
      <label className="field">
        <span className="field-label">Depot latitude</span>
        <input
          className="input"
          type="number"
          step="any"
          min={-90}
          max={90}
          value={latitude}
          onChange={(event) => setLatitude(event.target.value)}
          placeholder="12.9716"
        />
      </label>
      <label className="field">
        <span className="field-label">Depot longitude</span>
        <input
          className="input"
          type="number"
          step="any"
          min={-180}
          max={180}
          value={longitude}
          onChange={(event) => setLongitude(event.target.value)}
          placeholder="77.5946"
        />
      </label>
      <button type="submit" className="btn btn-primary" disabled={submitting}>
        <Plus size={15} aria-hidden="true" />
        Add vehicle
      </button>
    </form>
  );
}

interface CrewFormProps {
  submitting: boolean;
  onSubmit: (payload: CrewCreatePayload) => void;
}

function CrewForm({ submitting, onSubmit }: CrewFormProps) {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [lead, setLead] = useState('');

  return (
    <form
      className="planning-inline-form"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit({ crew_code: code, name, lead_name: lead || undefined });
      }}
    >
      <label className="field">
        <span className="field-label">Crew code</span>
        <input
          className="input"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          placeholder="CREW-1"
          required
          pattern="[A-Za-z0-9][A-Za-z0-9_-]*"
        />
      </label>
      <label className="field">
        <span className="field-label">Crew name</span>
        <input
          className="input"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="North zone crew"
          required
          minLength={2}
        />
      </label>
      <label className="field">
        <span className="field-label">Lead (optional)</span>
        <input className="input" value={lead} onChange={(event) => setLead(event.target.value)} />
      </label>
      <button type="submit" className="btn btn-primary" disabled={submitting}>
        <Plus size={15} aria-hidden="true" />
        Add crew
      </button>
    </form>
  );
}

interface StopAction {
  type: 'collect' | 'skip';
  stop: RouteStop;
}

interface StopActionModalProps {
  action: StopAction | null;
  submitting: boolean;
  onClose: () => void;
  onSubmit: (payload: { collectedBy?: string; notes?: string; reason?: string }) => void;
}

function StopActionModal({ action, submitting, onClose, onSubmit }: StopActionModalProps) {
  const [collectedBy, setCollectedBy] = useState('');
  const [notes, setNotes] = useState('');
  const [reason, setReason] = useState('');

  if (!action) return null;
  const isCollect = action.type === 'collect';
  return (
    <Modal
      open
      title={isCollect ? `Collect ${action.stop.bin_id}` : `Skip ${action.stop.bin_id}`}
      description={
        isCollect
          ? 'Records a manual collection for this bin, resolves its active alerts and updates the stop.'
          : 'The stop is marked skipped with a reason and stays in the route history.'
      }
      onClose={onClose}
      footer={
        <div className="planning-form-actions">
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={submitting}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={submitting || (!isCollect && reason.trim().length === 0)}
            onClick={() =>
              onSubmit({
                collectedBy: collectedBy || undefined,
                notes: notes || undefined,
                reason: reason || undefined,
              })
            }
          >
            {submitting ? 'Saving…' : isCollect ? 'Confirm collection' : 'Confirm skip'}
          </button>
        </div>
      }
    >
      <div className="planning-stack">
        {isCollect ? (
          <>
            <label className="field">
              <span className="field-label">Collected by (optional)</span>
              <input
                className="input"
                value={collectedBy}
                onChange={(event) => setCollectedBy(event.target.value)}
                placeholder="Crew lead or operator"
              />
            </label>
            <label className="field">
              <span className="field-label">Notes (optional)</span>
              <textarea
                className="input"
                rows={2}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
              />
            </label>
          </>
        ) : (
          <label className="field">
            <span className="field-label">Reason</span>
            <input
              className="input"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Street access blocked"
              required
            />
          </label>
        )}
      </div>
    </Modal>
  );
}

export function CollectionPlanningPage() {
  const { refreshMs } = useSettings();
  const { hasRole } = useAuth();
  const canOperate = hasRole('ADMIN', 'OPERATOR');
  const canAdmin = hasRole('ADMIN');
  const [tab, setTab] = useState<Tab>('routes');
  const [selectedRouteId, setSelectedRouteId] = useState<number | null>(null);
  const [routeModalOpen, setRouteModalOpen] = useState(false);
  const [stopAction, setStopAction] = useState<StopAction | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'warning'; message: string } | null>(
    null,
  );

  const bins = useResource((signal) => listBins({}, signal), refreshMs);
  const vehicles = useResource((signal) => listVehicles(undefined, signal), refreshMs);
  const crews = useResource((signal) => listCrews(undefined, signal), refreshMs);
  const schedules = useResource(
    (signal) => listSchedules(undefined, signal),
    secondaryPollMs(refreshMs, 30000),
  );
  const routes = useResource((signal) => listRoutes(signal), refreshMs);
  const detail = useResource(
    (signal) =>
      selectedRouteId === null ? Promise.resolve(null) : getRoute(selectedRouteId, signal),
    refreshMs,
    [selectedRouteId],
  );

  const activeBins = useMemo(
    () => (bins.data?.items ?? []).filter((bin) => bin.active_status),
    [bins.data],
  );
  const vehicleRows = vehicles.data ?? [];
  const crewRows = crews.data ?? [];
  const routeRows = routes.data ?? [];
  const selectedRoute = detail.data;

  const run = async (action: () => Promise<unknown>, success: string) => {
    setBusy(true);
    setFeedback(null);
    try {
      await action();
      setFeedback({ tone: 'success', message: success });
      routes.refresh();
      detail.refresh();
      bins.refresh();
      vehicles.refresh();
      crews.refresh();
      schedules.refresh();
    } catch (error) {
      setFeedback({ tone: 'warning', message: getErrorMessage(error) });
    } finally {
      setBusy(false);
    }
  };

  const header = (
    <PageHeader
      eyebrow="Operations"
      title="Collection planning"
      subtitle="Plan optimised collection routes from live bin priority, assign vehicles and crews, track stop progress and review route history."
      actions={
        <>
          <button type="button" className="btn btn-secondary" onClick={() => routes.refresh()}>
            <RefreshIcon spinning={routes.refreshing} />
            Refresh
          </button>
          {canOperate && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setRouteModalOpen(true)}
              disabled={activeBins.length === 0}
            >
              <Plus size={15} aria-hidden="true" />
              Plan route
            </button>
          )}
        </>
      }
    />
  );

  if (routes.loading && !routes.data) {
    return (
      <>
        {header}
        <LoadingState label="Loading collection planning data…" />
      </>
    );
  }

  if (routes.error && !routes.data) {
    return (
      <>
        {header}
        <ErrorState message={routes.error} onRetry={routes.refresh} />
      </>
    );
  }

  return (
    <>
      {header}
      <div className="page-stack">
        {feedback && <Notice tone={feedback.tone}>{feedback.message}</Notice>}
        {!canOperate && (
          <Notice tone="info">
            Read-only view: your role can browse planning data but cannot change routes,
            vehicles, crews or schedules.
          </Notice>
        )}

        <div className="planning-tabs" role="tablist" aria-label="Collection planning sections">
          {(
            [
              ['routes', `Routes (${routeRows.length})`],
              ['schedules', `Schedules (${(schedules.data ?? []).length})`],
              ['fleet', `Fleet (${vehicleRows.length} vehicles · ${crewRows.length} crews)`],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={tab === value}
              className={`planning-tab${tab === value ? ' planning-tab-active' : ''}`}
              onClick={() => setTab(value)}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === 'routes' && (
          <div className="planning-grid">
            <section className="card" aria-label="Collection routes">
              <div className="card-head">
                <div>
                  <h2>Routes</h2>
                  <p className="card-subtitle">
                    Newest first. Select a route to manage stops and status.
                  </p>
                </div>
                <RouteIcon size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <div className="card-body">
                {routeRows.length === 0 ? (
                  <EmptyState
                    compact
                    icon={RouteIcon}
                    title="No collection routes yet"
                    message="Plan a route to assign bins, a vehicle and a crew."
                  />
                ) : (
                  <ul className="planning-list">
                    {routeRows.map((route) => (
                      <li key={route.id}>
                        <button
                          type="button"
                          className={`planning-row${selectedRouteId === route.id ? ' planning-row-active' : ''}`}
                          onClick={() => setSelectedRouteId(route.id)}
                        >
                          <span className="planning-row-top">
                            <strong>{route.route_code}</strong>
                            <Pill tone={ROUTE_STATUS_META[route.status].tone}>
                              {ROUTE_STATUS_META[route.status].label}
                            </Pill>
                          </span>
                          <span className="planning-row-name">{route.name}</span>
                          <span className="planning-row-meta">
                            {route.vehicle_code ?? 'No vehicle'} ·{' '}
                            {route.crew_name ?? 'No crew'} · {route.stop_count} stops ·{' '}
                            {km(route.total_distance_km)}
                          </span>
                          <span className="planning-row-meta">
                            {route.collected_stops}/{route.stop_count} collected ·{' '}
                            {route.pending_stops} pending
                            {route.scheduled_for ? ` · ${formatDateTime(route.scheduled_for)}` : ''}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>

            <section className="card" aria-label="Selected route detail">
              <div className="card-head">
                <div>
                  <h2>{selectedRoute ? `${selectedRoute.route_code} · ${selectedRoute.name}` : 'Route detail'}</h2>
                  <p className="card-subtitle">
                    {selectedRoute
                      ? distanceMethodLabel(selectedRoute.distance_method)
                      : 'Select a route from the list to see its stops.'}
                  </p>
                </div>
                <Truck size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <div className="card-body">
                {selectedRouteId === null ? (
                  <EmptyState
                    compact
                    icon={RouteIcon}
                    title="No route selected"
                    message="Pick a route on the left to inspect and manage it."
                  />
                ) : detail.loading && !selectedRoute ? (
                  <LoadingState compact label="Loading route…" />
                ) : detail.error && !selectedRoute ? (
                  <ErrorState message={detail.error} onRetry={detail.refresh} />
                ) : selectedRoute ? (
                  <>
                    <dl className="planning-summary">
                      <div>
                        <dt>Status</dt>
                        <dd>
                          <Pill tone={ROUTE_STATUS_META[selectedRoute.status].tone}>
                            {ROUTE_STATUS_META[selectedRoute.status].label}
                          </Pill>
                        </dd>
                      </div>
                      <div>
                        <dt>Vehicle</dt>
                        <dd>{selectedRoute.vehicle_code ?? 'Unassigned'}</dd>
                      </div>
                      <div>
                        <dt>Crew</dt>
                        <dd>{selectedRoute.crew_name ?? 'Unassigned'}</dd>
                      </div>
                      <div>
                        <dt>Scheduled</dt>
                        <dd>
                          {selectedRoute.scheduled_for
                            ? formatDateTime(selectedRoute.scheduled_for)
                            : 'Not scheduled'}
                        </dd>
                      </div>
                      <div>
                        <dt>Distance</dt>
                        <dd>{km(selectedRoute.total_distance_km)}</dd>
                      </div>
                      <div>
                        <dt>Est. duration</dt>
                        <dd>
                          {selectedRoute.estimated_duration_minutes === null
                            ? '—'
                            : `${selectedRoute.estimated_duration_minutes} min`}
                        </dd>
                      </div>
                    </dl>

                    {selectedRoute.distance_method !== 'osrm' && (
                      <Notice tone="info">
                        Distance and order use straight-line (Haversine) distances between the
                        configured bin coordinates, not a road network. Configure{' '}
                        <code>OSRM_BASE_URL</code> to use OSRM road distances.
                      </Notice>
                    )}

                    <div className="planning-actions">
                      {canOperate && selectedRoute.status === 'PLANNED' && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={busy}
                          onClick={() =>
                            void run(
                              () => updateRoute(selectedRoute.id, { status: 'IN_PROGRESS' }),
                              'Route started.',
                            )
                          }
                        >
                          <Play size={14} aria-hidden="true" /> Start route
                        </button>
                      )}
                      {canOperate && selectedRoute.status === 'IN_PROGRESS' && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={busy}
                          onClick={() =>
                            void run(
                              () => updateRoute(selectedRoute.id, { status: 'COMPLETED' }),
                              'Route completed.',
                            )
                          }
                        >
                          <CheckCircle2 size={14} aria-hidden="true" /> Complete route
                        </button>
                      )}
                      {canOperate &&
                        (selectedRoute.status === 'PLANNED' ||
                          selectedRoute.status === 'IN_PROGRESS') && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={busy}
                          onClick={() =>
                            void run(
                              () => updateRoute(selectedRoute.id, { status: 'CANCELLED' }),
                              'Route cancelled.',
                            )
                          }
                        >
                          <XCircle size={14} aria-hidden="true" /> Cancel route
                        </button>
                      )}
                      <Link to={`/map?route=${selectedRoute.id}`} className="btn btn-secondary btn-sm">
                        <MapPin size={14} aria-hidden="true" /> View on map
                      </Link>
                    </div>

                    <div className="table-wrap">
                      <div className="table-wrap-inner">
                        <table>
                          <thead>
                            <tr>
                              <th>#</th>
                              <th>Bin</th>
                              <th>Priority</th>
                              <th>Fill</th>
                              <th>Leg</th>
                              <th>Status</th>
                              <th>Actions</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedRoute.stops.map((stop) => (
                              <tr key={stop.id}>
                                <td>{stop.sequence}</td>
                                <td>
                                  <Link to={`/bins/${stop.bin_id}`} className="bin-id-link">
                                    {stop.bin_id}
                                  </Link>
                                  <div className="planning-cell-sub">{stop.location}</div>
                                </td>
                                <td>
                                  <Pill tone={PRIORITY_META[stop.priority_band].tone}>
                                    {PRIORITY_META[stop.priority_band].label} ·{' '}
                                    {stop.priority_score.toFixed(0)}
                                  </Pill>
                                </td>
                                <td>{formatPercent(stop.fill_at_planning, 1)}</td>
                                <td>{stop.leg_distance_km === null ? 'Start' : km(stop.leg_distance_km)}</td>
                                <td>
                                  <Pill tone={STOP_STATUS_META[stop.status].tone}>
                                    {STOP_STATUS_META[stop.status].label}
                                  </Pill>
                                  {stop.skipped_reason && (
                                    <div className="planning-cell-sub">{stop.skipped_reason}</div>
                                  )}
                                </td>
                                <td>
                                  {canOperate &&
                                  selectedRoute.status === 'IN_PROGRESS' &&
                                  stop.status === 'PENDING' ? (
                                    <div className="planning-inline-actions">
                                      <button
                                        type="button"
                                        className="btn btn-ghost btn-sm"
                                        disabled={busy}
                                        onClick={() => setStopAction({ type: 'collect', stop })}
                                      >
                                        <CheckCircle2 size={14} aria-hidden="true" /> Collect
                                      </button>
                                      <button
                                        type="button"
                                        className="btn btn-ghost btn-sm"
                                        disabled={busy}
                                        onClick={() => setStopAction({ type: 'skip', stop })}
                                      >
                                        <SkipForward size={14} aria-hidden="true" /> Skip
                                      </button>
                                    </div>
                                  ) : (
                                    <span className="planning-cell-sub">—</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </>
                ) : null}
              </div>
            </section>
          </div>
        )}

        {tab === 'schedules' && (
          <div className="page-stack">
            <section className="card">
              <div className="card-head">
                <div>
                  <h2>Add a recurring schedule</h2>
                  <p className="card-subtitle">
                    Schedules are weekly templates; generate a route from one to plan its next
                    occurrence.
                  </p>
                </div>
                <CalendarClock size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <div className="card-body">
                {canAdmin && (
                  <ScheduleForm
                    vehicles={vehicleRows}
                    crews={crewRows}
                    submitting={busy}
                    onSubmit={(payload) =>
                      void run(async () => {
                        await createSchedule(payload);
                      }, 'Schedule created.')
                    }
                  />
                )}
              </div>
            </section>

            <section className="card">
              <div className="card-head">
                <h2>Schedules</h2>
              </div>
              <div className="card-body">
                {(schedules.data ?? []).length === 0 ? (
                  <EmptyState
                    compact
                    icon={CalendarClock}
                    title="No schedules yet"
                    message="Create a weekly schedule above to automate planning."
                  />
                ) : (
                  <ul className="planning-list">
                    {(schedules.data ?? []).map((schedule) => (
                      <li key={schedule.id} className="planning-static-row">
                        <div>
                          <strong>{schedule.name}</strong>
                          <div className="planning-row-meta">
                            {dayName(schedule.day_of_week)} at {schedule.departure_time} ·{' '}
                            {vehicleRows.find((vehicle) => vehicle.id === schedule.vehicle_id)
                              ?.vehicle_code ?? 'No vehicle'}{' '}
                            ·{' '}
                            {crewRows.find((crew) => crew.id === schedule.crew_id)?.crew_code ??
                              'No crew'}
                          </div>
                        </div>
                        <div className="planning-inline-actions">
                          <Pill tone={schedule.active ? 'done' : 'cancelled'}>
                            {schedule.active ? 'Active' : 'Inactive'}
                          </Pill>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={!schedule.active || busy || !canAdmin}
                            onClick={() =>
                              void run(async () => {
                                const created = await createRouteFromSchedule(schedule.id);
                                setSelectedRouteId(created.id);
                                setTab('routes');
                              }, 'Route planned from schedule.')
                            }
                          >
                            Generate route
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={busy || !canAdmin}
                            onClick={() =>
                              void run(
                                () => updateSchedule(schedule.id, { active: !schedule.active }),
                                schedule.active ? 'Schedule deactivated.' : 'Schedule activated.',
                              )
                            }
                          >
                            {schedule.active ? 'Deactivate' : 'Activate'}
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>
          </div>
        )}

        {tab === 'fleet' && (
          <div className="page-stack">
            <section className="card">
              <div className="card-head">
                <div>
                  <h2>Vehicles</h2>
                  <p className="card-subtitle">
                    Depot coordinates (optional) become the route start point.
                  </p>
                </div>
                <Truck size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <div className="card-body planning-stack">
                {canAdmin && (
                  <VehicleForm
                    submitting={busy}
                    onSubmit={(payload) =>
                      void run(async () => {
                        await createVehicle(payload);
                      }, 'Vehicle registered.')
                    }
                  />
                )}
                {vehicleRows.length === 0 ? (
                  <EmptyState compact icon={Truck} title="No vehicles registered" />
                ) : (
                  <div className="table-wrap">
                    <div className="table-wrap-inner">
                      <table>
                        <thead>
                          <tr>
                            <th>Code</th>
                            <th>Name</th>
                            <th>Capacity</th>
                            <th>Depot</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {vehicleRows.map((vehicle) => (
                            <tr key={vehicle.id}>
                              <td>{vehicle.vehicle_code}</td>
                              <td>{vehicle.name}</td>
                              <td>
                                {vehicle.capacity_kg === null ? '—' : `${vehicle.capacity_kg} kg`}
                              </td>
                              <td>
                                {vehicle.depot_latitude === null
                                  ? '—'
                                  : `${vehicle.depot_latitude.toFixed(4)}, ${vehicle.depot_longitude?.toFixed(4)}`}
                              </td>
                              <td>
                                <select
                                  className="input input-compact"
                                  value={vehicle.status}
                                  disabled={busy || !canAdmin}
                                  aria-label={`Status of ${vehicle.vehicle_code}`}
                                  onChange={(event) =>
                                    void run(
                                      () =>
                                        updateVehicle(vehicle.id, {
                                          status: event.target.value as VehicleStatus,
                                        }),
                                      'Vehicle status updated.',
                                    )
                                  }
                                >
                                  <option value="AVAILABLE">Available</option>
                                  <option value="IN_USE">In use</option>
                                  <option value="MAINTENANCE">Maintenance</option>
                                </select>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            </section>

            <section className="card">
              <div className="card-head">
                <div>
                  <h2>Crews</h2>
                  <p className="card-subtitle">Crews can be assigned to routes and schedules.</p>
                </div>
                <Users size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <div className="card-body planning-stack">
                {canAdmin && (
                  <CrewForm
                    submitting={busy}
                    onSubmit={(payload) =>
                      void run(async () => {
                        await createCrew(payload);
                      }, 'Crew registered.')
                    }
                  />
                )}
                {crewRows.length === 0 ? (
                  <EmptyState compact icon={Users} title="No crews registered" />
                ) : (
                  <ul className="planning-list">
                    {crewRows.map((crew) => (
                      <li key={crew.id} className="planning-static-row">
                        <div>
                          <strong>
                            {crew.crew_code} · {crew.name}
                          </strong>
                          <div className="planning-row-meta">
                            {crew.lead_name ? `Lead: ${crew.lead_name}` : 'No lead assigned'}
                          </div>
                        </div>
                        <div className="planning-inline-actions">
                          <Pill tone={crew.active ? 'done' : 'cancelled'}>
                            {crew.active ? 'Active' : 'Inactive'}
                          </Pill>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={busy || !canAdmin}
                            onClick={() =>
                              void run(
                                () => updateCrew(crew.id, { active: !crew.active }),
                                crew.active ? 'Crew deactivated.' : 'Crew activated.',
                              )
                            }
                          >
                            {crew.active ? 'Deactivate' : 'Activate'}
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>
          </div>
        )}

        <Modal
          open={routeModalOpen}
          title="Plan a collection route"
          description="Bins are ordered by the optimiser using the configured bin coordinates. A vehicle depot, when set, is used as the start point."
          size="lg"
          onClose={() => setRouteModalOpen(false)}
        >
          <RouteForm
            bins={activeBins}
            vehicles={vehicleRows}
            crews={crewRows}
            submitting={busy}
            onCancel={() => setRouteModalOpen(false)}
            onSubmit={(payload) =>
              void run(async () => {
                const created = await createRoute(payload);
                setSelectedRouteId(created.id);
                setRouteModalOpen(false);
              }, 'Route planned.')
            }
          />
        </Modal>

        <StopActionModal
          action={stopAction}
          submitting={busy}
          onClose={() => setStopAction(null)}
          onSubmit={(payload) => {
            const action = stopAction;
            if (!action || !selectedRoute) return;
            void run(async () => {
              if (action.type === 'collect') {
                await collectStop(selectedRoute.id, action.stop.id, {
                  collected_by: payload.collectedBy,
                  notes: payload.notes,
                });
              } else {
                await skipStop(selectedRoute.id, action.stop.id, payload.reason ?? 'Skipped');
              }
              setStopAction(null);
            }, action.type === 'collect' ? 'Stop collected.' : 'Stop skipped.');
          }}
        />
      </div>
    </>
  );
}
