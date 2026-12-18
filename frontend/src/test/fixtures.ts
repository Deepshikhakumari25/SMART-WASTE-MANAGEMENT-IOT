import type {
  Alert,
  AlertPage,
  AppConfig,
  AuthUser,
  Bin,
  BinDetail,
  BinListOut,
  BinStatus,
  CollectionRecord,
  CollectionRouteDetail,
  CollectionSchedule,
  Crew,
  FillTrends,
  Health,
  Overview,
  PredictionsResponse,
  Reading,
  ReadingPage,
  Vehicle,
} from '../api/types';

const NOW = Date.now();
const MIN = 60_000;
const HOUR = 3_600_000;
const DAY = 24 * HOUR;

export function isoAt(offsetMs: number): string {
  return new Date(NOW + offsetMs).toISOString();
}

export function minutesAgo(minutes: number): string {
  return isoAt(-minutes * MIN);
}

export function dayKey(daysAgo: number): string {
  return new Date(NOW - daysAgo * DAY).toISOString().slice(0, 10);
}

export function makeBin(bin_id: string, overrides: Partial<Bin> = {}): Bin {
  return {
    id: 1,
    bin_id,
    location: 'Sample Location',
    latitude: 12.9716,
    longitude: 77.5946,
    installation_date: '2026-01-15',
    active_status: true,
    bin_depth_cm: 40,
    sensor_min_cm: 2,
    sensor_max_cm: 45,
    is_simulated: true,
    current_fill_percentage: 25,
    current_status: 'NORMAL',
    current_sensor_status: 'OK',
    last_threshold_status: 'NORMAL',
    last_distance_cm: 30,
    last_seen_at: isoAt(-10_000),
    last_reading_at: isoAt(-11_000),
    created_at: isoAt(-30 * DAY),
    updated_at: isoAt(-11_000),
    active_alert_count: 0,
    ...overrides,
  };
}

export const fixtureBins: Bin[] = [
  makeBin('BIN001', {
    id: 1,
    location: 'Central Market - North Gate',
    latitude: 12.9762,
    longitude: 77.5929,
    bin_depth_cm: 40,
    sensor_max_cm: 45,
    current_fill_percentage: 94.2,
    current_status: 'CRITICAL',
    last_threshold_status: 'CRITICAL',
    last_distance_cm: 2.3,
    last_seen_at: isoAt(-5_000),
    last_reading_at: isoAt(-6_000),
    active_alert_count: 1,
  }),
  makeBin('BIN002', {
    id: 2,
    location: 'City Library - East Wing',
    latitude: 12.9698,
    longitude: 77.601,
    bin_depth_cm: 45,
    sensor_max_cm: 50,
    current_fill_percentage: 84.6,
    current_status: 'ALMOST_FULL',
    last_threshold_status: 'ALMOST_FULL',
    last_distance_cm: 6.9,
    last_seen_at: isoAt(-60_000),
    last_reading_at: isoAt(-61_000),
    active_alert_count: 1,
  }),
  makeBin('BIN003', {
    id: 3,
    location: 'Riverside Park - Pavilion',
    latitude: 12.9611,
    longitude: 77.5886,
    bin_depth_cm: 50,
    sensor_max_cm: 55,
    current_fill_percentage: 65,
    current_status: 'MONITOR',
    last_threshold_status: 'MONITOR',
    last_distance_cm: 17.5,
    last_seen_at: isoAt(-2 * MIN),
    last_reading_at: isoAt(-2 * MIN - 1000),
    active_alert_count: 0,
  }),
  makeBin('BIN004', {
    id: 4,
    location: 'Metro Station - Concourse',
    latitude: 12.9784,
    longitude: 77.5996,
    bin_depth_cm: 35,
    sensor_max_cm: 40,
    current_fill_percentage: 32.5,
    current_status: 'NORMAL',
    last_threshold_status: 'NORMAL',
    last_distance_cm: 23.6,
    last_seen_at: isoAt(-30_000),
    last_reading_at: isoAt(-31_000),
    active_alert_count: 0,
  }),
  makeBin('BIN005', {
    id: 5,
    location: 'Tech Park - Block C',
    latitude: 12.985,
    longitude: 77.605,
    installation_date: '2026-02-01',
    current_fill_percentage: null,
    current_status: 'OFFLINE',
    current_sensor_status: 'NO_DATA',
    last_threshold_status: null,
    last_distance_cm: null,
    last_seen_at: isoAt(-3 * HOUR),
    last_reading_at: isoAt(-3 * HOUR),
    active_alert_count: 1,
  }),
];

function makeReading(
  id: number,
  bin: Bin,
  fill: number | null,
  minutesOffset: number,
  overrides: Partial<Reading> = {},
): Reading {
  const depth = bin.bin_depth_cm;
  const rawDistance = fill === null ? null : Number((depth * (1 - fill / 100)).toFixed(2));
  return {
    id,
    bin_id: bin.bin_id,
    distance_cm: rawDistance,
    raw_distance_cm: rawDistance,
    fill_percentage: fill,
    temperature: 27.5,
    humidity: 55,
    sensor_status: 'OK',
    status: fill === null ? 'OFFLINE' : fill >= 90 ? 'CRITICAL' : fill >= 80 ? 'ALMOST_FULL' : fill >= 50 ? 'MONITOR' : 'NORMAL',
    recorded_at: minutesAgo(minutesOffset),
    received_at: minutesAgo(minutesOffset - 0.02),
    ...overrides,
  };
}

export function makeReadingFor(
  id: number,
  bin: Bin,
  fill: number | null,
  minutes: number,
  overrides: Partial<Reading> = {},
): Reading {
  return makeReading(id, bin, fill, minutes, overrides);
}

/** Newest-first readings, mirroring GET /api/readings ordering. */
export const fixtureReadings: Reading[] = [
  makeReading(106, fixtureBins[0], 94.2, 0.1),
  makeReading(105, fixtureBins[0], 92.0, 20, { raw_distance_cm: 3.3 }),
  makeReading(104, fixtureBins[0], 88.0, 60),
  makeReading(103, fixtureBins[0], 85.0, 120),
  makeReading(102, fixtureBins[0], 80.0, 180),
  makeReading(206, fixtureBins[1], 84.6, 1),
  makeReading(205, fixtureBins[1], 78.0, 45),
  makeReading(204, fixtureBins[1], 70.0, 100),
  makeReading(304, fixtureBins[2], 65.0, 2),
  makeReading(303, fixtureBins[2], 62.0, 25),
  makeReading(302, fixtureBins[2], 61.0, 30, {
    fill_percentage: null,
    distance_cm: null,
    raw_distance_cm: -1,
    sensor_status: 'ERROR',
    status: 'OFFLINE',
    temperature: null,
    humidity: null,
  }),
  makeReading(301, fixtureBins[2], 58.0, 70),
  makeReading(404, fixtureBins[3], 32.5, 0.5),
  makeReading(403, fixtureBins[3], 31.0, 20),
  makeReading(402, fixtureBins[3], 30.0, 60),
  makeReading(401, fixtureBins[3], 28.0, 120),
  makeReading(504, fixtureBins[4], 44.0, 180),
  makeReading(503, fixtureBins[4], 42.0, 190),
  makeReading(502, fixtureBins[4], 41.0, 200),
  makeReading(501, fixtureBins[4], 39.0, 210),
];

export const fixtureAlerts: Alert[] = [
  {
    id: 1,
    bin_id: 'BIN001',
    alert_type: 'CRITICAL',
    fill_percentage: 94.2,
    message: 'Bin BIN001 reached CRITICAL fill level (94.2%).',
    acknowledged: false,
    acknowledged_at: null,
    resolved_at: null,
    created_at: minutesAgo(5),
    is_active: true,
  },
  {
    id: 2,
    bin_id: 'BIN002',
    alert_type: 'ALMOST_FULL',
    fill_percentage: 84.6,
    message: 'Bin BIN002 reached ALMOST_FULL fill level (84.6%).',
    acknowledged: true,
    acknowledged_at: minutesAgo(8),
    resolved_at: null,
    created_at: minutesAgo(15),
    is_active: true,
  },
  {
    id: 3,
    bin_id: 'BIN005',
    alert_type: 'OFFLINE',
    fill_percentage: null,
    message: 'Bin BIN005 has not reported telemetry within the offline timeout.',
    acknowledged: false,
    acknowledged_at: null,
    resolved_at: null,
    created_at: minutesAgo(2),
    is_active: true,
  },
  {
    id: 4,
    bin_id: 'BIN003',
    alert_type: 'MONITOR',
    fill_percentage: 65,
    message: 'Bin BIN003 reached MONITOR fill level (65.0%).',
    acknowledged: true,
    acknowledged_at: minutesAgo(180),
    resolved_at: minutesAgo(120),
    created_at: minutesAgo(200),
    is_active: false,
  },
  {
    id: 5,
    bin_id: 'BIN004',
    alert_type: 'SENSOR_ERROR',
    fill_percentage: null,
    message: 'Sensor error reported by BIN004 (NO_ECHO).',
    acknowledged: true,
    acknowledged_at: minutesAgo(1400),
    resolved_at: minutesAgo(1380),
    created_at: minutesAgo(1440),
    is_active: false,
  },
];

export const fixtureCollections: CollectionRecord[] = [
  {
    id: 1,
    bin_id: 'BIN001',
    collected_at: isoAt(-2 * DAY),
    fill_before_percentage: 92,
    fill_after_percentage: 0,
    collected_by: 'Crew 2',
    notes: 'Morning pickup',
    source: 'manual',
    created_at: isoAt(-2 * DAY),
  },
  {
    id: 2,
    bin_id: 'BIN001',
    collected_at: isoAt(-1 * DAY),
    fill_before_percentage: 70,
    fill_after_percentage: 4,
    collected_by: null,
    notes: null,
    source: 'telemetry_detected',
    created_at: isoAt(-1 * DAY),
  },
  {
    id: 3,
    bin_id: 'BIN002',
    collected_at: isoAt(-2 * DAY),
    fill_before_percentage: 88,
    fill_after_percentage: 0,
    collected_by: 'Crew 1',
    notes: null,
    source: 'manual',
    created_at: isoAt(-2 * DAY),
  },
];

export const fixtureConfig: AppConfig = {
  app_name: 'Smart Waste Management & Bin Level Detection System',
  version: '1.0.0',
  environment: 'development',
  data_mode: 'simulation',
  status_thresholds: [
    { status: 'NORMAL', min_fill: 0, max_fill: 49, label: '0-49%' },
    { status: 'MONITOR', min_fill: 50, max_fill: 79, label: '50-79%' },
    { status: 'ALMOST_FULL', min_fill: 80, max_fill: 89, label: '80-89%' },
    { status: 'CRITICAL', min_fill: 90, max_fill: 100, label: '90-100%' },
  ],
  offline_after_seconds: 30,
  sensor_median_window: 5,
  collection_drop_threshold_percentage: 25,
  mqtt_topics: {
    data: 'smartwaste/bin/+/data',
    alert: 'smartwaste/bin/+/alert',
  },
  realtime_transport: 'HTTP polling',
  notes: [
    'Fill percentages 0-49 are NORMAL, 50-79 MONITOR, 80-89 ALMOST_FULL and 90-100 CRITICAL.',
    'Invalid sensor readings are stored as sensor-error events and never as full bins.',
    'Time-to-full values are statistical predictions from historical readings, not machine learning.',
  ],
};

export const fixtureHealth: Health = {
  status: 'ok',
  service: 'Smart Waste Management & Bin Level Detection System',
  version: '1.0.0',
  environment: 'development',
  timestamp: isoAt(0),
  database: { connected: true, error: null },
  mqtt: {
    enabled: true,
    connected: true,
    broker: 'localhost',
    port: 1883,
    client_id: 'smartwaste-backend',
    topics: ['smartwaste/bin/+/data', 'smartwaste/bin/+/alert'],
    last_connected_at: minutesAgo(10),
    last_disconnected_at: null,
    last_error: null,
    metrics: {
      messages_received: 42,
      readings_ingested: 38,
      duplicates_ignored: 2,
      validation_errors: 2,
    },
  },
  offline_monitor: {
    enabled: true,
    running: true,
    interval_seconds: 5,
    offline_after_seconds: 30,
    last_run_at: minutesAgo(0.2),
    last_marked_offline: 1,
  },
};

export function computeDataMode(bins: Bin[]): 'simulation' | 'hardware' | 'mixed' {
  const simulated = bins.filter((bin) => bin.is_simulated).length;
  if (simulated === 0 && bins.length > 0) return 'hardware';
  if (simulated === bins.length) return 'simulation';
  return 'mixed';
}

export function computeOverview(bins: Bin[] = fixtureBins, alerts: Alert[] = fixtureAlerts, readings: Reading[] = fixtureReadings, collections: CollectionRecord[] = fixtureCollections): Overview {
  const active = bins.filter((bin) => bin.active_status);
  const byStatus: Record<BinStatus, number> = {
    NORMAL: 0,
    MONITOR: 0,
    ALMOST_FULL: 0,
    CRITICAL: 0,
    OFFLINE: 0,
  };
  for (const bin of active) byStatus[bin.current_status] += 1;
  const withFill = active.filter((bin) => bin.current_fill_percentage !== null && bin.current_status !== 'OFFLINE');
  const average = withFill.length
    ? Math.round((withFill.reduce((sum, bin) => sum + (bin.current_fill_percentage ?? 0), 0) / withFill.length) * 100) / 100
    : null;
  const top = withFill.slice().sort((a, b) => (b.current_fill_percentage ?? 0) - (a.current_fill_percentage ?? 0))[0] ?? null;
  const simulated = active.filter((bin) => bin.is_simulated).length;
  return {
    total_bins: active.length,
    active_bins: active.length,
    simulated_bins: simulated,
    hardware_bins: active.length - simulated,
    by_status: byStatus,
    average_fill_percentage: average,
    highest_fill_bin: top
      ? {
          bin_id: top.bin_id,
          location: top.location,
          fill_percentage: top.current_fill_percentage as number,
          status: top.current_status,
        }
      : null,
    total_readings: readings.length,
    readings_last_24h: readings.length,
    active_alerts: alerts.filter((alert) => alert.resolved_at === null).length,
    unacknowledged_active_alerts: alerts.filter((alert) => alert.resolved_at === null && !alert.acknowledged).length,
    collections_last_7_days: collections.length,
    data_mode: computeDataMode(active),
    last_updated: isoAt(0),
  };
}

export function computeBinDetail(bin: Bin, readings: Reading[] = fixtureReadings, alerts: Alert[] = fixtureAlerts): BinDetail {
  const binReadings = readings
    .filter((reading) => reading.bin_id === bin.bin_id)
    .slice()
    .sort((a, b) => new Date(b.recorded_at).getTime() - new Date(a.recorded_at).getTime());
  const binAlerts = alerts
    .filter((alert) => alert.bin_id === bin.bin_id && alert.resolved_at === null)
    .slice()
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());
  return {
    ...bin,
    latest_reading: binReadings[0] ?? null,
    active_alerts: binAlerts,
    active_alert_count: binAlerts.length,
  };
}

export function computeBinList(bins: Bin[] = fixtureBins): BinListOut {
  return {
    items: bins,
    total: bins.length,
    simulated: bins.filter((bin) => bin.is_simulated).length,
    hardware: bins.filter((bin) => !bin.is_simulated).length,
  };
}

export function paginateReading(items: Reading[], page: number, pageSize: number): ReadingPage {
  const total = items.length;
  const pages = total === 0 ? 0 : Math.ceil(total / pageSize);
  return {
    items: items.slice((page - 1) * pageSize, page * pageSize),
    total,
    page,
    page_size: pageSize,
    pages,
  };
}

export function paginateAlerts(items: Alert[], page: number, pageSize: number, activeCount: number): AlertPage {
  const total = items.length;
  const pages = total === 0 ? 0 : Math.ceil(total / pageSize);
  return {
    items: items.slice((page - 1) * pageSize, page * pageSize),
    total,
    page,
    page_size: pageSize,
    pages,
    active_count: activeCount,
  };
}

export const fixtureTrends: FillTrends = {
  period_days: 7,
  bin_id: null,
  generated_at: isoAt(0),
  daily_trends: [2, 1, 0].map((daysAgo, index) => ({
    date: dayKey(daysAgo),
    average_fill_percentage: [42.5, 50.2, 58.7][index] as number,
    min_fill_percentage: [30, 35, 40][index] as number,
    max_fill_percentage: [50, 70, 94.2][index] as number,
    reading_count: [30, 34, 40][index] as number,
  })),
  bin_series: [
    {
      bin_id: 'BIN001',
      location: 'Central Market - North Gate',
      points: [
        { date: dayKey(2), average_fill_percentage: 50 },
        { date: dayKey(1), average_fill_percentage: 62 },
        { date: dayKey(0), average_fill_percentage: 94.2 },
      ],
    },
    {
      bin_id: 'BIN002',
      location: 'City Library - East Wing',
      points: [
        { date: dayKey(2), average_fill_percentage: 40 },
        { date: dayKey(1), average_fill_percentage: 55 },
        { date: dayKey(0), average_fill_percentage: 84.6 },
      ],
    },
    {
      bin_id: 'BIN003',
      location: 'Riverside Park - Pavilion',
      points: [{ date: dayKey(0), average_fill_percentage: 65 }],
    },
    {
      bin_id: 'BIN004',
      location: 'Metro Station - Concourse',
      points: [
        { date: dayKey(1), average_fill_percentage: 28 },
        { date: dayKey(0), average_fill_percentage: 32.5 },
      ],
    },
  ],
  daily_waste_generation: [
    { date: dayKey(2), estimated_waste_generated_pp: 0 },
    { date: dayKey(1), estimated_waste_generated_pp: 7.7 },
    { date: dayKey(0), estimated_waste_generated_pp: 8.5 },
  ],
  bin_comparison: [
    { bin_id: 'BIN001', location: 'Central Market - North Gate', average_fill_percentage: 88.1, latest_fill_percentage: 94.2, max_fill_percentage: 94.2, reading_count: 12, current_status: 'CRITICAL' },
    { bin_id: 'BIN002', location: 'City Library - East Wing', average_fill_percentage: 77.5, latest_fill_percentage: 84.6, max_fill_percentage: 84.6, reading_count: 10, current_status: 'ALMOST_FULL' },
    { bin_id: 'BIN003', location: 'Riverside Park - Pavilion', average_fill_percentage: 61.5, latest_fill_percentage: 65, max_fill_percentage: 65, reading_count: 9, current_status: 'MONITOR' },
    { bin_id: 'BIN004', location: 'Metro Station - Concourse', average_fill_percentage: 30.4, latest_fill_percentage: 32.5, max_fill_percentage: 32.5, reading_count: 8, current_status: 'NORMAL' },
    { bin_id: 'BIN005', location: 'Tech Park - Block C', average_fill_percentage: null, latest_fill_percentage: null, max_fill_percentage: null, reading_count: 0, current_status: 'OFFLINE' },
  ],
};

export const fixturePredictions: PredictionsResponse = {
  generated_at: isoAt(0),
  window_hours: 24,
  method: 'robust_linear_regression',
  methodology:
    'Estimated time-to-full = remaining capacity / fill rate. Fill rate is the robust linear-regression slope of valid fill readings in the lookback window, after the latest collection-style drop, with MAD-based residual outlier removal. Estimates are statistical predictions, not machine learning.',
  predictions: [
    {
      bin_id: 'BIN001',
      location: 'Central Market - North Gate',
      current_fill_percentage: 94.2,
      fill_rate_pp_per_hour: 4.2,
      remaining_capacity_percentage: 5.8,
      estimated_hours_to_full: 1.38,
      estimated_full_at: isoAt(1.38 * HOUR),
      readings_used: 6,
      confidence: 'high',
      state: 'PREDICTED',
      reason: null,
      is_prediction: true,
    },
    {
      bin_id: 'BIN002',
      location: 'City Library - East Wing',
      current_fill_percentage: 84.6,
      fill_rate_pp_per_hour: 5.2,
      remaining_capacity_percentage: 15.4,
      estimated_hours_to_full: 2.96,
      estimated_full_at: isoAt(2.96 * HOUR),
      readings_used: 5,
      confidence: 'medium',
      state: 'PREDICTED',
      reason: null,
      is_prediction: true,
    },
    {
      bin_id: 'BIN003',
      location: 'Riverside Park - Pavilion',
      current_fill_percentage: 65,
      fill_rate_pp_per_hour: -0.2,
      remaining_capacity_percentage: 35,
      estimated_hours_to_full: null,
      estimated_full_at: null,
      readings_used: 4,
      confidence: 'low',
      state: 'NOT_FILLING',
      reason: 'zero_or_negative_fill_rate',
      is_prediction: false,
    },
    {
      bin_id: 'BIN004',
      location: 'Metro Station - Concourse',
      current_fill_percentage: 32.5,
      fill_rate_pp_per_hour: 1.1,
      remaining_capacity_percentage: 67.5,
      estimated_hours_to_full: null,
      estimated_full_at: null,
      readings_used: 2,
      confidence: 'low',
      state: 'INSUFFICIENT_DATA',
      reason: 'insufficient_historical_data',
      is_prediction: false,
    },
    {
      bin_id: 'BIN005',
      location: 'Tech Park - Block C',
      current_fill_percentage: null,
      fill_rate_pp_per_hour: null,
      remaining_capacity_percentage: null,
      estimated_hours_to_full: null,
      estimated_full_at: null,
      readings_used: 0,
      confidence: 'none',
      state: 'NO_DATA',
      reason: 'no_valid_fill_reading',
      is_prediction: false,
    },
  ],
};

// ---------------------------------------------------------------- planning
export const fixtureVehicles: Vehicle[] = [
  {
    id: 1,
    vehicle_code: 'TRUCK-1',
    name: 'Compactor 12',
    capacity_kg: 8000,
    status: 'AVAILABLE',
    depot_latitude: 12.9716,
    depot_longitude: 77.5946,
    notes: null,
    created_at: isoAt(-10 * DAY),
    updated_at: isoAt(-DAY),
  },
  {
    id: 2,
    vehicle_code: 'TRUCK-2',
    name: 'Tipper 4',
    capacity_kg: 5000,
    status: 'MAINTENANCE',
    depot_latitude: null,
    depot_longitude: null,
    notes: null,
    created_at: isoAt(-9 * DAY),
    updated_at: isoAt(-DAY),
  },
];

export const fixtureCrews: Crew[] = [
  {
    id: 1,
    crew_code: 'CREW-1',
    name: 'North zone crew',
    lead_name: 'A. Kumar',
    active: true,
    notes: null,
    created_at: isoAt(-10 * DAY),
    updated_at: isoAt(-DAY),
  },
];

export const fixtureSchedules: CollectionSchedule[] = [
  {
    id: 1,
    name: 'Monday morning',
    day_of_week: 0,
    departure_time: '07:00:00',
    vehicle_id: 1,
    crew_id: 1,
    active: true,
    notes: null,
    created_at: isoAt(-5 * DAY),
    updated_at: isoAt(-DAY),
  },
];

export const fixtureRoutes: CollectionRouteDetail[] = [
  {
    id: 1,
    route_code: 'RT-00001',
    name: 'Morning route',
    scheduled_for: isoAt(3 * HOUR),
    status: 'PLANNED',
    schedule_id: null,
    vehicle_id: 1,
    vehicle_code: 'TRUCK-1',
    crew_id: 1,
    crew_name: 'North zone crew',
    stop_count: 2,
    pending_stops: 2,
    collected_stops: 0,
    skipped_stops: 0,
    total_distance_km: 3.2,
    estimated_duration_minutes: 25,
    optimization_method: 'nearest_neighbor_2opt',
    distance_method: 'haversine',
    notes: null,
    started_at: null,
    completed_at: null,
    created_at: isoAt(-2 * HOUR),
    stops: [
      {
        id: 1,
        sequence: 1,
        bin_id: 'BIN001',
        location: 'Central Market - North Gate',
        latitude: 12.9716,
        longitude: 77.5946,
        priority_score: 82,
        priority_band: 'URGENT',
        fill_at_planning: 92,
        current_fill_percentage: 92,
        current_status: 'CRITICAL',
        status: 'PENDING',
        leg_distance_km: 0,
        collected_at: null,
        skipped_reason: null,
        collection_record_id: null,
      },
      {
        id: 2,
        sequence: 2,
        bin_id: 'BIN002',
        location: 'City Library - East Wing',
        latitude: 12.975,
        longitude: 77.6,
        priority_score: 61,
        priority_band: 'HIGH',
        fill_at_planning: 64,
        current_fill_percentage: 64,
        current_status: 'MONITOR',
        status: 'PENDING',
        leg_distance_km: 1.2,
        collected_at: null,
        skipped_reason: null,
        collection_record_id: null,
      },
    ],
  },
];

// ----------------------------------------------------------------- auth
export const fixtureAdminUser: AuthUser = {
  id: 1,
  username: 'admin',
  role: 'ADMIN',
  full_name: 'Demo Administrator',
  is_active: true,
  last_login_at: isoAt(-HOUR),
  created_at: isoAt(-30 * DAY),
  updated_at: isoAt(-DAY),
};

export const fixtureOperatorUser: AuthUser = {
  ...fixtureAdminUser,
  id: 2,
  username: 'operator',
  role: 'OPERATOR',
  full_name: 'Demo Operator',
};

export const fixtureViewerUser: AuthUser = {
  ...fixtureAdminUser,
  id: 3,
  username: 'viewer',
  role: 'VIEWER',
  full_name: 'Demo Viewer',
};

export const fixtureAuthUsers: { user: AuthUser; password: string }[] = [
  { user: fixtureAdminUser, password: 'admin-password' },
  { user: fixtureOperatorUser, password: 'operator-password' },
  { user: fixtureViewerUser, password: 'viewer-password' },
];
