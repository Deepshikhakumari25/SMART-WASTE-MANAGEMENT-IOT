import type { BinStatus } from '../api/types';
import { STATUS_COLORS, clampFill, formatPercent } from '../utils/format';

interface FillBarProps {
  value: number | null | undefined;
  status: BinStatus;
  /** Show the numeric percentage next to the track. */
  showValue?: boolean;
  size?: 'sm' | 'md' | 'lg';
  label?: string;
}

/**
 * Accessible fill-level meter. Colour follows the bin status band supplied by
 * the backend; the numeric value is shown as text so colour is never the only cue.
 */
export function FillBar({ value, status, showValue = true, size = 'md', label }: FillBarProps) {
  const known = value !== null && value !== undefined && !Number.isNaN(value);
  const width = known ? clampFill(value) : 0;
  const display = known ? formatPercent(value, 1) : 'No valid reading';
  const ariaLabel = label ? `${label}: ${display}` : `Fill level: ${display}`;

  return (
    <div className={`fill-bar-wrap fill-bar-${size}`}>
      <div
        className={`fill-bar-track${known ? '' : ' fill-bar-unknown'}`}
        role="progressbar"
        aria-label={ariaLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={known ? Math.round(width * 10) / 10 : undefined}
        aria-valuetext={display}
      >
        <div
          className="fill-bar-fill"
          style={{
            width: `${width}%`,
            backgroundColor: known ? STATUS_COLORS[status] : undefined,
          }}
        />
      </div>
      {showValue && (
        <span className={`fill-bar-value${known ? '' : ' fill-bar-value-empty'}`}>{display}</span>
      )}
    </div>
  );
}
