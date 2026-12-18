import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { setSession } from '../api/authStore';
import { fixtureViewerUser } from './fixtures';
import { installMockApi } from './mockApi';
import { renderApp } from './render';

describe('Authentication', () => {
  it('redirects unauthenticated visitors to the login page', async () => {
    installMockApi();
    renderApp('/bins', { authenticated: false, refreshMs: 0 });
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('logs in and returns to the requested page', async () => {
    installMockApi();
    renderApp('/bins', { authenticated: false, refreshMs: 0 });

    await userEvent.type(await screen.findByLabelText('Username'), 'admin');
    await userEvent.type(screen.getByLabelText('Password'), 'admin-password');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'All bins' })).toBeInTheDocument();
  });

  it('shows a generic error for invalid credentials', async () => {
    installMockApi();
    renderApp('/login', { authenticated: false, refreshMs: 0 });

    await userEvent.type(await screen.findByLabelText('Username'), 'admin');
    await userEvent.type(screen.getByLabelText('Password'), 'wrong-password');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByText('Invalid username or password')).toBeInTheDocument();
  });

  it('registers an account and signs in automatically', async () => {
    installMockApi();
    renderApp('/register', { authenticated: false, refreshMs: 0 });

    await userEvent.type(await screen.findByLabelText('Username'), 'newuser');
    await userEvent.type(screen.getByLabelText('Password'), 'new-password-1');
    await userEvent.type(screen.getByLabelText('Confirm password'), 'new-password-1');
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }));

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Operations overview' }),
    ).toBeInTheDocument();
  });

  it('hides collection planning from viewers and shows it to operators', async () => {
    installMockApi();
    const viewer = renderApp('/', { refreshMs: 0, user: fixtureViewerUser });
    await screen.findByRole('link', { name: 'Overview' });
    expect(screen.queryByRole('link', { name: 'Collection Planning' })).not.toBeInTheDocument();
    expect(screen.getByText('VIEWER')).toBeInTheDocument();
    viewer.unmount();

    renderApp('/', { refreshMs: 0 });
    expect(await screen.findByRole('link', { name: 'Collection Planning' })).toBeInTheDocument();
  });

  it('logs out back to the login page', async () => {
    installMockApi();
    renderApp('/', { refreshMs: 0 });

    await userEvent.click(await screen.findByRole('button', { name: /Sign out/ }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('clears a stored session when the refresh token is rejected', async () => {
    installMockApi();
    // Simulate a page load with a persisted (but now rejected) refresh token.
    setSession('stale-access-token', 'stale-refresh-token');
    renderApp('/', { authenticated: false, refreshMs: 0 });

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(window.localStorage.getItem('smartwaste.auth.refresh')).toBeNull();
  });
});
