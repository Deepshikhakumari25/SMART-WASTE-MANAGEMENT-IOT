import { Recycle } from 'lucide-react';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { getErrorMessage } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Notice } from '../components/StateViews';

export function RegisterPage() {
  const { user, register } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) return <Navigate to="/" replace />;

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError('The passwords do not match.');
      return;
    }
    setSubmitting(true);
    try {
      await register({
        username,
        password,
        full_name: fullName.trim() || undefined,
      });
      navigate('/', { replace: true });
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

      <section className="card auth-card" aria-labelledby="register-heading">
        <div className="card-head">
          <div>
            <h1 id="register-heading">Create an account</h1>
            <p className="card-subtitle">
              The first account becomes the administrator; later accounts start as viewers
              until an administrator assigns a role.
            </p>
          </div>
        </div>
        <div className="card-body">
          {error && <Notice tone="danger">{error}</Notice>}
          <form className="planning-stack" onSubmit={submit}>
            <div className="field">
              <label className="field-label" htmlFor="register-username">
                Username
              </label>
              <input
                id="register-username"
                className="input"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
                minLength={3}
                maxLength={32}
                pattern="[A-Za-z0-9][A-Za-z0-9._-]*"
                required
                autoFocus
              />
              <span className="field-hint">
                3–32 characters: letters, digits, dot, underscore or hyphen.
              </span>
            </div>
            <label className="field">
              <span className="field-label">Full name (optional)</span>
              <input
                className="input"
                value={fullName}
                onChange={(event) => setFullName(event.target.value)}
                autoComplete="name"
                maxLength={100}
              />
            </label>
            <div className="field">
              <label className="field-label" htmlFor="register-password">
                Password
              </label>
              <input
                id="register-password"
                className="input"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="new-password"
                minLength={8}
                maxLength={128}
                required
              />
              <span className="field-hint">At least 8 characters.</span>
            </div>
            <label className="field">
              <span className="field-label">Confirm password</span>
              <input
                className="input"
                type="password"
                value={confirm}
                onChange={(event) => setConfirm(event.target.value)}
                autoComplete="new-password"
                required
              />
            </label>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Creating account…' : 'Create account'}
            </button>
          </form>
          <p className="auth-switch">
            Already registered? <Link to="/login">Sign in</Link>
          </p>
        </div>
      </section>
      <p className="auth-foot">Local demonstration deployment · HTTP polling · Simulated data is labelled</p>
    </div>
  );
}
