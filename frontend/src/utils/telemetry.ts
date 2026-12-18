/** Pure transforms for chart series and bin ordering. */

import type { Bin, BinSeries, FillTrends, Reading } from '../api/types';
import { SEVERITY_RANK } from './format';

export interface FillSeriesPoint {
  time: string;
  label: string;
  fill: number;
  rawDistance: number | null;
  filteredDistance: number | null;
}

/**
 * Convert readings (any order) into an ascending series of valid fill points.
 * Sensor-error readings have null fill and are skipped.
 */
export function buildFillSeries(readings: Reading[]): FillSeriesPoint[] {
  return readings
    .filter(
      (reading) =>
        reading.sensor_status === 'OK' &&
        reading.fill_percentage !== null &&
        Number.isFinite(reading.fill_percentage),
    )
    .slice()
    .sort((a, b) => new Date(a.recorded_at).getTime() - new Date(b.recorded_at).getTime())
    .map((reading) => ({
      time: reading.recorded_at,
      label: new Intl.DateTimeFormat('en-GB', {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false,
      }).format(new Date(reading.recorded_at)),
      fill: reading.fill_percentage as number,
      rawDistance: reading.raw_distance_cm,
      filteredDistance: reading.distance_cm,
    }));
}

export interface BinSeriesChartRow {
  date: string;
  [binId: string]: string | number | null;
}

/**
 * Pivot per-bin daily series into rows keyed by date for a multi-line chart.
 * Missing days for a bin become null so the line has a gap rather than zero.
 */
export function pivotBinSeries(
  series: BinSeries[],
): { rows: BinSeriesChartRow[]; binIds: string[] } {
  const dates = new Set<string>();
  const binIds = series.map((entry) => entry.bin_id);
  for (const entry of series) {
    for (const point of entry.points) dates.add(point.date);
  }
  const sortedDates = Array.from(dates).sort();
  const rows: BinSeriesChartRow[] = sortedDates.map((date) => {
    const row: BinSeriesChartRow = { date };
    for (const entry of series) {
      const point = entry.points.find((candidate) => candidate.date === date);
      row[entry.bin_id] = point ? point.average_fill_percentage : null;
    }
    return row;
  });
  return { rows, binIds };
}

export interface TrendChartPoint {
  date: string;
  average: number;
  minimum: number;
  maximum: number;
  count: number;
}

export function buildDailyTrendPoints(trends: FillTrends): TrendChartPoint[] {
  return trends.daily_trends.map((point) => ({
    date: point.date,
    average: point.average_fill_percentage,
    minimum: point.min_fill_percentage,
    maximum: point.max_fill_percentage,
    count: point.reading_count,
  }));
}

export function buildWastePoints(trends: FillTrends): { date: string; estimated: number }[] {
  return trends.daily_waste_generation.map((point) => ({
    date: point.date,
    estimated: point.estimated_waste_generated_pp,
  }));
}

/** Bins that need attention, most severe first, then highest fill first. */
export function binsNeedingAttention(bins: Bin[], limit = 5): Bin[] {
  return bins
    .filter(
      (bin) =>
        bin.current_status === 'CRITICAL' ||
        bin.current_status === 'ALMOST_FULL' ||
        bin.current_status === 'OFFLINE' ||
        (bin.active_alert_count > 0 && bin.current_status !== 'NORMAL'),
    )
    .slice()
    .sort((a, b) => {
      const severity = SEVERITY_RANK[a.current_status] - SEVERITY_RANK[b.current_status];
      if (severity !== 0) return severity;
      const fillDiff = (b.current_fill_percentage ?? -1) - (a.current_fill_percentage ?? -1);
      if (fillDiff !== 0) return fillDiff;
      return a.bin_id.localeCompare(b.bin_id);
    })
    .slice(0, limit);
}

export function filterBinsBySearch(bins: Bin[], search: string): Bin[] {
  const needle = search.trim().toLowerCase();
  if (!needle) return bins;
  return bins.filter(
    (bin) =>
      bin.bin_id.toLowerCase().includes(needle) || bin.location.toLowerCase().includes(needle),
  );
}
