import { describe, expect, it } from 'vitest';
import type { Bin, FillTrends, Reading } from '../api/types';
import {
  binsNeedingAttention,
  buildDailyTrendPoints,
  buildFillSeries,
  buildWastePoints,
  filterBinsBySearch,
  pivotBinSeries,
} from '../utils/telemetry';
import { fixtureBins, fixtureReadings, fixtureTrends, makeBin, makeReadingFor } from './fixtures';

function reading(overrides: Partial<Reading>): Reading {
  return {
    id: 1,
    bin_id: 'BIN001',
    distance_cm: 20,
    raw_distance_cm: 20,
    fill_percentage: 50,
    temperature: 25,
    humidity: 50,
    sensor_status: 'OK',
    status: 'MONITOR',
    recorded_at: '2026-12-17T10:00:00Z',
    received_at: '2026-12-17T10:00:01Z',
    ...overrides,
  };
}

describe('buildFillSeries', () => {
  it('keeps valid readings, sorts ascending by time and skips sensor errors', () => {
    const items: Reading[] = [
      reading({ id: 3, fill_percentage: 70, sensor_status: 'OK', recorded_at: '2026-12-17T12:00:00Z' }),
      reading({ id: 2, fill_percentage: null, sensor_status: 'ERROR', recorded_at: '2026-12-17T11:00:00Z' }),
      reading({ id: 4, fill_percentage: null, sensor_status: 'OUT_OF_RANGE', recorded_at: '2026-12-17T11:30:00Z' }),
      reading({ id: 1, fill_percentage: 40, sensor_status: 'OK', recorded_at: '2026-12-17T10:00:00Z' }),
    ];
    const series = buildFillSeries(items);
    expect(series.map((point) => point.fill)).toEqual([40, 70]);
    expect(new Date(series[0]!.time).getTime()).toBeLessThan(new Date(series[1]!.time).getTime());
    expect(series[0]!.label).toMatch(/\d{2}:\d{2}:\d{2}/);
    expect(series[0]!.filteredDistance).toBe(20);
  });

  it('returns an empty series for empty input', () => {
    expect(buildFillSeries([])).toEqual([]);
  });
});

describe('pivotBinSeries', () => {
  it('pivots per-bin points into date rows and leaves gaps as null', () => {
    const { rows, binIds } = pivotBinSeries(fixtureTrends.bin_series);
    expect(binIds).toEqual(['BIN001', 'BIN002', 'BIN003', 'BIN004']);
    expect(rows).toHaveLength(3);
    const latest = rows[2]!;
    expect(latest.BIN001).toBe(94.2);
    expect(latest.BIN002).toBe(84.6);
    expect(latest.BIN004).toBe(32.5);
    // BIN003 has a point only for the latest day.
    expect(rows[0]!.BIN003).toBeNull();
    // Dates are sorted ascending.
    expect(rows.map((row) => row.date)).toEqual(rows.map((row) => row.date).slice().sort());
  });

  it('handles empty series', () => {
    expect(pivotBinSeries([])).toEqual({ rows: [], binIds: [] });
  });
});

describe('trend point builders', () => {
  it('maps daily trend points and waste-generation points', () => {
    const trends = fixtureTrends as FillTrends;
    const daily = buildDailyTrendPoints(trends);
    expect(daily).toHaveLength(3);
    expect(daily[2]).toMatchObject({ average: 58.7, maximum: 94.2, minimum: 40, count: 40 });
    const waste = buildWastePoints(trends);
    expect(waste).toHaveLength(3);
    expect(waste[1]).toEqual({ date: fixtureTrends.daily_waste_generation[1]!.date, estimated: 7.7 });
  });
});

describe('bin ordering and filtering', () => {
  it('lists bins needing attention by severity, then fill, then id', () => {
    const bins: Bin[] = [
      makeBin('BIN010', { current_status: 'NORMAL', current_fill_percentage: 10 }),
      makeBin('BIN011', { current_status: 'MONITOR', current_fill_percentage: 60, active_alert_count: 1 }),
      makeBin('BIN012', { current_status: 'OFFLINE', current_fill_percentage: null }),
      makeBin('BIN013', { current_status: 'ALMOST_FULL', current_fill_percentage: 82 }),
      makeBin('BIN014', { current_status: 'CRITICAL', current_fill_percentage: 92 }),
      makeBin('BIN015', { current_status: 'CRITICAL', current_fill_percentage: 97 }),
    ];
    const result = binsNeedingAttention(bins, 4);
    expect(result.map((bin) => bin.bin_id)).toEqual(['BIN015', 'BIN014', 'BIN013', 'BIN011']);
    expect(binsNeedingAttention(bins, 10).map((bin) => bin.bin_id)).not.toContain('BIN010');
    expect(binsNeedingAttention(bins, 10).map((bin) => bin.bin_id)).toContain('BIN011');
  });

  it('excludes healthy normal bins without alerts', () => {
    expect(binsNeedingAttention(fixtureBins, 10).map((bin) => bin.bin_id)).toEqual([
      'BIN001',
      'BIN002',
      'BIN005',
    ]);
  });

  it('filters bins by id or location, case-insensitively', () => {
    expect(filterBinsBySearch(fixtureBins, 'bin001').map((bin) => bin.bin_id)).toEqual(['BIN001']);
    expect(filterBinsBySearch(fixtureBins, 'library').map((bin) => bin.bin_id)).toEqual(['BIN002']);
    expect(filterBinsBySearch(fixtureBins, '  ')).toHaveLength(5);
    expect(filterBinsBySearch(fixtureBins, 'nothing')).toEqual([]);
  });

  it('supports reading fixtures with custom values', () => {
    const custom = makeReadingFor(999, fixtureBins[0]!, 50, 5, { sensor_status: 'NO_ECHO' });
    expect(custom.sensor_status).toBe('NO_ECHO');
    expect(fixtureReadings.length).toBeGreaterThan(10);
  });
});
