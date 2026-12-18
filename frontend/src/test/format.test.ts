import { describe, expect, it } from 'vitest';
import {
  ALERT_TYPE_META,
  ALERT_TYPES,
  CONFIDENCE_LABELS,
  DATA_MODE_META,
  PREDICTION_STATE_META,
  SENSOR_STATUS_LABELS,
  STATUS_META,
  STATUS_ORDER,
  clampFill,
  formatDateTime,
  formatDayLabel,
  formatDuration,
  formatMinutes,
  formatNumber,
  formatPercent,
  formatRate,
  formatRelativeTime,
  formatTime,
  humanizeReason,
  pluralize,
  sourceLabel,
} from '../utils/format';

describe('number and percentage formatting', () => {
  it('formats percentages, numbers and rates with safe fallbacks', () => {
    expect(formatPercent(94.23, 1)).toBe('94.2%');
    expect(formatPercent(0)).toBe('0%');
    expect(formatPercent(null)).toBe('—');
    expect(formatPercent(undefined)).toBe('—');
    expect(formatPercent(Number.NaN)).toBe('—');
    expect(formatNumber(1234567)).toBe('1,234,567');
    expect(formatNumber(null)).toBe('—');
    expect(formatRate(4.2)).toBe('4.20 pp/h');
    expect(formatRate(null)).toBe('—');
  });

  it('clamps fill values to the 0-100 range', () => {
    expect(clampFill(120)).toBe(100);
    expect(clampFill(-5)).toBe(0);
    expect(clampFill(54.5)).toBe(54.5);
    expect(clampFill(null)).toBe(0);
  });

  it('formats durations and intervals', () => {
    expect(formatDuration(0.5)).toBe('30 min');
    expect(formatDuration(1.38)).toBe('1.4 h');
    expect(formatDuration(30)).toBe('30.0 h');
    expect(formatDuration(60)).toBe('2.5 days');
    expect(formatDuration(0)).toBe('0 min');
    expect(formatDuration(null)).toBe('—');
    expect(formatMinutes(30)).toBe('30 s');
    expect(formatMinutes(60)).toBe('1 min');
    expect(formatMinutes(300)).toBe('5 min');
  });

  it('pluralizes correctly', () => {
    expect(pluralize(1, 'bin')).toBe('1 bin');
    expect(pluralize(2, 'bin')).toBe('2 bins');
    expect(pluralize(0, 'reading')).toBe('0 readings');
  });
});

describe('date and time formatting', () => {
  const fixedNow = new Date('2026-12-17T12:00:00Z');

  it('formats relative times across ranges', () => {
    expect(formatRelativeTime('2026-12-17T11:59:55Z', fixedNow)).toBe('just now');
    expect(formatRelativeTime('2026-12-17T11:59:30Z', fixedNow)).toBe('30s ago');
    expect(formatRelativeTime('2026-12-17T11:55:00Z', fixedNow)).toBe('5m ago');
    expect(formatRelativeTime('2026-12-17T09:00:00Z', fixedNow)).toBe('3h ago');
    expect(formatRelativeTime('2026-12-15T12:00:00Z', fixedNow)).toBe('2d ago');
    expect(formatRelativeTime('2026-12-17T12:10:00Z', fixedNow)).toBe('in 10m');
    expect(formatRelativeTime('2026-12-17T15:00:00Z', fixedNow)).toBe('in 3h');
    expect(formatRelativeTime('2026-12-18T12:00:00Z', fixedNow)).toBe('in 1d');
    expect(formatRelativeTime(null, fixedNow)).toBe('Never');
    expect(formatRelativeTime('not-a-date', fixedNow)).toBe('Never');
  });

  it('formats absolute date/time labels and handles invalid input', () => {
    expect(formatDateTime('2026-12-17T12:34:56Z')).toMatch(/17 Dec 2026/);
    expect(formatDateTime('2026-12-17T12:34:56Z')).toMatch(/\d{2}:\d{2}/);
    expect(formatTime('2026-12-17T12:34:56Z')).toMatch(/\d{2}:\d{2}:\d{2}/);
    expect(formatDateTime(null)).toBe('—');
    expect(formatTime(undefined)).toBe('—');
    expect(formatDayLabel('2026-12-17')).toBe('17 Dec');
    expect(formatDayLabel('garbage')).toBe('garbage');
  });
});

describe('domain labels', () => {
  it('covers every status, alert type, sensor status and prediction state', () => {
    expect(STATUS_ORDER).toEqual(['NORMAL', 'MONITOR', 'ALMOST_FULL', 'CRITICAL', 'OFFLINE']);
    for (const status of STATUS_ORDER) {
      expect(STATUS_META[status].label.length).toBeGreaterThan(0);
      expect(STATUS_META[status].color).toMatch(/^#/);
    }
    for (const type of ALERT_TYPES) {
      expect(ALERT_TYPE_META[type].label.length).toBeGreaterThan(0);
    }
    expect(Object.keys(SENSOR_STATUS_LABELS)).toEqual(
      expect.arrayContaining(['OK', 'ERROR', 'NO_ECHO', 'OUT_OF_RANGE', 'TIMEOUT', 'NO_DATA', 'UNKNOWN']),
    );
    expect(Object.keys(PREDICTION_STATE_META)).toEqual(
      expect.arrayContaining(['PREDICTED', 'ALREADY_FULL', 'NOT_FILLING', 'INSUFFICIENT_DATA', 'NO_DATA']),
    );
    expect(DATA_MODE_META.simulation.label).toBe('Simulated data');
    expect(DATA_MODE_META.mixed.label).toBe('Mixed data');
    expect(CONFIDENCE_LABELS.high).toBe('High');
  });

  it('maps prediction reasons and data sources to human labels', () => {
    expect(humanizeReason('insufficient_historical_data')).toContain('3 valid readings');
    expect(humanizeReason('zero_or_negative_fill_rate')).toContain('zero or decreasing');
    expect(humanizeReason('some_new_reason')).toBe('some new reason');
    expect(humanizeReason(null)).toBe('—');
    expect(sourceLabel(true)).toBe('Simulated');
    expect(sourceLabel(false)).toBe('Hardware');
  });
});
