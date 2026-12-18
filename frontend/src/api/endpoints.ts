/** Typed API endpoint helpers used by pages and hooks. */

import { apiDelete, apiGet, apiPatch, apiPost } from './client';
import type {
  Alert,
  AlertPage,
  AlertStatusFilter,
  AlertType,
  AppConfig,
  AuthTokenResponse,
  AuthUser,
  Bin,
  BinCreatePayload,
  BinDetail,
  BinListOut,
  BinStatus,
  BinUpdatePayload,
  CollectionCreatePayload,
  CollectionRecord,
  CollectionRoute,
  CollectionRouteDetail,
  CollectionSchedule,
  Crew,
  CrewCreatePayload,
  CrewUpdatePayload,
  FillTrends,
  Health,
  LoginPayload,
  Overview,
  PredictionsResponse,
  ReadingPage,
  RegisterPayload,
  RouteCreatePayload,
  RouteStop,
  RouteUpdatePayload,
  ScheduleCreatePayload,
  ScheduleUpdatePayload,
  SensorStatus,
  StopCollectPayload,
  Vehicle,
  VehicleCreatePayload,
  VehicleStatus,
  VehicleUpdatePayload,
} from './types';

export function getHealth(signal?: AbortSignal): Promise<Health> {
  return apiGet<Health>('/health', undefined, signal);
}

export function getConfig(signal?: AbortSignal): Promise<AppConfig> {
  return apiGet<AppConfig>('/config', undefined, signal);
}

export function getOverview(signal?: AbortSignal): Promise<Overview> {
  return apiGet<Overview>('/analytics/overview', undefined, signal);
}

export interface BinQuery {
  status?: BinStatus | '';
  simulated?: boolean;
  include_inactive?: boolean;
  search?: string;
}

export function listBins(params?: BinQuery, signal?: AbortSignal): Promise<BinListOut> {
  return apiGet<BinListOut>(
    '/bins',
    {
      status: params?.status || undefined,
      simulated: params?.simulated,
      include_inactive: params?.include_inactive ? true : undefined,
      search: params?.search?.trim() || undefined,
    },
    signal,
  );
}

export function getBin(binId: string, signal?: AbortSignal): Promise<BinDetail> {
  return apiGet<BinDetail>(`/bins/${encodeURIComponent(binId)}`, undefined, signal);
}

export function createBin(payload: BinCreatePayload): Promise<Bin> {
  return apiPost<Bin>('/bins', payload);
}

export function updateBin(binId: string, payload: BinUpdatePayload): Promise<Bin> {
  return apiPatch<Bin>(`/bins/${encodeURIComponent(binId)}`, payload);
}

export function deleteBin(binId: string): Promise<void> {
  return apiDelete(`/bins/${encodeURIComponent(binId)}`);
}

export interface ReadingsQuery {
  bin_id?: string;
  sensor_status?: SensorStatus | '';
  valid_only?: boolean;
  from?: string;
  to?: string;
  page?: number;
  page_size?: number;
}

export function listReadings(params?: ReadingsQuery, signal?: AbortSignal): Promise<ReadingPage> {
  return apiGet<ReadingPage>(
    '/readings',
    {
      bin_id: params?.bin_id || undefined,
      sensor_status: params?.sensor_status || undefined,
      valid_only: params?.valid_only ? true : undefined,
      from: params?.from,
      to: params?.to,
      page: params?.page,
      page_size: params?.page_size,
    },
    signal,
  );
}

export interface AlertsQuery {
  bin_id?: string;
  status?: AlertStatusFilter;
  acknowledged?: boolean;
  alert_type?: AlertType | '';
  page?: number;
  page_size?: number;
}

export function listAlerts(params?: AlertsQuery, signal?: AbortSignal): Promise<AlertPage> {
  return apiGet<AlertPage>(
    '/alerts',
    {
      bin_id: params?.bin_id || undefined,
      status: params?.status,
      acknowledged: params?.acknowledged,
      alert_type: params?.alert_type || undefined,
      page: params?.page,
      page_size: params?.page_size,
    },
    signal,
  );
}

export function acknowledgeAlert(alertId: number): Promise<Alert> {
  return apiPost<Alert>(`/alerts/${alertId}/acknowledge`);
}

export function listCollections(
  binId: string,
  limit = 20,
  signal?: AbortSignal,
): Promise<CollectionRecord[]> {
  return apiGet<CollectionRecord[]>(`/bins/${encodeURIComponent(binId)}/collections`, { limit }, signal);
}

export function createCollection(
  binId: string,
  payload: CollectionCreatePayload,
): Promise<CollectionRecord> {
  return apiPost<CollectionRecord>(`/bins/${encodeURIComponent(binId)}/collections`, payload);
}

export interface TrendsQuery {
  days?: number;
  bin_id?: string;
}

export function getFillTrends(params?: TrendsQuery, signal?: AbortSignal): Promise<FillTrends> {
  return apiGet<FillTrends>(
    '/analytics/fill-trends',
    { days: params?.days, bin_id: params?.bin_id || undefined },
    signal,
  );
}

export interface PredictionsQuery {
  window_hours?: number;
  bin_id?: string;
}

export function getPredictions(
  params?: PredictionsQuery,
  signal?: AbortSignal,
): Promise<PredictionsResponse> {
  return apiGet<PredictionsResponse>(
    '/analytics/predictions',
    { window_hours: params?.window_hours, bin_id: params?.bin_id || undefined },
    signal,
  );
}

// ---------------------------------------------------------------- planning
export function listVehicles(
  vehicleStatus?: VehicleStatus,
  signal?: AbortSignal,
): Promise<Vehicle[]> {
  return apiGet<Vehicle[]>('/vehicles', { status: vehicleStatus }, signal);
}

export function createVehicle(payload: VehicleCreatePayload): Promise<Vehicle> {
  return apiPost<Vehicle>('/vehicles', payload);
}

export function updateVehicle(id: number, payload: VehicleUpdatePayload): Promise<Vehicle> {
  return apiPatch<Vehicle>(`/vehicles/${id}`, payload);
}

export function listCrews(active?: boolean, signal?: AbortSignal): Promise<Crew[]> {
  return apiGet<Crew[]>('/crews', { active }, signal);
}

export function createCrew(payload: CrewCreatePayload): Promise<Crew> {
  return apiPost<Crew>('/crews', payload);
}

export function updateCrew(id: number, payload: CrewUpdatePayload): Promise<Crew> {
  return apiPatch<Crew>(`/crews/${id}`, payload);
}

export function listSchedules(active?: boolean, signal?: AbortSignal): Promise<CollectionSchedule[]> {
  return apiGet<CollectionSchedule[]>('/collection-schedules', { active }, signal);
}

export function createSchedule(payload: ScheduleCreatePayload): Promise<CollectionSchedule> {
  return apiPost<CollectionSchedule>('/collection-schedules', payload);
}

export function updateSchedule(
  id: number,
  payload: ScheduleUpdatePayload,
): Promise<CollectionSchedule> {
  return apiPatch<CollectionSchedule>(`/collection-schedules/${id}`, payload);
}

export function createRouteFromSchedule(id: number): Promise<CollectionRouteDetail> {
  return apiPost<CollectionRouteDetail>(`/collection-schedules/${id}/routes`);
}

export function listRoutes(signal?: AbortSignal): Promise<CollectionRoute[]> {
  return apiGet<CollectionRoute[]>('/collection-routes', undefined, signal);
}

export function getRoute(id: number, signal?: AbortSignal): Promise<CollectionRouteDetail> {
  return apiGet<CollectionRouteDetail>(`/collection-routes/${id}`, undefined, signal);
}

export function createRoute(payload: RouteCreatePayload): Promise<CollectionRouteDetail> {
  return apiPost<CollectionRouteDetail>('/collection-routes', payload);
}

export function updateRoute(id: number, payload: RouteUpdatePayload): Promise<CollectionRouteDetail> {
  return apiPatch<CollectionRouteDetail>(`/collection-routes/${id}`, payload);
}

export function collectStop(
  routeId: number,
  stopId: number,
  payload: StopCollectPayload = {},
): Promise<RouteStop> {
  return apiPost<RouteStop>(`/collection-routes/${routeId}/stops/${stopId}/collect`, payload);
}

export function skipStop(routeId: number, stopId: number, reason: string): Promise<RouteStop> {
  return apiPost<RouteStop>(`/collection-routes/${routeId}/stops/${stopId}/skip`, { reason });
}

// ------------------------------------------------------------------- auth
export function login(payload: LoginPayload): Promise<AuthTokenResponse> {
  return apiPost<AuthTokenResponse>('/auth/login', payload);
}

export function register(payload: RegisterPayload): Promise<AuthUser> {
  return apiPost<AuthUser>('/auth/register', payload);
}

export function getMe(signal?: AbortSignal): Promise<AuthUser> {
  return apiGet<AuthUser>('/auth/me', undefined, signal);
}

export function logout(refreshToken: string): Promise<void> {
  return apiPost<void>('/auth/logout', { refresh_token: refreshToken });
}
