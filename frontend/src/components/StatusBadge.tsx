import type { AlertType, BinStatus, SensorStatus } from '../api/types';
import { ALERT_TYPE_META, SENSOR_STATUS_LABELS, STATUS_META } from '../utils/format';

interface StatusBadgeProps {
  status: BinStatus;
  /** Hide the text for compact layouts; the label remains available to assistive tech. */
  compact?: boolean;
  title?: string;
}

export function StatusBadge({ status, compact = false, title }: StatusBadgeProps) {
  const meta = STATUS_META[status];
  return (
    <span
      className={`status-badge status-${status.toLowerCase()}${compact ? ' status-badge-compact' : ''}`}
      title={title ?? `${meta.label} — ${meta.description}`}
    >
      <span className="status-dot" aria-hidden="true" />
      <span className={compact ? 'sr-only' : undefined}>{meta.label}</span>
    </span>
  );
}

const ALERT_TONE: Record<AlertType, string> = {
  CRITICAL: 'critical',
  ALMOST_FULL: 'almost_full',
  MONITOR: 'monitor',
  OFFLINE: 'offline',
  SENSOR_ERROR: 'sensor_error',
};

interface AlertTypeBadgeProps {
  type: AlertType;
}

export function AlertTypeBadge({ type }: AlertTypeBadgeProps) {
  const meta = ALERT_TYPE_META[type];
  return (
    <span
      className={`status-badge alert-badge-${ALERT_TONE[type]}`}
      title={meta.description}
    >
      <span className="status-dot" aria-hidden="true" />
      {meta.label}
    </span>
  );
}

interface SensorBadgeProps {
  status: SensorStatus;
}

export function SensorBadge({ status }: SensorBadgeProps) {
  const healthy = status === 'OK';
  return (
    <span className={`sensor-badge${healthy ? ' sensor-ok' : ' sensor-error'}`}>
      {SENSOR_STATUS_LABELS[status] ?? status}
    </span>
  );
}
