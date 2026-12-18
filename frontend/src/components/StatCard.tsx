import type { LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

interface StatCardProps {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon: LucideIcon;
  tone?: 'default' | 'good' | 'warn' | 'danger' | 'muted' | 'info';
  to?: string;
  footer?: ReactNode;
}

export function StatCard({ label, value, hint, icon: Icon, tone = 'default', to, footer }: StatCardProps) {
  const body = (
    <>
      <div className="stat-card-head">
        <span className="stat-card-label">{label}</span>
        <span className={`stat-card-icon tone-${tone}`} aria-hidden="true">
          <Icon size={18} />
        </span>
      </div>
      <div className="stat-card-value">{value}</div>
      {hint && <div className="stat-card-hint">{hint}</div>}
      {footer && <div className="stat-card-footer">{footer}</div>}
    </>
  );

  if (to) {
    return (
      <Link to={to} className="stat-card stat-card-link">
        {body}
      </Link>
    );
  }
  return <div className="stat-card">{body}</div>;
}
