import {
  AlertTriangle,
  CheckCircle2,
  Info,
  Inbox,
  LoaderCircle,
  RefreshCw,
  WifiOff,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';

interface LoadingStateProps {
  label?: string;
  compact?: boolean;
}

export function LoadingState({ label = 'Loading data…', compact = false }: LoadingStateProps) {
  return (
    <div className={`state-view state-loading${compact ? ' state-compact' : ''}`} role="status" aria-live="polite">
      <LoaderCircle className="spin" size={compact ? 18 : 26} aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
  compact?: boolean;
  retryLabel?: string;
}

export function ErrorState({
  title = 'Could not load this data',
  message,
  onRetry,
  compact = false,
  retryLabel = 'Try again',
}: ErrorStateProps) {
  const offline = /reach the backend|Failed to fetch|NetworkError/i.test(message);
  const Icon = offline ? WifiOff : AlertTriangle;
  return (
    <div className={`state-view state-error${compact ? ' state-compact' : ''}`} role="alert">
      <span className="state-icon state-icon-error" aria-hidden="true">
        <Icon size={compact ? 18 : 24} />
      </span>
      <div className="state-copy">
        <strong>{offline ? 'Backend unreachable' : title}</strong>
        <p>{message}</p>
      </div>
      {onRetry && (
        <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
          <RefreshCw size={14} aria-hidden="true" />
          {retryLabel}
        </button>
      )}
    </div>
  );
}

interface EmptyStateProps {
  icon?: LucideIcon;
  title: string;
  message?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
}

export function EmptyState({ icon: Icon = Inbox, title, message, action, compact = false }: EmptyStateProps) {
  return (
    <div className={`state-view state-empty${compact ? ' state-compact' : ''}`}>
      <span className="state-icon state-icon-empty" aria-hidden="true">
        <Icon size={compact ? 18 : 24} />
      </span>
      <div className="state-copy">
        <strong>{title}</strong>
        {message && <p>{message}</p>}
      </div>
      {action}
    </div>
  );
}

interface NoticeProps {
  tone?: 'info' | 'success' | 'warning' | 'danger';
  children: ReactNode;
  icon?: boolean;
}

export function Notice({ tone = 'info', children, icon = true }: NoticeProps) {
  const Icon = tone === 'success' ? CheckCircle2 : tone === 'warning' || tone === 'danger' ? AlertTriangle : Info;
  return (
    <div className={`notice notice-${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
      {icon && <Icon size={16} aria-hidden="true" />}
      <div>{children}</div>
    </div>
  );
}

/** Small inline loading indicator for refresh buttons. */
export function RefreshIcon({ spinning }: { spinning: boolean }) {
  return <RefreshCw size={15} aria-hidden="true" className={spinning ? 'spin' : undefined} />;
}
