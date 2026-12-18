/** Pure helpers that turn a planned route into map geometry. */

import type { CollectionRouteDetail } from '../api/types';

export interface RouteMapPoint {
  sequence: number;
  binId: string;
  latitude: number;
  longitude: number;
  status: string;
}

/** Ordered stop coordinates (sequence ascending), used for the route polyline. */
export function routeStopPoints(route: CollectionRouteDetail | null): RouteMapPoint[] {
  if (!route) return [];
  return route.stops
    .slice()
    .sort((a, b) => a.sequence - b.sequence)
    .map((stop) => ({
      sequence: stop.sequence,
      binId: stop.bin_id,
      latitude: stop.latitude,
      longitude: stop.longitude,
      status: stop.status,
    }));
}

/** Mean centre of the route stops, or null when the route has no stops. */
export function routeCenter(route: CollectionRouteDetail | null): [number, number] | null {
  const points = routeStopPoints(route);
  if (points.length === 0) return null;
  const latitude = points.reduce((sum, point) => sum + point.latitude, 0) / points.length;
  const longitude = points.reduce((sum, point) => sum + point.longitude, 0) / points.length;
  return [latitude, longitude];
}
