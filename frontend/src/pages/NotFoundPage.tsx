import { Compass, Home } from 'lucide-react';
import { Link } from 'react-router-dom';
import { EmptyState } from '../components/StateViews';

export function NotFoundPage() {
  return (
    <div className="card">
      <div className="card-body">
        <EmptyState
          icon={Compass}
          title="Page not found"
          message="The page you requested does not exist in this dashboard. Use the navigation to open Overview, All Bins, Live Monitoring, Alerts, Analytics, the Smart City Map or Settings."
          action={
            <Link to="/" className="btn btn-primary btn-sm">
              <Home size={15} aria-hidden="true" />
              Back to overview
            </Link>
          }
        />
      </div>
    </div>
  );
}
