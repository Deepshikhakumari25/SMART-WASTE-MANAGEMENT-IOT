import { Recycle } from 'lucide-react';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { getErrorMessage } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Notice } from '../components/StateViews';

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from || '/';
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) return <Navigate to={from} replace />;

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login({ username, password });
      navigate(from, { replace: true });
    } catch (err) {
      setError(getErrorMessage(err));
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-brand">
        <span className="brand-mark" aria-hidden="true">
          <Recycle size={22} />
        </span>
        <span className="auth-brand-text">
          <strong>SmartWaste</strong>
          <small>IoT Operations</small>
        </span>
      </div>

      <section className="card auth-card" aria-labelledby="login-heading">
        <div className="card-head">
          <div>
            <h1 id="login-heading">Sign in</h1>
            <p className="card-subtitle">
              Access the operations dashboard with your SmartWaste account.
            </p>
          </div>
        </div>
        <div className="card-body">
          {error && <Notice tone="danger">{error}</Notice>}
          <form className="planning-stack" onSubmit={submit}>
            <label className="field">
              <span className="field-label">Username</span>
              <input
                className="input"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
                required
                autoFocus
              />
            </label>
            <label className="field">
              <span className="field-label">Password</span>
              <input
                className="input"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
                required
              />
            </label>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
          <p className="auth-switch">
            No account yet? <Link to="/register">Create one</Link>
          </p>
        </div>
      </section>
      <p className="auth-foot">
        Local demonstration deployment · HTTP polling · Simulated data is labelled
      </p>
    </div>
  );
}
