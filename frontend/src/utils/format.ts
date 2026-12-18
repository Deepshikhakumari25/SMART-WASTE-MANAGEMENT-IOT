/** Presentation helpers and domain label metadata. */

import type {
  AlertType,
  BinStatus,
  DataMode,
  PredictionState,
  SensorStatus,
} from '../api/types';

export const STATUS_ORDER: BinStatus[] = ['NORMAL', 'MONITOR', 'ALMOST_FULL', 'CRITICAL', 'OFFLINE'];

export interface StatusMeta {
  label: string;
  description: string;
  color: string;
}

export const STATUS_META: Record<BinStatus, StatusMeta> = {
  NORMAL: { label: 'Normal', description: '0–49% full', color: '#16a34a' },
  MONITOR: { label: 'Monitor', description: '50–79% full', color: '#ca8a04' },
  ALMOST_FULL: { label: 'Almost full', description: '80–89% full', color: '#ea580c' },
  CRITICAL: { label: 'Critical', description: '90–100% full', color: '#dc2626' },
  OFFLINE: { label: 'Offline', description: 'No recent telemetry', color: '#64748b' },
};

export const STATUS_COLORS: Record<BinStatus, string> = {
  NORMAL: STATUS_META.NORMAL.color,
  MONITOR: STATUS_META.MONITOR.color,
  ALMOST_FULL: STATUS_META.ALMOST_FULL.color,
  CRITICAL: STATUS_META.CRITICAL.color,
  OFFLINE: STATUS_META.OFFLINE.color,
};

export const SEVERITY_RANK: Record<BinStatus, number> = {
  CRITICAL: 0,
  ALMOST_FULL: 1,
  MONITOR: 2,
  OFFLINE: 3,
  NORMAL: 4,
};

export const ALERT_TYPE_META: Record<AlertType, { label: string; description: string }> = {
  MONITOR: { label: 'Monitor', description: 'Fill level reached 50%' },
  ALMOST_FULL: { label: 'Almost full', description: 'Fill level reached 80%' },
  CRITICAL: { label: 'Critical', description: 'Fill level reached 90%' },
  OFFLINE: { label: 'Offline', description: 'No telemetry received within the timeout' },
  SENSOR_ERROR: { label: 'Sensor error', description: 'The sensor reported an invalid measurement' },
};

export const ALERT_TYPES: AlertType[] = ['CRITICAL', 'ALMOST_FULL', 'MONITOR', 'OFFLINE', 'SENSOR_ERROR'];

export const SENSOR_STATUS_LABELS: Record<SensorStatus, string> = {
  OK: 'OK',
  ERROR: 'Error',
  NO_ECHO: 'No echo',
  OUT_OF_RANGE: 'Out of range',
  TIMEOUT: 'Timeout',
  NO_DATA: 'No data',
  UNKNOWN: 'Unknown',
};

export const PREDICTION_STATE_META: Record<PredictionState, { label: string; tone: string }> = {
  PREDICTED: { label: 'Predicted', tone: 'predicted' },
  ALREADY_FULL: { label: 'Already full', tone: 'critical' },
  NOT_FILLING: { label: 'Not filling', tone: 'muted' },
  INSUFFICIENT_DATA: { label: 'Insufficient data', tone: 'warning' },
  NO_DATA: { label: 'No data', tone: 'muted' },
};

export const PREDICTION_REASON_LABELS: Record<string, string> = {
  insufficient_historical_data: 'Needs at least 3 valid readings',
  insufficient_time_span: 'Readings span less than 15 minutes',
  no_valid_fill_reading: 'No valid fill reading in the window',
  bin_is_full: 'Bin is at 100% capacity',
  zero_or_negative_fill_rate: 'Fill rate is zero or decreasing',
};

export const DATA_MODE_META: Record<DataMode, { label: string; description: string }> = {
  simulation: {
    label: 'Simulated data',
    description: 'All registered bins are simulator-fed demonstration bins.',
  },
  hardware: {
    label: 'Hardware data',
    description: 'All registered bins are physical ESP32 + HC-SR04 devices.',
  },
  mixed: {
    label: 'Mixed data',
    description: 'Both simulated and physical hardware bins are registered.',
  },
};

export const CONFIDENCE_LABELS: Record<string, string> = {
  high: 'High',
  medium: 'Medium',
  low: 'Low',
  none: 'None',
};

export const CHART_PALETTE = [
  '#0f766e',
  '#2563eb',
  '#d97706',
  '#dc2626',
  '#7c3aed',
  '#0891b2',
  '#65a30d',
  '#db2777',
];

export function formatPercent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return `${value.toFixed(digits)}%`;
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return value.toLocaleString('en-US');
}

export function formatRate(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return `${value.toFixed(2)} pp/h`;
}

function toDate(value: string | Date | null | undefined): Date | null {
  if (!value) return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDateTime(value: string | Date | null | undefined): string {
  const date = toDate(value);
  if (!date) return '—';
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date);
}

export function formatTime(value: string | Date | null | undefined): string {
  const date = toDate(value);
  if (!date) return '—';
  return new Intl.DateTimeFormat('en-GB', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date);
}

export function formatShortDate(value: string | Date | null | undefined): string {
  const date = toDate(value);
  if (!date) return '—';
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short' }).format(date);
}

/** ISO date (YYYY-MM-DD) or datetime string -> short local date label. */
export function formatDayLabel(value: string): string {
  // Backend daily buckets are UTC dates; parse at noon UTC to avoid day shifts.
  const date = toDate(value.length === 10 ? `${value}T12:00:00Z` : value);
  if (!date) return value;
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short' }).format(date);
}

export function formatRelativeTime(
  value: string | Date | null | undefined,
  now: Date = new Date(),
): string {
  const date = toDate(value);
  if (!date) return 'Never';
  const seconds = Math.round((now.getTime() - date.getTime()) / 1000);
  if (seconds < 0) {
    const ahead = Math.abs(seconds);
    if (ahead < 60) return 'just now';
    if (ahead < 3600) return `in ${Math.round(ahead / 60)}m`;
    if (ahead < 86400) return `in ${Math.round(ahead / 3600)}h`;
    return `in ${Math.round(ahead / 86400)}d`;
  }
  if (seconds < 10) return 'just now';
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

export function formatDuration(hours: number | null | undefined): string {
  if (hours === null || hours === undefined || Number.isNaN(hours)) return '—';
  if (hours <= 0) return '0 min';
  if (hours < 1) return `${Math.round(hours * 60)} min`;
  if (hours < 48) return `${hours.toFixed(1)} h`;
  return `${(hours / 24).toFixed(1)} days`;
}

export function formatMinutes(seconds: number): string {
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

export function humanizeReason(reason: string | null | undefined): string {
  if (!reason) return '—';
  return PREDICTION_REASON_LABELS[reason] ?? reason.replace(/_/g, ' ');
}

export function sourceLabel(isSimulated: boolean): string {
  return isSimulated ? 'Simulated' : 'Hardware';
}

export function clampFill(value: number | null | undefined): number {
  if (value === null || value === undefined || Number.isNaN(value)) return 0;
  return Math.min(100, Math.max(0, value));
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : plural}`;
}
