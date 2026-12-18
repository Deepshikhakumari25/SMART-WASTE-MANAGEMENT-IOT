import { vi } from 'vitest';
import type {
  Alert,
  AppConfig,
  AuthUser,
  Bin,
  BinListOut,
  CollectionRecord,
  CollectionRouteDetail,
  CollectionSchedule,
  Crew,
  FillTrends,
  Health,
  Prediction,
  PredictionsResponse,
  Reading,
  Vehicle,
} from '../api/types';
import {
  computeBinDetail,
  computeOverview,
  fixtureAlerts,
  fixtureAuthUsers,
  fixtureBins,
  fixtureCollections,
  fixtureConfig,
  fixtureCrews,
  fixtureHealth,
  fixturePredictions,
  fixtureReadings,
  fixtureRoutes,
  fixtureSchedules,
  fixtureTrends,
  fixtureVehicles,
  paginateAlerts,
  paginateReading,
} from './fixtures';

export interface MockApiState {
  bins: Bin[];
  readings: Reading[];
  alerts: Alert[];
  collections: CollectionRecord[];
  vehicles: Vehicle[];
  crews: Crew[];
  schedules: CollectionSchedule[];
  routes: CollectionRouteDetail[];
  authUsers: { user: AuthUser; password: string }[];
  refreshTokens: string[];
  currentUser: AuthUser | null;
  authCounter: number;
  config: AppConfig;
  health: Health;
  trends: FillTrends;
  predictions: PredictionsResponse;
  calls: { method: string; path: string; search: string }[];
  /** When true every request rejects like a network outage. */
  offline: boolean;
  /** Keys such as "GET /api/health" or "POST /api/alerts/1/acknowledge" that return HTTP 500. */
  failKeys: Set<string>;
  /** Optional artificial latency applied to every request. */
  delaysMs: number;
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

export function createMockApi(overrides: Partial<MockApiState> = {}): MockApiState {
  return {
    bins: clone(fixtureBins),
    readings: clone(fixtureReadings),
    alerts: clone(fixtureAlerts),
    collections: clone(fixtureCollections),
    vehicles: clone(fixtureVehicles),
    crews: clone(fixtureCrews),
    schedules: clone(fixtureSchedules),
    routes: clone(fixtureRoutes),
    authUsers: clone(fixtureAuthUsers),
    refreshTokens: [],
    currentUser: null,
    authCounter: 0,
    config: clone(fixtureConfig),
    health: clone(fixtureHealth),
    trends: clone(fixtureTrends),
    predictions: clone(fixturePredictions),
    calls: [],
    offline: false,
    failKeys: new Set<string>(),
    delaysMs: 0,
    ...overrides,
  };
}

function withAlertCounts(state: MockApiState, bins: Bin[]): Bin[] {
  return bins.map((bin) => ({
    ...bin,
    active_alert_count: state.alerts.filter(
      (alert) => alert.bin_id === bin.bin_id && alert.resolved_at === null,
    ).length,
  }));
}

function binList(state: MockApiState, bins: Bin[]): BinListOut {
  const items = withAlertCounts(state, bins);
  return {
    items,
    total: items.length,
    simulated: items.filter((bin) => bin.is_simulated).length,
    hardware: items.filter((bin) => !bin.is_simulated).length,
  };
}

function sortAlerts(items: Alert[]): Alert[] {
  return items.slice().sort((a, b) => {
    const diff = new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
    return diff !== 0 ? diff : b.id - a.id;
  });
}

async function readBody(init?: RequestInit): Promise<Record<string, unknown>> {
  if (!init?.body) return {};
  if (typeof init.body === 'string') {
    try {
      return JSON.parse(init.body) as Record<string, unknown>;
    } catch {
      return {};
    }
  }
  return {};
}

function routeWithCounts(route: CollectionRouteDetail): CollectionRouteDetail {
  return {
    ...route,
    stop_count: route.stops.length,
    pending_stops: route.stops.filter((stop) => stop.status === 'PENDING').length,
    collected_stops: route.stops.filter((stop) => stop.status === 'COLLECTED').length,
    skipped_stops: route.stops.filter((stop) => stop.status === 'SKIPPED').length,
  };
}

function mockPriority(fill: number | null): {
  score: number;
  band: 'URGENT' | 'HIGH' | 'MEDIUM' | 'LOW';
} {
  const score = Math.min(100, Math.round((fill ?? 0) * 0.5 + 30));
  const band = score >= 75 ? 'URGENT' : score >= 55 ? 'HIGH' : score >= 35 ? 'MEDIUM' : 'LOW';
  return { score, band };
}

function buildRoute(
  state: MockApiState,
  body: Record<string, unknown>,
  scheduleId: number | null = null,
): CollectionRouteDetail {
  const vehicle = state.vehicles.find((item) => item.id === Number(body.vehicle_id));
  const crew = state.crews.find((item) => item.id === Number(body.crew_id));
  const requested = Array.isArray(body.bin_ids) ? body.bin_ids.map(String) : null;
  const bins = (requested
    ? state.bins.filter((bin) => requested.includes(bin.bin_id))
    : state.bins.filter((bin) => bin.active_status)
  )
    .slice()
    .sort((a, b) => a.bin_id.localeCompare(b.bin_id));
  const id = Math.max(0, ...state.routes.map((route) => route.id)) + 1;
  let stopId = Math.max(0, ...state.routes.flatMap((route) => route.stops.map((stop) => stop.id))) + 1;
  let legTotal = 0;
  const stops = bins.map((bin, index) => {
    const leg = index === 0 ? 0 : 1.5;
    legTotal += leg;
    const priority = mockPriority(bin.current_fill_percentage);
    return {
      id: stopId++,
      sequence: index + 1,
      bin_id: bin.bin_id,
      location: bin.location,
      latitude: bin.latitude,
      longitude: bin.longitude,
      priority_score: priority.score,
      priority_band: priority.band,
      fill_at_planning: bin.current_fill_percentage,
      current_fill_percentage: bin.current_fill_percentage,
      current_status: bin.current_status,
      status: 'PENDING' as const,
      leg_distance_km: leg,
      collected_at: null,
      skipped_reason: null,
      collection_record_id: null,
    };
  });
  const now = new Date().toISOString();
  const created = routeWithCounts({
    id,
    route_code: `RT-${String(id).padStart(5, '0')}`,
    name: String(body.name ?? 'Mock route'),
    scheduled_for: typeof body.scheduled_for === 'string' ? body.scheduled_for : null,
    status: 'PLANNED',
    schedule_id: scheduleId,
    vehicle_id: vehicle?.id ?? null,
    vehicle_code: vehicle?.vehicle_code ?? null,
    crew_id: crew?.id ?? null,
    crew_name: crew?.name ?? null,
    stop_count: 0,
    pending_stops: 0,
    collected_stops: 0,
    skipped_stops: 0,
    total_distance_km: Number(legTotal.toFixed(2)),
    estimated_duration_minutes: Math.round(legTotal * 3 + stops.length * 5),
    optimization_method:
      body.optimize === false ? 'manual_priority_order' : 'nearest_neighbor_2opt',
    distance_method: 'haversine',
    notes: typeof body.notes === 'string' ? body.notes : null,
    started_at: null,
    completed_at: null,
    created_at: now,
    stops,
  });
  state.routes.unshift(created);
  return created;
}

function nextId(rows: { id: number }[]): number {
  return Math.max(0, ...rows.map((row) => row.id)) + 1;
}

function handle(state: MockApiState, method: string, url: URL, body: Record<string, unknown>): Response {
  const path = url.pathname;
  const params = url.searchParams;

  // ---- System ----
  if (method === 'GET' && path === '/api/health') return json(state.health);
  if (method === 'GET' && path === '/api/config') {    const simulated = state.bins.filter((bin) => bin.active_status && bin.is_simulated).length;
    const active = state.bins.filter((bin) => bin.active_status);
    const mode =
      active.length === 0 || simulated === active.length
        ? 'simulation'
        : simulated === 0
          ? 'hardware'
          : 'mixed';
    return json({ ...state.config, data_mode: mode });
  }

  // ---- Authentication ----
  if (path === '/api/auth/login' && method === 'POST') {
    const username = String(body.username ?? '').trim().toLowerCase();
    const entry = state.authUsers.find(
      (item) => item.user.username === username && item.password === String(body.password ?? ''),
    );
    if (!entry) return json({ detail: 'Invalid username or password' }, 401);
    state.currentUser = entry.user;
    state.authCounter += 1;
    const refresh = `refresh-${username}-${state.authCounter}`;
    state.refreshTokens.push(refresh);
    return json({
      access_token: `access-${username}-${state.authCounter}`,
      refresh_token: refresh,
      token_type: 'bearer',
      expires_in: 900,
      user: entry.user,
    });
  }

  if (path === '/api/auth/register' && method === 'POST') {
    const username = String(body.username ?? '').trim().toLowerCase();
    if (state.authUsers.some((item) => item.user.username === username)) {
      return json({ detail: 'Username is already registered' }, 409);
    }
    const now = new Date().toISOString();
    const user: AuthUser = {
      id: nextId(state.authUsers.map((item) => item.user)),
      username,
      role: state.authUsers.length === 0 ? 'ADMIN' : 'VIEWER',
      full_name: typeof body.full_name === 'string' ? body.full_name : null,
      is_active: true,
      last_login_at: null,
      created_at: now,
      updated_at: now,
    };
    state.authUsers.push({ user, password: String(body.password ?? '') });
    return json(user, 201);
  }

  if (path === '/api/auth/refresh' && method === 'POST') {
    const index = state.refreshTokens.indexOf(String(body.refresh_token ?? ''));
    if (index < 0) return json({ detail: 'Invalid refresh token' }, 401);
    state.refreshTokens.splice(index, 1);
    const user = state.currentUser ?? state.authUsers[0]?.user;
    if (!user) return json({ detail: 'Invalid refresh token' }, 401);
    state.authCounter += 1;
    const refresh = `refresh-rotated-${state.authCounter}`;
    state.refreshTokens.push(refresh);
    return json({
      access_token: `access-rotated-${state.authCounter}`,
      refresh_token: refresh,
      token_type: 'bearer',
      expires_in: 900,
      user,
    });
  }

  if (path === '/api/auth/logout' && method === 'POST') {
    const token = String(body.refresh_token ?? '');
    state.refreshTokens = state.refreshTokens.filter((item) => item !== token);
    return new Response(null, { status: 204 });
  }

  if (path === '/api/auth/me' && method === 'GET') {
    if (!state.currentUser) return json({ detail: 'Not authenticated' }, 401);
    return json(state.currentUser);
  }

  // ---- Analytics ----
  if (method === 'GET' && path === '/api/analytics/overview') {
    return json(computeOverview(state.bins, state.alerts, state.readings, state.collections));
  }
  if (method === 'GET' && path === '/api/analytics/fill-trends') {
    const binId = params.get('bin_id');
    const trends = clone(state.trends);
    trends.period_days = Number(params.get('days') ?? 7);
    trends.bin_id = binId;
    if (binId) {
      trends.bin_series = trends.bin_series.filter((series) => series.bin_id === binId);
      trends.bin_comparison = trends.bin_comparison.filter((row) => row.bin_id === binId);
    }
    return json(trends);
  }
  if (method === 'GET' && path === '/api/analytics/predictions') {
    const binId = params.get('bin_id');
    const response = clone(state.predictions);
    response.window_hours = Number(params.get('window_hours') ?? 24);
    if (binId) {
      response.predictions = response.predictions.filter(
        (prediction: Prediction) => prediction.bin_id === binId,
      );
    }
    return json(response);
  }

  // ---- Bins ----
  if (path === '/api/bins' && method === 'GET') {
    let bins = state.bins.filter((bin) => {
      if (params.get('include_inactive') !== 'true' && !bin.active_status) return false;
      const status = params.get('status');
      if (status && bin.current_status !== status) return false;
      const simulated = params.get('simulated');
      if (simulated === 'true' && !bin.is_simulated) return false;
      if (simulated === 'false' && bin.is_simulated) return false;
      return true;
    });
    bins = bins.slice().sort((a, b) => a.bin_id.localeCompare(b.bin_id));
    return json(binList(state, bins));
  }

  if (path === '/api/bins' && method === 'POST') {
    const binId = String(body.bin_id ?? '');
    if (state.bins.some((bin) => bin.bin_id === binId)) {
      return json({ detail: `Bin '${binId}' is already registered` }, 409);
    }
    const now = new Date().toISOString();
    const depth = Number(body.bin_depth_cm ?? 40);
    const min = Number(body.sensor_min_cm ?? 2);
    const created: Bin = {
      id: Math.max(0, ...state.bins.map((bin) => bin.id)) + 1,
      bin_id: binId,
      location: String(body.location ?? ''),
      latitude: Number(body.latitude ?? 0),
      longitude: Number(body.longitude ?? 0),
      installation_date: String(body.installation_date ?? now.slice(0, 10)),
      active_status: body.active_status === undefined ? true : Boolean(body.active_status),
      bin_depth_cm: depth,
      sensor_min_cm: min,
      sensor_max_cm: body.sensor_max_cm === undefined ? depth + 5 : Number(body.sensor_max_cm),
      is_simulated: body.is_simulated === undefined ? true : Boolean(body.is_simulated),
      current_fill_percentage: null,
      current_status: 'OFFLINE',
      current_sensor_status: 'UNKNOWN',
      last_threshold_status: null,
      last_distance_cm: null,
      last_seen_at: null,
      last_reading_at: null,
      created_at: now,
      updated_at: now,
      active_alert_count: 0,
    };
    state.bins.push(created);
    return json(created, 201);
  }

  const collectionsMatch = /^\/api\/bins\/([^/]+)\/collections$/.exec(path);
  if (collectionsMatch) {
    const binId = decodeURIComponent(collectionsMatch[1] as string);
    const bin = state.bins.find((item) => item.bin_id === binId);
    if (!bin) return json({ detail: `Bin '${binId}' not found` }, 404);

    if (method === 'GET') {
      const limit = Number(params.get('limit') ?? 50);
      const records = state.collections
        .filter((record) => record.bin_id === binId)
        .slice()
        .sort((a, b) => new Date(b.collected_at).getTime() - new Date(a.collected_at).getTime())
        .slice(0, limit);
      return json(records);
    }
    if (method === 'POST') {
      const now = new Date().toISOString();
      const record: CollectionRecord = {
        id: Math.max(0, ...state.collections.map((item) => item.id)) + 1,
        bin_id: binId,
        collected_at: typeof body.collected_at === 'string' ? body.collected_at : now,
        fill_before_percentage:
          body.fill_before_percentage === undefined
            ? bin.current_fill_percentage
            : Number(body.fill_before_percentage),
        fill_after_percentage:
          body.fill_after_percentage === undefined ? 0 : Number(body.fill_after_percentage),
        collected_by: typeof body.collected_by === 'string' ? body.collected_by : null,
        notes: typeof body.notes === 'string' ? body.notes : null,
        source: 'manual',
        created_at: now,
      };
      state.collections.unshift(record);
      for (const alert of state.alerts) {
        if (alert.bin_id === binId && alert.resolved_at === null) {
          alert.resolved_at = now;
          alert.is_active = false;
        }
      }
      bin.last_threshold_status = 'NORMAL';
      return json(record, 201);
    }
  }

  const binMatch = /^\/api\/bins\/([^/]+)$/.exec(path);
  if (binMatch) {
    const binId = decodeURIComponent(binMatch[1] as string);
    const bin = state.bins.find((item) => item.bin_id === binId);
    if (!bin) return json({ detail: `Bin '${binId}' not found` }, 404);
    if (method === 'GET') {
      const detail = computeBinDetail(bin, state.readings, state.alerts);
      return json({ ...detail, active_alert_count: detail.active_alerts.length });
    }
    if (method === 'PATCH') {
      Object.assign(bin, body, { updated_at: new Date().toISOString() });
      return json(bin);
    }
    if (method === 'DELETE') {
      const counts = {
        readings: state.readings.filter((item) => item.bin_id === binId).length,
        alerts: state.alerts.filter((item) => item.bin_id === binId).length,
        'collection records': state.collections.filter((item) => item.bin_id === binId).length,
        'route stops': state.routes.reduce(
          (sum, route) => sum + route.stops.filter((stop) => stop.bin_id === binId).length,
          0,
        ),
      };
      const parts = Object.entries(counts)
        .filter(([, count]) => count > 0)
        .map(([label, count]) => `${count} ${label}${count === 1 ? '' : 's'}`);
      if (parts.length > 0) {
        return json(
          {
            detail: `Bin '${binId}' cannot be deleted because it has dependent records (${parts.join(', ')}). Deactivate it instead (PATCH active_status=false); its history is preserved.`,
          },
          409,
        );
      }
      state.bins = state.bins.filter((item) => item.bin_id !== binId);
      return new Response(null, { status: 204 });
    }
  }

  // ---- Readings ----
  if (path === '/api/readings' && method === 'GET') {
    let items = state.readings.slice();
    const binId = params.get('bin_id');
    if (binId) {
      if (!state.bins.some((bin) => bin.bin_id === binId)) {
        return json({ detail: `Bin '${binId}' not found` }, 404);
      }
      items = items.filter((reading) => reading.bin_id === binId);
    }
    const sensorStatus = params.get('sensor_status');
    if (sensorStatus) items = items.filter((reading) => reading.sensor_status === sensorStatus);
    if (params.get('valid_only') === 'true') {
      items = items.filter(
        (reading) => reading.sensor_status === 'OK' && reading.fill_percentage !== null,
      );
    }
    items.sort((a, b) => {
      const diff = new Date(b.recorded_at).getTime() - new Date(a.recorded_at).getTime();
      return diff !== 0 ? diff : b.id - a.id;
    });
    const page = Math.max(1, Number(params.get('page') ?? 1));
    const pageSize = Math.max(1, Number(params.get('page_size') ?? 50));
    return json(paginateReading(items, page, pageSize));
  }

  // ---- Alerts ----
  if (path === '/api/alerts' && method === 'GET') {
    const binId = params.get('bin_id');
    const status = params.get('status') ?? 'all';
    const alertType = params.get('alert_type');
    const acknowledged = params.get('acknowledged');

    let items = state.alerts.slice();
    if (binId) items = items.filter((alert) => alert.bin_id === binId);
    const activeCount = items.filter((alert) => alert.resolved_at === null).length;
    if (alertType) items = items.filter((alert) => alert.alert_type === alertType);
    if (acknowledged === 'true') items = items.filter((alert) => alert.acknowledged);
    if (acknowledged === 'false') items = items.filter((alert) => !alert.acknowledged);
    if (status === 'active') items = items.filter((alert) => alert.resolved_at === null);
    if (status === 'resolved') items = items.filter((alert) => alert.resolved_at !== null);

    const sorted = sortAlerts(items);
    const page = Math.max(1, Number(params.get('page') ?? 1));
    const pageSize = Math.max(1, Number(params.get('page_size') ?? 25));
    return json(paginateAlerts(sorted, page, pageSize, activeCount));
  }

  const ackMatch = /^\/api\/alerts\/(\d+)\/acknowledge$/.exec(path);
  if (ackMatch && method === 'POST') {
    const alertId = Number(ackMatch[1]);
    const alert = state.alerts.find((item) => item.id === alertId);
    if (!alert) return json({ detail: `Alert ${alertId} not found` }, 404);
    if (!alert.acknowledged) {
      alert.acknowledged = true;
      alert.acknowledged_at = new Date().toISOString();
    }
    return json(alert);
  }

  // ---- Collection planning ----
  if (path === '/api/vehicles' && method === 'GET') return json(state.vehicles);
  if (path === '/api/vehicles' && method === 'POST') {
    const now = new Date().toISOString();
    const created: Vehicle = {
      id: nextId(state.vehicles),
      vehicle_code: String(body.vehicle_code ?? ''),
      name: String(body.name ?? ''),
      capacity_kg: body.capacity_kg === undefined ? null : Number(body.capacity_kg),
      status: (body.status as Vehicle['status']) ?? 'AVAILABLE',
      depot_latitude:
        body.depot_latitude === undefined ? null : Number(body.depot_latitude),
      depot_longitude:
        body.depot_longitude === undefined ? null : Number(body.depot_longitude),
      notes: null,
      created_at: now,
      updated_at: now,
    };
    state.vehicles.push(created);
    return json(created, 201);
  }
  const vehicleMatch = /^\/api\/vehicles\/(\d+)$/.exec(path);
  if (vehicleMatch && method === 'PATCH') {
    const vehicle = state.vehicles.find((item) => item.id === Number(vehicleMatch[1]));
    if (!vehicle) return json({ detail: `Vehicle ${vehicleMatch[1]} not found` }, 404);
    Object.assign(vehicle, body, { updated_at: new Date().toISOString() });
    return json(vehicle);
  }

  if (path === '/api/crews' && method === 'GET') return json(state.crews);
  if (path === '/api/crews' && method === 'POST') {
    const now = new Date().toISOString();
    const created: Crew = {
      id: nextId(state.crews),
      crew_code: String(body.crew_code ?? ''),
      name: String(body.name ?? ''),
      lead_name: typeof body.lead_name === 'string' ? body.lead_name : null,
      active: body.active === undefined ? true : Boolean(body.active),
      notes: null,
      created_at: now,
      updated_at: now,
    };
    state.crews.push(created);
    return json(created, 201);
  }
  const crewMatch = /^\/api\/crews\/(\d+)$/.exec(path);
  if (crewMatch && method === 'PATCH') {
    const crew = state.crews.find((item) => item.id === Number(crewMatch[1]));
    if (!crew) return json({ detail: `Crew ${crewMatch[1]} not found` }, 404);
    Object.assign(crew, body, { updated_at: new Date().toISOString() });
    return json(crew);
  }

  if (path === '/api/collection-schedules' && method === 'GET') return json(state.schedules);
  if (path === '/api/collection-schedules' && method === 'POST') {
    const now = new Date().toISOString();
    const created: CollectionSchedule = {
      id: nextId(state.schedules),
      name: String(body.name ?? ''),
      day_of_week: Number(body.day_of_week ?? 0),
      departure_time: String(body.departure_time ?? '07:00:00'),
      vehicle_id: body.vehicle_id === undefined ? null : Number(body.vehicle_id),
      crew_id: body.crew_id === undefined ? null : Number(body.crew_id),
      active: body.active === undefined ? true : Boolean(body.active),
      notes: null,
      created_at: now,
      updated_at: now,
    };
    state.schedules.push(created);
    return json(created, 201);
  }
  const scheduleMatch = /^\/api\/collection-schedules\/(\d+)$/.exec(path);
  if (scheduleMatch && method === 'PATCH') {
    const schedule = state.schedules.find((item) => item.id === Number(scheduleMatch[1]));
    if (!schedule) return json({ detail: `Schedule ${scheduleMatch[1]} not found` }, 404);
    Object.assign(schedule, body, { updated_at: new Date().toISOString() });
    return json(schedule);
  }
  const scheduleRouteMatch = /^\/api\/collection-schedules\/(\d+)\/routes$/.exec(path);
  if (scheduleRouteMatch && method === 'POST') {
    const schedule = state.schedules.find((item) => item.id === Number(scheduleRouteMatch[1]));
    if (!schedule) return json({ detail: `Schedule ${scheduleRouteMatch[1]} not found` }, 404);
    return json(
      buildRoute(
        state,
        {
          name: `${schedule.name} - generated`,
          vehicle_id: schedule.vehicle_id,
          crew_id: schedule.crew_id,
        },
        schedule.id,
      ),
      201,
    );
  }

  if (path === '/api/collection-routes' && method === 'GET') {
    return json(state.routes.map(({ stops: _stops, ...rest }) => rest));
  }
  if (path === '/api/collection-routes' && method === 'POST') {
    return json(buildRoute(state, body), 201);
  }
  const routeMatch = /^\/api\/collection-routes\/(\d+)$/.exec(path);
  if (routeMatch && method === 'GET') {
    const route = state.routes.find((item) => item.id === Number(routeMatch[1]));
    if (!route) return json({ detail: `Route ${routeMatch[1]} not found` }, 404);
    return json(routeWithCounts(route));
  }
  if (routeMatch && method === 'PATCH') {
    const route = state.routes.find((item) => item.id === Number(routeMatch[1]));
    if (!route) return json({ detail: `Route ${routeMatch[1]} not found` }, 404);
    const now = new Date().toISOString();
    if (typeof body.status === 'string') {
      route.status = body.status as CollectionRouteDetail['status'];
      if (body.status === 'IN_PROGRESS') route.started_at = now;
      if (body.status === 'COMPLETED') route.completed_at = now;
      const vehicle = state.vehicles.find((item) => item.id === route.vehicle_id);
      if (vehicle) {
        if (body.status === 'IN_PROGRESS') vehicle.status = 'IN_USE';
        if (body.status === 'COMPLETED' || body.status === 'CANCELLED') {
          if (vehicle.status === 'IN_USE') vehicle.status = 'AVAILABLE';
        }
      }
    }
    if ('vehicle_id' in body) {
      route.vehicle_id = body.vehicle_id === null ? null : Number(body.vehicle_id);
      route.vehicle_code =
        state.vehicles.find((item) => item.id === route.vehicle_id)?.vehicle_code ?? null;
    }
    if ('crew_id' in body) {
      route.crew_id = body.crew_id === null ? null : Number(body.crew_id);
      route.crew_name =
        state.crews.find((item) => item.id === route.crew_id)?.name ?? null;
    }
    return json(routeWithCounts(route));
  }
  const stopActionMatch = /^\/api\/collection-routes\/(\d+)\/stops\/(\d+)\/(collect|skip)$/.exec(
    path,
  );
  if (stopActionMatch && method === 'POST') {
    const route = state.routes.find((item) => item.id === Number(stopActionMatch[1]));
    const stop = route?.stops.find((item) => item.id === Number(stopActionMatch[2]));
    if (!route || !stop) return json({ detail: 'Stop not found' }, 404);
    if (route.status !== 'IN_PROGRESS') {
      return json({ detail: 'Route must be IN_PROGRESS before collecting stops' }, 409);
    }
    if (stop.status !== 'PENDING') {
      return json({ detail: `Stop ${stop.id} is already ${stop.status}` }, 409);
    }
    const now = new Date().toISOString();
    if (stopActionMatch[3] === 'collect') {
      const bin = state.bins.find((item) => item.bin_id === stop.bin_id);
      const record: CollectionRecord = {
        id: nextId(state.collections),
        bin_id: stop.bin_id,
        collected_at: now,
        fill_before_percentage: bin?.current_fill_percentage ?? null,
        fill_after_percentage:
          typeof body.fill_after_percentage === 'number' ? body.fill_after_percentage : 0,
        collected_by: typeof body.collected_by === 'string' ? body.collected_by : route.crew_name,
        notes: typeof body.notes === 'string' ? body.notes : `Collected on route ${route.route_code}`,
        source: 'manual',
        created_at: now,
      };
      state.collections.unshift(record);
      for (const alert of state.alerts) {
        if (alert.bin_id === stop.bin_id && alert.resolved_at === null) {
          alert.resolved_at = now;
          alert.is_active = false;
        }
      }
      if (bin) bin.last_threshold_status = 'NORMAL';
      stop.status = 'COLLECTED';
      stop.collected_at = now;
      stop.collection_record_id = record.id;
    } else {
      stop.status = 'SKIPPED';
      stop.skipped_reason = String(body.reason ?? 'Skipped');
    }
    return json(stop);
  }

  return json({ detail: `No mock route for ${method} ${path}` }, 404);
}

export function installMockApi(overrides: Partial<MockApiState> = {}): MockApiState {
  const state = createMockApi(overrides);
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const urlString =
      typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const method = (init?.method ?? 'GET').toUpperCase();
    const url = new URL(urlString, 'http://localhost');
    state.calls.push({ method, path: url.pathname, search: url.search });

    if (state.delaysMs > 0) {
      await new Promise<void>((resolve, reject) => {
        const timer = window.setTimeout(resolve, state.delaysMs);
        init?.signal?.addEventListener('abort', () => {
          window.clearTimeout(timer);
          reject(new DOMException('The operation was aborted.', 'AbortError'));
        });
      });
    } else if (init?.signal?.aborted) {
      throw new DOMException('The operation was aborted.', 'AbortError');
    }

    if (state.offline) throw new TypeError('Failed to fetch');
    const key = `${method} ${url.pathname}`;
    if (state.failKeys.has(key)) {
      return json({ detail: 'Simulated backend failure' }, 500);
    }
    const body = await readBody(init);
    return handle(state, method, url, body);
  });
  vi.stubGlobal('fetch', fetchMock);
  return state;
}

/** Helper to find recorded calls matching a method and path. */
export function findCalls(state: MockApiState, method: string, path: string) {
  return state.calls.filter((call) => call.method === method && call.path === path);
}
