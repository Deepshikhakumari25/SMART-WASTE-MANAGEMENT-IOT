import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

/** Catches unexpected render errors so a single page bug never blanks the dashboard. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' };

  static getDerivedStateFromError(error: unknown): State {
    return {
      hasError: true,
      message: error instanceof Error ? error.message : 'Unexpected rendering error',
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Keep the details in the console for debugging; the UI shows a readable fallback.
    console.error('Dashboard render error', error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.hasError) return this.props.children;
    return (
      <div className="page">
        <div className="card">
          <div className="card-body">
            <div className="state-view state-error" role="alert">
              <div className="state-copy">
                <strong>Something went wrong while rendering this page</strong>
                <p>{this.state.message}</p>
              </div>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  this.setState({ hasError: false, message: '' });
                  window.location.reload();
                }}
              >
                Reload dashboard
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }
}
