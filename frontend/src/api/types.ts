/** TypeScript mirror of the FastAPI response schemas. */

export type BinStatus = 'NORMAL' | 'MONITOR' | 'ALMOST_FULL' | 'CRITICAL' | 'OFFLINE';

export type SensorStatus =
  | 'OK'
  | 'ERROR'
  | 'NO_ECHO'
  | 'OUT_OF_RANGE'
  | 'TIMEOUT'
  | 'NO_DATA'
  | 'UNKNOWN';

export type AlertType = 'MONITOR' | 'ALMOST_FULL' | 'CRITICAL' | 'OFFLINE' | 'SENSOR_ERROR';

export type AlertStatusFilter = 'active' | 'resolved' | 'all';

export type DataMode = 'simulation' | 'hardware' | 'mixed';

export type PredictionState =
  | 'PREDICTED'
  | 'INSUFFICIENT_DATA'
  | 'NOT_FILLING'
  | 'ALREADY_FULL'
  | 'NO_DATA';

export interface Bin {
  id: number;
  bin_id: string;
  location: string;
  latitude: number;
  longitude: number;
  installation_date: string;
  active_status: boolean;
  bin_depth_cm: number;
  sensor_min_cm: number;
  sensor_max_cm: number;
  is_simulated: boolean;
  current_fill_percentage: number | null;
  current_status: BinStatus;
  current_sensor_status: SensorStatus;
  last_threshold_status: BinStatus | null;
  last_distance_cm: number | null;
  last_seen_at: string | null;
  last_reading_at: string | null;
  created_at: string;
  updated_at: string;
  active_alert_count: number;
}

export interface Reading {
  id: number;
  bin_id: string;
  distance_cm: number | null;
  raw_distance_cm: number | null;
  fill_percentage: number | null;
  temperature: number | null;
  humidity: number | null;
  sensor_status: SensorStatus;
  status: BinStatus;
  recorded_at: string;
  received_at: string;
}

export interface Alert {
  id: number;
  bin_id: string;
  alert_type: AlertType;
  fill_percentage: number | null;
  message: string;
  acknowledged: boolean;
  acknowledged_at: string | null;
  resolved_at: string | null;
  created_at: string;
  is_active: boolean;
}

export interface AlertPage {
  items: Alert[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
  active_count: number;
}

export interface BinDetail extends Bin {
  latest_reading: Reading | null;
  active_alerts: Alert[];
}

export interface BinListOut {
  items: Bin[];
  total: number;
  simulated: number;
  hardware: number;
}

export interface BinCreatePayload {
  bin_id: string;
  location: string;
  latitude: number;
  longitude: number;
  installation_date?: string;
  active_status?: boolean;
  bin_depth_cm: number;
  sensor_min_cm?: number;
  sensor_max_cm?: number;
  is_simulated?: boolean;
}

/** Partial update; `bin_id` is immutable and not accepted by the API. */
export interface BinUpdatePayload {
  location?: string;
  latitude?: number;
  longitude?: number;
  installation_date?: string;
  active_status?: boolean;
  bin_depth_cm?: number;
  sensor_min_cm?: number;
  sensor_max_cm?: number;
}

export interface ReadingPage {
  items: Reading[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface CollectionRecord {
  id: number;
  bin_id: string;
  collected_at: string;
  fill_before_percentage: number | null;
  fill_after_percentage: number | null;
  collected_by: string | null;
  notes: string | null;
  source: string;
  created_at: string;
}

export interface CollectionCreatePayload {
  collected_at?: string;
  fill_before_percentage?: number;
  fill_after_percentage?: number;
  collected_by?: string;
  notes?: string;
}

// ---------------------------------------------------------------- planning
export type VehicleStatus = 'AVAILABLE' | 'IN_USE' | 'MAINTENANCE';
export type RouteStatus = 'PLANNED' | 'IN_PROGRESS' | 'COMPLETED' | 'CANCELLED';
export type StopStatus = 'PENDING' | 'COLLECTED' | 'SKIPPED';
export type PriorityBand = 'URGENT' | 'HIGH' | 'MEDIUM' | 'LOW';

export interface Vehicle {
  id: number;
  vehicle_code: string;
  name: string;
  capacity_kg: number | null;
  status: VehicleStatus;
  depot_latitude: number | null;
  depot_longitude: number | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface VehicleCreatePayload {
  vehicle_code: string;
  name: string;
  capacity_kg?: number;
  status?: VehicleStatus;
  depot_latitude?: number;
  depot_longitude?: number;
  notes?: string;
}

export interface VehicleUpdatePayload {
  name?: string;
  capacity_kg?: number | null;
  status?: VehicleStatus;
  depot_latitude?: number | null;
  depot_longitude?: number | null;
  notes?: string | null;
}

export interface Crew {
  id: number;
  crew_code: string;
  name: string;
  lead_name: string | null;
  active: boolean;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface CrewCreatePayload {
  crew_code: string;
  name: string;
  lead_name?: string;
  active?: boolean;
  notes?: string;
}

export interface CrewUpdatePayload {
  name?: string;
  lead_name?: string | null;
  active?: boolean;
  notes?: string | null;
}

export interface CollectionSchedule {
  id: number;
  name: string;
  day_of_week: number;
  departure_time: string;
  vehicle_id: number | null;
  crew_id: number | null;
  active: boolean;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleCreatePayload {
  name: string;
  day_of_week: number;
  departure_time: string;
  vehicle_id?: number | null;
  crew_id?: number | null;
  active?: boolean;
  notes?: string;
}

export interface ScheduleUpdatePayload {
  name?: string;
  day_of_week?: number;
  departure_time?: string;
  vehicle_id?: number | null;
  crew_id?: number | null;
  active?: boolean;
  notes?: string | null;
}

export interface RouteStop {
  id: number;
  sequence: number;
  bin_id: string;
  location: string;
  latitude: number;
  longitude: number;
  priority_score: number;
  priority_band: PriorityBand;
  fill_at_planning: number | null;
  current_fill_percentage: number | null;
  current_status: BinStatus;
  status: StopStatus;
  leg_distance_km: number | null;
  collected_at: string | null;
  skipped_reason: string | null;
  collection_record_id: number | null;
}

export interface CollectionRoute {
  id: number;
  route_code: string;
  name: string;
  scheduled_for: string | null;
  status: RouteStatus;
  schedule_id: number | null;
  vehicle_id: number | null;
  vehicle_code: string | null;
  crew_id: number | null;
  crew_name: string | null;
  stop_count: number;
  pending_stops: number;
  collected_stops: number;
  skipped_stops: number;
  total_distance_km: number | null;
  estimated_duration_minutes: number | null;
  optimization_method: string;
  distance_method: string;
  notes: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface CollectionRouteDetail extends CollectionRoute {
  stops: RouteStop[];
}

export interface RouteCreatePayload {
  name: string;
  scheduled_for?: string;
  vehicle_id?: number | null;
  crew_id?: number | null;
  bin_ids?: string[];
  optimize?: boolean;
  start_latitude?: number;
  start_longitude?: number;
  notes?: string;
}

export interface RouteUpdatePayload {
  name?: string;
  scheduled_for?: string | null;
  vehicle_id?: number | null;
  crew_id?: number | null;
  status?: RouteStatus;
  notes?: string | null;
}

export interface StopCollectPayload {
  collected_at?: string;
  collected_by?: string;
  notes?: string;
  fill_after_percentage?: number;
}


export interface HighestFillBin {
  bin_id: string;
  location: string;
  fill_percentage: number;
  status: BinStatus;
}

export interface Overview {
  total_bins: number;
  active_bins: number;
  simulated_bins: number;
  hardware_bins: number;
  by_status: Record<BinStatus, number>;
  average_fill_percentage: number | null;
  highest_fill_bin: HighestFillBin | null;
  total_readings: number;
  readings_last_24h: number;
  active_alerts: number;
  unacknowledged_active_alerts: number;
  collections_last_7_days: number;
  data_mode: DataMode;
  last_updated: string;
}

export interface DailyTrendPoint {
  date: string;
  average_fill_percentage: number;
  min_fill_percentage: number;
  max_fill_percentage: number;
  reading_count: number;
}

export interface BinSeriesPoint {
  date: string;
  average_fill_percentage: number;
}

export interface BinSeries {
  bin_id: string;
  location: string;
  points: BinSeriesPoint[];
}

export interface WasteGenerationPoint {
  date: string;
  estimated_waste_generated_pp: number;
}

export interface BinComparisonRow {
  bin_id: string;
  location: string;
  average_fill_percentage: number | null;
  latest_fill_percentage: number | null;
  max_fill_percentage: number | null;
  reading_count: number;
  current_status: BinStatus;
}

export interface FillTrends {
  period_days: number;
  bin_id: string | null;
  generated_at: string;
  daily_trends: DailyTrendPoint[];
  bin_series: BinSeries[];
  daily_waste_generation: WasteGenerationPoint[];
  bin_comparison: BinComparisonRow[];
}

export interface Prediction {
  bin_id: string;
  location: string;
  current_fill_percentage: number | null;
  fill_rate_pp_per_hour: number | null;
  remaining_capacity_percentage: number | null;
  estimated_hours_to_full: number | null;
  estimated_full_at: string | null;
  readings_used: number;
  confidence: string;
  state: PredictionState;
  reason: string | null;
  is_prediction: boolean;
}

export interface PredictionsResponse {
  generated_at: string;
  window_hours: number;
  method: string;
  methodology: string;
  predictions: Prediction[];
}

export interface DatabaseHealth {
  connected: boolean;
  error: string | null;
}

export interface MqttHealth {
  enabled: boolean;
  connected: boolean;
  broker: string;
  port: number;
  client_id: string;
  topics: string[];
  last_connected_at: string | null;
  last_disconnected_at: string | null;
  last_error: string | null;
  metrics: Record<string, number>;
}

export interface OfflineMonitorHealth {
  enabled: boolean;
  running: boolean;
  interval_seconds: number;
  offline_after_seconds: number;
  last_run_at: string | null;
  last_marked_offline: number;
}

export interface Health {
  status: string;
  service: string;
  version: string;
  environment: string;
  timestamp: string;
  database: DatabaseHealth;
  mqtt: MqttHealth;
  offline_monitor: OfflineMonitorHealth;
}

export interface StatusThreshold {
  status: BinStatus;
  min_fill: number;
  max_fill: number;
  label: string;
}

export interface AppConfig {
  app_name: string;
  version: string;
  environment: string;
  data_mode: DataMode;
  status_thresholds: StatusThreshold[];
  offline_after_seconds: number;
  sensor_median_window: number;
  collection_drop_threshold_percentage: number;
  mqtt_topics: Record<string, string>;
  realtime_transport: string;
  notes: string[];
}

// ---------------------------------------------------------------- auth
export type UserRole = 'ADMIN' | 'OPERATOR' | 'VIEWER';

export interface AuthUser {
  id: number;
  username: string;
  role: UserRole;
  full_name: string | null;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface LoginPayload {
  username: string;
  password: string;
}

export interface RegisterPayload {
  username: string;
  password: string;
  full_name?: string;
}

export interface AuthTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: AuthUser;
}
