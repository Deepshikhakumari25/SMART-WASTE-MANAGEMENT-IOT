import type { PredictionState } from '../api/types';
import { PREDICTION_STATE_META } from '../utils/format';

interface PredictionStateBadgeProps {
  state: PredictionState | string;
  reason?: string | null;
  title?: string;
}

/** Explicitly labels every prediction row so estimates are never shown as facts. */
export function PredictionStateBadge({ state, reason, title }: PredictionStateBadgeProps) {
  const meta =
    PREDICTION_STATE_META[state as PredictionState] ?? { label: state, tone: 'muted' };
  return (
    <span
      className={`prediction-badge prediction-${meta.tone}`}
      title={title ?? (reason ? `${meta.label}: ${reason}` : meta.label)}
    >
      {meta.label}
    </span>
  );
}
