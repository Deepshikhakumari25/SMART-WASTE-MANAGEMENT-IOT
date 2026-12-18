import { describe, expect, it } from 'vitest';
import { routeCenter, routeStopPoints } from '../utils/routeMap';
import { fixtureRoutes } from './fixtures';

describe('route map helpers', () => {
  it('returns no geometry for a missing route', () => {
    expect(routeStopPoints(null)).toEqual([]);
    expect(routeCenter(null)).toBeNull();
  });

  it('maps stops in sequence order', () => {
    const route = fixtureRoutes[0]!;
    const shuffled = { ...route, stops: route.stops.slice().reverse() };
    const points = routeStopPoints(shuffled);
    expect(points.map((point) => point.sequence)).toEqual([1, 2]);
    expect(points.map((point) => point.binId)).toEqual(['BIN001', 'BIN002']);
    expect(points[0]).toMatchObject({ latitude: 12.9716, longitude: 77.5946 });
  });

  it('computes the mean centre of the stops', () => {
    const center = routeCenter(fixtureRoutes[0]!);
    expect(center).not.toBeNull();
    expect(center![0]).toBeCloseTo((12.9716 + 12.975) / 2, 6);
    expect(center![1]).toBeCloseTo((77.5946 + 77.6) / 2, 6);
  });

  it('returns null centre when a route has no stops', () => {
    const empty = { ...fixtureRoutes[0]!, stops: [] };
    expect(routeStopPoints(empty)).toEqual([]);
    expect(routeCenter(empty)).toBeNull();
  });
});
