import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { Alert } from '../api/types';
import {
  fixtureAlerts,
  fixtureBins,
  fixturePredictions,
  fixtureReadings,
  fixtureTrends,
} from './fixtures';
import { findCalls, installMockApi } from './mockApi';
import { renderApp } from './render';

function statCard(label: string): HTMLElement {
  const labelNode = Array.from(document.querySelectorAll('.stat-card-label')).find(
    (node) => node.textContent?.trim() === label,
  );
  const card = labelNode?.closest('.stat-card');
  if (!card) throw new Error(`stat card not found: ${label}`);
  return card as HTMLElement;
}

function paginationSummary(): string {
  const node = document.querySelector('.pagination-summary');
  if (!node) throw new Error('pagination summary not rendered');
  return (node.textContent ?? '').replace(/\s+/g, ' ').trim();
}

function sectionByHeading(name: string | RegExp): HTMLElement {
  const heading = screen.getByRole('heading', { name });
  const section = heading.closest('section');
  if (!section) throw new Error(`section not found for heading: ${String(name)}`);
  return section as HTMLElement;
}

describe('Overview page', () => {
  it('renders metrics, simulated-data labelling, attention list, alerts and predictions', async () => {
    installMockApi();
    const { container } = renderApp('/', { refreshMs: 0 });

    expect(await screen.findByRole('heading', { level: 1, name: 'Operations overview' })).toBeInTheDocument();
    const banner = await screen.findByRole('note');
    expect(banner).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');
    expect(banner).toHaveTextContent('not measured by physical bins');

    await waitFor(() => expect(statCard('Average fill level')).toHaveTextContent('69.1%'));
    expect(statCard('Registered bins')).toHaveTextContent('5');
    expect(statCard('Registered bins')).toHaveTextContent('5 simulated · 0 hardware');
    expect(statCard('Highest fill bin')).toHaveTextContent('BIN001');
    expect(statCard('Highest fill bin')).toHaveTextContent('94.2% · Central Market - North Gate');
    expect(statCard('Active alerts')).toHaveTextContent('3');
    expect(statCard('Active alerts')).toHaveTextContent('2 unacknowledged');
    expect(statCard('Readings (last 24 h)')).toHaveTextContent('20');
    expect(statCard('Readings (last 24 h)')).toHaveTextContent('20 stored in total');
    expect(statCard('Collections (last 7 days)')).toHaveTextContent('3');

    const attention = sectionByHeading('Needs attention');
    await waitFor(() => expect(within(attention).getByText('Central Market - North Gate')).toBeInTheDocument());
    expect(within(attention).getByText('City Library - East Wing')).toBeInTheDocument();
    expect(within(attention).getByText('Tech Park - Block C')).toBeInTheDocument();
    expect(within(attention).queryByText('Metro Station - Concourse')).not.toBeInTheDocument();

    const activeAlerts = sectionByHeading('Active alerts');
    await waitFor(() =>
      expect(within(activeAlerts).getAllByRole('listitem')).toHaveLength(3),
    );
    expect(within(activeAlerts).getByText('Bin BIN001 reached CRITICAL fill level (94.2%).')).toBeInTheDocument();
    expect(within(activeAlerts).getByText('Bin BIN002 reached ALMOST_FULL fill level (84.6%).')).toBeInTheDocument();
    expect(
      within(activeAlerts).getByText('Bin BIN005 has not reported telemetry within the offline timeout.'),
    ).toBeInTheDocument();
    expect(within(activeAlerts).getAllByText('Unacknowledged')).toHaveLength(2);

    const predictions = sectionByHeading('Time-to-full estimates');
    await waitFor(() => expect(within(predictions).getByText('1.4 h')).toBeInTheDocument());
    expect(within(predictions).getByText('3.0 h')).toBeInTheDocument();
    expect(within(predictions).getByText('Not filling')).toBeInTheDocument();
    expect(within(predictions).getByText('Fill rate is zero or decreasing')).toBeInTheDocument();
    expect(within(predictions).getAllByText('Insufficient data').length).toBeGreaterThanOrEqual(1);
    expect(predictions).toHaveTextContent('not machine learning');
    expect(predictions).not.toHaveTextContent('BIN005');

    // Status distribution lists every band with counts from the backend overview.
    const distribution = sectionByHeading('Bin status distribution');
    expect(distribution).toHaveTextContent('Current state of all 5 registered bins');
    expect(distribution.querySelectorAll('.status-breakdown-row')).toHaveLength(5);
    expect(container.querySelector('.topbar-title')).toHaveTextContent('Overview');
  });

  it('shows an inline warning when only predictions fail and keeps the rest of the page usable', async () => {
    const state = installMockApi();
    state.failKeys.add('GET /api/analytics/predictions');
    renderApp('/', { refreshMs: 0 });

    const banner = await screen.findByRole('note');
    expect(banner).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');
    const predictions = sectionByHeading('Time-to-full estimates');
    await waitFor(() => expect(predictions).toHaveTextContent('Simulated backend failure'));
    expect(within(predictions).getByRole('button', { name: 'Try again' })).toBeInTheDocument();

    state.failKeys.clear();
    await userEvent.click(within(predictions).getByRole('button', { name: 'Try again' }));
    expect(await within(predictions).findByText('1.4 h')).toBeInTheDocument();
  });

  it('shows an unreachable-backend error state and recovers on retry', async () => {
    const state = installMockApi();
    state.offline = true;
    renderApp('/', { refreshMs: 0 });

    expect(await screen.findByText('Backend unreachable')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not reach the backend API');

    state.offline = false;
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('note')).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');
    expect(findCalls(state, 'GET', '/api/analytics/overview').length).toBeGreaterThanOrEqual(2);
  });

  it('renders explicit empty states for a network with no bins or readings', async () => {
    installMockApi({
      bins: [],
      readings: [],
      alerts: [],
      collections: [],
      predictions: { ...fixturePredictions, predictions: [] },
    });
    renderApp('/', { refreshMs: 0 });

    expect(await screen.findByText('No bins registered yet')).toBeInTheDocument();
    expect(
      await screen.findByText('Threshold, offline and sensor-error alerts will appear here as soon as they are raised.'),
    ).toBeInTheDocument();
    expect(
      await screen.findByText('Estimates need valid fill readings spread across at least 15 minutes.'),
    ).toBeInTheDocument();
    await waitFor(() => expect(statCard('Average fill level')).toHaveTextContent('—'));
    expect(statCard('Highest fill bin')).toHaveTextContent('No valid fill readings yet');
    expect(statCard('Active alerts')).toHaveTextContent('No open alerts');
    expect(screen.getByRole('note')).toHaveTextContent('Simulated data (0 simulated, 0 hardware).');
  });

  it('labels mixed simulated and hardware networks clearly', async () => {
    const state = installMockApi();
    state.bins[3]!.is_simulated = false;
    renderApp('/', { refreshMs: 0 });

    const banner = await screen.findByRole('note');
    expect(banner).toHaveTextContent('Mixed data (4 simulated, 1 hardware).');
    // The top bar also labels the data mode from GET /api/config (loaded independently).
    await waitFor(() => {
      const topbarBadge = document.querySelector('.topbar .data-mode-badge');
      expect(topbarBadge).toHaveClass('data-mode-mixed');
      expect(topbarBadge).toHaveTextContent('Mixed data');
    });
    expect(statCard('Registered bins')).toHaveTextContent('4 simulated · 1 hardware');
  });
});

describe('All Bins page', () => {
  it('lists registered bins and supports search, source and URL status filters', async () => {
    const state = installMockApi();
    renderApp('/bins', { refreshMs: 0 });

    expect(await screen.findByRole('heading', { level: 1, name: 'All bins' })).toBeInTheDocument();
    expect(await screen.findByText('Showing 5 of 5 bins')).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(6);
    expect(screen.getByRole('note')).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');
    expect(screen.getByRole('link', { name: 'BIN001' })).toHaveAttribute('href', '/bins/BIN001');
    expect(screen.getByRole('link', { name: 'BIN005' })).toBeInTheDocument();
    // BIN001 row: critical badge, fill bar, alert link and source chip.
    const binRow = screen.getByRole('link', { name: 'BIN001' }).closest('tr') as HTMLElement;
    expect(binRow).toHaveTextContent('Critical');
    expect(binRow).toHaveTextContent('94.2%');
    expect(binRow).toHaveTextContent('Simulated');
    expect(within(binRow).getByRole('progressbar', { name: /BIN001 fill level/ })).toHaveAttribute(
      'aria-valuenow',
      '94.2',
    );

    const search = screen.getByRole('searchbox');
    await userEvent.type(search, 'library');
    expect(await screen.findByText('Showing 1 of 5 bins')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'BIN002' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'BIN001' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(await screen.findByText('Showing 5 of 5 bins')).toBeInTheDocument();
    expect(search).toHaveValue('');

    await userEvent.selectOptions(screen.getByLabelText('Filter by data source'), 'hardware');
    expect(await screen.findByText('No bins match these filters')).toBeInTheDocument();
    expect(screen.getByText('Showing 0 of 5 bins')).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: 'Clear filters' })[0]!);
    expect(await screen.findByText('Showing 5 of 5 bins')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Filter by status'), 'NORMAL');
    expect(await screen.findByText('Showing 1 of 5 bins')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'BIN004' })).toBeInTheDocument();
    expect(state.calls.some((call) => call.path === '/api/bins' && call.method === 'GET')).toBe(true);
  });

  it('initialises the status filter from the URL query and follows select changes', async () => {
    const state = installMockApi();
    renderApp('/bins?status=CRITICAL', { refreshMs: 0 });

    expect(await screen.findByText('Showing 1 of 5 bins')).toBeInTheDocument();
    const statusSelect = screen.getByLabelText('Filter by status');
    expect(statusSelect).toHaveValue('CRITICAL');
    expect(screen.getByRole('link', { name: 'BIN001' })).toBeInTheDocument();

    await userEvent.selectOptions(statusSelect, 'ALMOST_FULL');
    expect(await screen.findByText('Showing 1 of 5 bins')).toBeInTheDocument();
    expect(statusSelect).toHaveValue('ALMOST_FULL');
    expect(screen.getByRole('link', { name: 'BIN002' })).toBeInTheDocument();
    expect(state.calls.filter((call) => call.path === '/api/bins').length).toBeGreaterThanOrEqual(1);
  });

  it('validates the registration form and registers a hardware bin', async () => {
    const state = installMockApi();
    renderApp('/bins', { refreshMs: 0 });
    expect(await screen.findByText('Showing 5 of 5 bins')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Register bin' }));
    const dialog = screen.getByRole('dialog', { name: 'Register a bin' });
    expect(dialog).toHaveAccessibleDescription(/A newly registered bin stays OFFLINE/);

    // Empty submit is blocked client-side with readable field errors.
    await userEvent.click(within(dialog).getByRole('button', { name: 'Register bin' }));
    const validationAlert = within(dialog).getByRole('alert');
    expect(validationAlert).toHaveTextContent('Bin ID is required.');
    expect(validationAlert).toHaveTextContent('Location must contain at least 2 characters.');
    expect(findCalls(state, 'POST', '/api/bins')).toHaveLength(0);

    await userEvent.type(within(dialog).getByPlaceholderText('e.g. BIN006'), 'BIN900');
    await userEvent.type(
      within(dialog).getByPlaceholderText('e.g. Botanical Garden - Main Entrance'),
      'Test Site',
    );

    // Sensor minimum must stay below the bin depth.
    const depthInput = within(dialog).getByLabelText(/^Bin depth/);
    const minInput = within(dialog).getByLabelText(/^Sensor minimum/);
    await userEvent.clear(depthInput);
    await userEvent.type(depthInput, '30');
    await userEvent.clear(minInput);
    await userEvent.type(minInput, '35');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Register bin' }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      'Sensor minimum distance must be less than the bin depth.',
    );
    expect(findCalls(state, 'POST', '/api/bins')).toHaveLength(0);

    await userEvent.clear(minInput);
    await userEvent.type(minInput, '2');
    // Switch the data source from simulated to physical hardware.
    await userEvent.click(within(dialog).getByRole('checkbox'));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Register bin' }));

    expect(await screen.findByText(/Bin BIN900 registered\./)).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(findCalls(state, 'POST', '/api/bins')).toHaveLength(1);
    const created = state.bins.find((bin) => bin.bin_id === 'BIN900');
    expect(created).toMatchObject({
      bin_id: 'BIN900',
      location: 'Test Site',
      bin_depth_cm: 30,
      sensor_min_cm: 2,
      sensor_max_cm: 35,
      is_simulated: false,
      active_status: true,
    });

    expect(await screen.findByText('Showing 6 of 6 bins')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Mixed data (5 simulated, 1 hardware).');
    const newRow = screen.getByRole('link', { name: 'BIN900' }).closest('tr') as HTMLElement;
    expect(newRow).toHaveTextContent('Hardware');
    expect(newRow).toHaveTextContent('Offline');
    expect(newRow).toHaveTextContent('Never');
  });

  it('surfaces server-side duplicate bin errors inside the dialog', async () => {
    const state = installMockApi();
    renderApp('/bins', { refreshMs: 0 });
    expect(await screen.findByText('Showing 5 of 5 bins')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Register bin' }));
    const dialog = screen.getByRole('dialog', { name: 'Register a bin' });
    await userEvent.type(within(dialog).getByPlaceholderText('e.g. BIN006'), 'BIN001');
    await userEvent.type(
      within(dialog).getByPlaceholderText('e.g. Botanical Garden - Main Entrance'),
      'Duplicate Site',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Register bin' }));

    expect(
      await within(dialog).findByText(/Registration failed: Bin 'BIN001' is already registered/),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Registration failed');
    expect(state.bins.filter((bin) => bin.bin_id === 'BIN001')).toHaveLength(1);
    expect(findCalls(state, 'POST', '/api/bins')).toHaveLength(1);

    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows a loading error with retry, and an empty-registry state', async () => {
    const state = installMockApi();
    state.failKeys.add('GET /api/bins');
    const first = renderApp('/bins', { refreshMs: 0 });

    expect(await screen.findByText('Simulated backend failure')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load this data');
    state.failKeys.clear();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Showing 5 of 5 bins')).toBeInTheDocument();
    first.unmount();

    installMockApi({ bins: [], readings: [], alerts: [], collections: [] });
    renderApp('/bins', { refreshMs: 0 });
    expect(await screen.findByText('No bins registered yet')).toBeInTheDocument();
    expect(screen.getByText('python simulator/bin_simulator.py --list')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Register bin' })).toHaveLength(2);
  });
});

describe('Bin Detail page', () => {
  it('renders live fill, prediction, profile, alerts, readings and collection history', async () => {
    const state = installMockApi();
    renderApp('/bins/BIN001', { refreshMs: 0 });

    expect(
      await screen.findByRole('heading', { level: 1, name: 'BIN001' }, { timeout: 12000 }),
    ).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Bin profile' })).toBeInTheDocument();

    const banner = screen.getByRole('note');
    expect(banner).toHaveTextContent('Simulated bin.');
    expect(banner).toHaveTextContent('not measured by a physical sensor');

    const fillCard = sectionByHeading('Current fill level');
    expect(fillCard).toHaveTextContent('94.2%');
    expect(fillCard).toHaveTextContent('full');
    expect(fillCard).toHaveTextContent('90–100% full');
    expect(fillCard).toHaveTextContent('2.3 cm');
    expect(
      within(fillCard).getByRole('progressbar', { name: 'BIN001 current fill level: 94.2%' }),
    ).toHaveAttribute('aria-valuenow', '94.2');

    const predictionCard = sectionByHeading('Time-to-full prediction');
    expect(await within(predictionCard).findByText('1.4 h')).toBeInTheDocument();
    expect(predictionCard).toHaveTextContent('Estimated time to full');
    expect(predictionCard).toHaveTextContent('Predicted');
    expect(predictionCard).toHaveTextContent('4.20 pp/h');
    expect(predictionCard).toHaveTextContent('5.8%');
    expect(predictionCard).toHaveTextContent('High confidence');
    expect(predictionCard).toHaveTextContent('not machine learning');

    const profile = sectionByHeading('Bin profile');
    expect(profile).toHaveTextContent('Central Market - North Gate');
    expect(profile).toHaveTextContent('12.97620, 77.59290');
    expect(profile).toHaveTextContent('40.0 cm');
    expect(profile).toHaveTextContent('2.0–45.0 cm');
    expect(profile).toHaveTextContent('2026-01-15');
    expect(profile).toHaveTextContent('Simulated');
    expect(within(profile).getByRole('link', { name: /View on map/ })).toHaveAttribute(
      'href',
      '/map?bin=BIN001',
    );

    const alerts = sectionByHeading(/Active alerts/);
    expect(alerts).toHaveTextContent('Bin BIN001 reached CRITICAL fill level (94.2%).');
    expect(within(alerts).getByRole('button', { name: 'Acknowledge' })).toBeInTheDocument();

    const history = sectionByHeading('Fill history');
    await waitFor(() => expect(within(history).getAllByRole('row')).toHaveLength(6));
    expect(history).toHaveTextContent('Valid readings from the most recent 5 readings returned (up to 60).');
    expect(within(history).getAllByText('2.3 cm')).toHaveLength(2);
    const newestRow = within(history).getAllByRole('row')[1] as HTMLElement;
    expect(newestRow).toHaveTextContent('94.2%');
    expect(newestRow).toHaveTextContent('27.5 °C');
    expect(newestRow).toHaveTextContent('55 %');
    expect(newestRow).toHaveTextContent('OK');
    expect(newestRow).toHaveTextContent('Critical');

    const collections = sectionByHeading(/Collection history/);
    await waitFor(() => expect(within(collections).getAllByRole('row')).toHaveLength(3));
    expect(within(collections).getByText('Crew 2')).toBeInTheDocument();
    expect(within(collections).getByText('Morning pickup')).toBeInTheDocument();
    expect(within(collections).getByText('Telemetry detected')).toBeInTheDocument();
    expect(within(collections).getByText('Manual')).toBeInTheDocument();
    expect(findCalls(state, 'GET', '/api/bins/BIN001').length).toBeGreaterThanOrEqual(1);
  });

  it('acknowledges an active alert and refreshes the bin', async () => {
    const state = installMockApi();
    renderApp('/bins/BIN001', { refreshMs: 0 });
    expect(await screen.findByRole('heading', { name: 'Bin profile' })).toBeInTheDocument();

    const alerts = sectionByHeading(/Active alerts/);
    await userEvent.click(within(alerts).getByRole('button', { name: 'Acknowledge' }));

    // Acknowledging marks the alert as seen; it stays active until telemetry or a
    // collection resolves it, so the acknowledge button is replaced by a badge.
    await waitFor(() =>
      expect(within(alerts).queryByRole('button', { name: 'Acknowledge' })).not.toBeInTheDocument(),
    );
    expect(within(alerts).getByText('Acknowledged')).toBeInTheDocument();
    expect(within(alerts).getByText('Bin BIN001 reached CRITICAL fill level (94.2%).')).toBeInTheDocument();
    expect(findCalls(state, 'POST', '/api/alerts/1/acknowledge')).toHaveLength(1);
    const alert = state.alerts.find((item) => item.id === 1);
    expect(alert?.acknowledged).toBe(true);
    expect(alert?.acknowledged_at).not.toBeNull();
  });

  it('records a manual collection, resolves alerts and keeps measured fill unchanged', async () => {
    const state = installMockApi();
    renderApp('/bins/BIN001', { refreshMs: 0 });
    expect(await screen.findByRole('heading', { name: 'Bin profile' })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Record collection' }));
    const dialog = screen.getByRole('dialog', { name: 'Record collection for BIN001' });
    await userEvent.type(within(dialog).getByLabelText(/Collected by/), 'Crew 9');
    await userEvent.type(within(dialog).getByLabelText(/Notes/), 'Emptied on route');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Record collection' }));

    expect(await screen.findByText(/Collection recorded for BIN001\./)).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(findCalls(state, 'POST', '/api/bins/BIN001/collections')).toHaveLength(1);

    const record = state.collections.find((item) => item.collected_by === 'Crew 9');
    expect(record).toMatchObject({
      bin_id: 'BIN001',
      fill_before_percentage: 94.2,
      fill_after_percentage: 0,
      source: 'manual',
      notes: 'Emptied on route',
    });

    expect(await screen.findByText('No active alerts for this bin')).toBeInTheDocument();
    const collections = sectionByHeading(/Collection history/);
    await waitFor(() => expect(within(collections).getAllByRole('row')).toHaveLength(4));
    expect(within(collections).getByText('Crew 9')).toBeInTheDocument();
    expect(within(collections).getByText('Emptied on route')).toBeInTheDocument();

    // Manual collection resolves alerts without fabricating a measured "empty" state.
    const fillCard = sectionByHeading('Current fill level');
    expect(fillCard).toHaveTextContent('94.2%');
    expect(fillCard).toHaveTextContent('Critical');
  });

  it('shows a dedicated not-found state for unknown bin IDs', async () => {
    const state = installMockApi();
    renderApp('/bins/BIN999', { refreshMs: 0 });

    expect(await screen.findByText('Bin BIN999 was not found')).toBeInTheDocument();
    expect(
      screen.getByText('Check the bin ID or return to the registry to see all registered bins.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View all bins' })).toHaveAttribute('href', '/bins');
    expect(findCalls(state, 'GET', '/api/bins/BIN999')).toHaveLength(1);
  });

  it('shows an error with retry when the bin request fails', async () => {
    const state = installMockApi();
    state.failKeys.add('GET /api/bins/BIN001');
    renderApp('/bins/BIN001', { refreshMs: 0 });

    expect(await screen.findByText('Simulated backend failure')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load this data');
    state.failKeys.clear();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { name: 'Bin profile' })).toBeInTheDocument();
  });

  it('renders empty chart, alert, collection and prediction states for a quiet bin', async () => {
    const state = installMockApi();
    state.readings = state.readings.filter((reading) => reading.bin_id !== 'BIN004' || reading.id === 404);
    renderApp('/bins/BIN004', { refreshMs: 0 });
    expect(await screen.findByRole('heading', { name: 'Bin profile' })).toBeInTheDocument();

    expect(await screen.findByText('Not enough valid readings to plot a trend')).toBeInTheDocument();
    expect(
      screen.getByText('At least two valid sensor readings are required. Sensor-error events are excluded from the chart.'),
    ).toBeInTheDocument();
    expect(sectionByHeading('Fill history')).toHaveTextContent(
      'Valid readings from the most recent 1 reading returned (up to 60).',
    );

    const predictionCard = sectionByHeading('Time-to-full prediction');
    await waitFor(() => expect(within(predictionCard).getByText('Insufficient data')).toBeInTheDocument());
    expect(predictionCard).toHaveTextContent('Needs at least 3 valid readings');

    expect(await screen.findByText('No active alerts for this bin')).toBeInTheDocument();
    expect(await screen.findByText('No collections recorded yet')).toBeInTheDocument();
    const fillCard = sectionByHeading('Current fill level');
    expect(fillCard).toHaveTextContent('32.5%');
    expect(fillCard).toHaveTextContent('0–49% full');
  });
});

describe('Live Monitoring page', () => {
  it('shows polling state, live cards, filters and recent telemetry events', async () => {
    const state = installMockApi();
    state.bins[0]!.last_seen_at = new Date(Date.now() - 2_000).toISOString();
    state.bins[1]!.last_seen_at = new Date(Date.now() - 60_000).toISOString();
    state.bins[2]!.last_seen_at = new Date(Date.now() - 120_000).toISOString();
    state.bins[3]!.last_seen_at = new Date(Date.now() - 30_000).toISOString();
    state.bins[4]!.last_seen_at = new Date(Date.now() - 3 * 3_600_000).toISOString();
    renderApp('/live');

    expect(await screen.findByText('Live polling active')).toBeInTheDocument();
    expect(screen.getByText(/Fetching latest state every 5 seconds\./)).toBeInTheDocument();
    expect(screen.getByText('1 bin seen in the last 15 s')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');
    expect(
      screen.getByText(/this dashboard does not use WebSockets and reads the latest backend state via HTTP polling\./),
    ).toBeInTheDocument();
    expect(screen.getByText(/Polling interval: every 5 seconds\./)).toBeInTheDocument();

    const cards = await screen.findAllByRole('article');
    expect(cards).toHaveLength(5);
    expect(cards[0]).toHaveClass('live-card-critical');
    expect(cards[0]).toHaveTextContent('BIN001');
    expect(cards[0]).toHaveTextContent('94.2%');
    expect(cards[0]).toHaveTextContent('2.3 cm');
    expect(cards[0]).toHaveTextContent('1 active alert');
    expect(within(cards[0]).getByText('live')).toBeInTheDocument();
    expect(within(cards[1]).queryByText('live')).not.toBeInTheDocument();
    expect(cards[4]).toHaveTextContent('No valid fill');
    expect(cards[4]).toHaveTextContent('1 active alert');
    expect(cards[3]).toHaveTextContent('No active alerts');

    const filterGroup = screen.getByRole('group', { name: 'Filter bins by status' });
    const criticalChip = within(filterGroup).getByRole('button', { name: /Critical/ });
    expect(criticalChip).toHaveAccessibleName('Critical 1');
    await userEvent.click(criticalChip);
    expect(criticalChip).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getAllByRole('article')).toHaveLength(1);
    expect(screen.getByRole('article')).toHaveTextContent('BIN001');

    await userEvent.click(within(filterGroup).getByRole('button', { name: /Normal/ }));
    expect(screen.getByRole('article')).toHaveTextContent('BIN004');

    await userEvent.click(within(filterGroup).getByRole('button', { name: /All/ }));
    expect(screen.getAllByRole('article')).toHaveLength(5);

    const events = sectionByHeading('Latest telemetry events');
    await waitFor(() => expect(within(events).getAllByRole('row')).toHaveLength(21));
    const errorRows = events.querySelectorAll('tr.row-error');
    expect(errorRows).toHaveLength(1);
    expect(errorRows[0]).toHaveTextContent('BIN003');
    expect(errorRows[0]).toHaveTextContent('Error');
    expect(within(events).getAllByRole('link', { name: 'BIN003' }).length).toBeGreaterThan(0);
    const firstEventRow = within(events).getAllByRole('row')[1] as HTMLElement;
    expect(firstEventRow).toHaveTextContent('BIN001');
    expect(firstEventRow).toHaveTextContent('94.2%');
  });

  it('labels paused polling explicitly when the user selected Paused', async () => {
    installMockApi();
    const { container } = renderApp('/live', { refreshMs: 0 });

    expect(await screen.findByText('Auto-refresh paused')).toBeInTheDocument();
    const statusBar = container.querySelector('.live-status-bar') as HTMLElement;
    expect(statusBar).toHaveClass('live-status-paused');
    expect(statusBar).toHaveTextContent('Use Refresh to fetch the latest state manually.');
    expect(screen.getByText(/Polling is currently paused in Settings\./)).toBeInTheDocument();
  });

  it('handles status filters with no matches and an empty telemetry stream', async () => {
    installMockApi({
      bins: fixtureBins.filter((bin) => ['BIN001', 'BIN004'].includes(bin.bin_id)),
      readings: [],
    });
    renderApp('/live', { refreshMs: 0 });

    expect(await screen.findAllByRole('article')).toHaveLength(2);
    await userEvent.click(screen.getByRole('button', { name: /Monitor/ }));
    expect(screen.getByText('No bins are currently monitor')).toBeInTheDocument();
    expect(screen.queryByRole('article')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Show all bins' }));
    expect(screen.getAllByRole('article')).toHaveLength(2);

    const events = sectionByHeading('Latest telemetry events');
    expect(await within(events).findByText('No telemetry received yet')).toBeInTheDocument();
  });

  it('shows empty and error states with recovery', async () => {
    const state = installMockApi({ bins: [], readings: [], alerts: [] });
    const first = renderApp('/live', { refreshMs: 0 });
    expect(await screen.findByText('No bins to monitor yet')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to bin registry' })).toHaveAttribute('href', '/bins');
    first.unmount();

    const failing = installMockApi();
    failing.failKeys.add('GET /api/bins');
    // Use an active polling interval here so the recovery shows the active polling state.
    renderApp('/live', { refreshMs: 5000 });
    expect(await screen.findByText('Simulated backend failure')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load this data');
    failing.failKeys.clear();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Live polling active')).toBeInTheDocument();
    expect(state.calls.length).toBeGreaterThan(0);
  });
});

describe('Alerts page', () => {
  it('lists active alerts with tabs, filters, pagination metadata and acknowledgement buttons', async () => {
    installMockApi();
    const { container } = renderApp('/alerts', { refreshMs: 0 });

    expect(await screen.findByRole('heading', { level: 1, name: 'Alerts' })).toBeInTheDocument();
    await waitFor(() =>
      expect(container.querySelector('.alert-list-summary')).toHaveTextContent(
        '3 alerts match the current filters',
      ),
    );
    expect(container.querySelector('.alert-list-summary')).toHaveTextContent('3 active for all bins');

    const activeTab = screen.getByRole('tab', { name: /Active/ });
    expect(activeTab).toHaveAttribute('aria-selected', 'true');
    expect(activeTab).toHaveTextContent('Active3');
    expect(screen.getByRole('tab', { name: 'Resolved' })).toHaveAttribute('aria-selected', 'false');
    expect(screen.getByRole('tab', { name: 'All' })).toBeInTheDocument();

    expect(screen.getByRole('note')).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');

    const list = screen.getByRole('list');
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent('Alert #3');
    expect(items[0]).toHaveTextContent('BIN005');
    expect(items[0]).toHaveTextContent('Offline');
    expect(items[0]).toHaveTextContent('Bin BIN005 has not reported telemetry within the offline timeout.');
    expect(items[1]).toHaveTextContent('Alert #1');
    expect(items[1]).toHaveTextContent('BIN001');
    expect(items[1]).toHaveTextContent('Bin BIN001 reached CRITICAL fill level (94.2%).');
    expect(items[2]).toHaveTextContent('Alert #2');
    expect(items[2]).toHaveTextContent('Acknowledged');
    expect(items[2]).toHaveTextContent('Still active');
    expect(within(list).getAllByRole('button', { name: 'Acknowledge' })).toHaveLength(2);
    expect(within(list).getAllByText('Still active')).toHaveLength(3);

    // Bin filter dropdown is populated from the registry endpoint.
    const binSelect = screen.getByLabelText('Filter by bin');
    await waitFor(() => expect(within(binSelect).getAllByRole('option')).toHaveLength(6));
    expect(within(binSelect).getByRole('option', { name: /BIN003 — Riverside Park - Pavilion/ })).toBeInTheDocument();
  });

  it('acknowledges an alert, refreshes the list and handles acknowledge failures', async () => {
    const state = installMockApi();
    const first = renderApp('/alerts', { refreshMs: 0 });
    await screen.findByText('Bin BIN005 has not reported telemetry within the offline timeout.');

    let list = screen.getByRole('list');
    await userEvent.click(within(list).getAllByRole('button', { name: 'Acknowledge' })[0]!);
    expect(await screen.findByText(/Alert #3 for BIN005 acknowledged\./)).toBeInTheDocument();
    expect(findCalls(state, 'POST', '/api/alerts/3/acknowledge')).toHaveLength(1);
    expect(state.alerts.find((alert) => alert.id === 3)?.acknowledged).toBe(true);
    await waitFor(() =>
      expect(within(screen.getByRole('list')).getAllByRole('button', { name: 'Acknowledge' })).toHaveLength(1),
    );
    list = screen.getByRole('list');
    expect(within(list).getAllByRole('listitem')[0]).toHaveTextContent('Acknowledged');
    first.unmount();

    const failing = installMockApi();
    failing.failKeys.add('POST /api/alerts/3/acknowledge');
    renderApp('/alerts', { refreshMs: 0 });
    await screen.findByText('Bin BIN005 has not reported telemetry within the offline timeout.');
    await userEvent.click(
      within(screen.getByRole('list')).getAllByRole('button', { name: 'Acknowledge' })[0]!,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not acknowledge alert: Simulated backend failure',
    );
    await waitFor(() =>
      expect(within(screen.getByRole('list')).getAllByRole('button', { name: 'Acknowledge' })).toHaveLength(2),
    );
    expect(failing.alerts.find((alert) => alert.id === 3)?.acknowledged).toBe(false);
  });

  it('applies URL filters for resolved sensor errors and sends them to the API', async () => {
    const state = installMockApi();
    const { container } = renderApp('/alerts?status=resolved&type=SENSOR_ERROR', { refreshMs: 0 });

    await waitFor(() =>
      expect(container.querySelector('.alert-list-summary')).toHaveTextContent(
        '1 alert match the current filters',
      ),
    );
    expect(screen.getByRole('tab', { name: 'Resolved' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText('Filter by alert type')).toHaveValue('SENSOR_ERROR');
    expect(screen.getByLabelText('Filter by bin')).toHaveValue('');
    expect(screen.getByLabelText('Filter by acknowledgement')).toHaveValue('all');

    const items = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent('Alert #5');
    expect(items[0]).toHaveTextContent('BIN004');
    expect(items[0]).toHaveTextContent('Sensor error reported by BIN004 (NO_ECHO).');
    expect(items[0]).toHaveTextContent('Resolved');
    expect(items[0]).toHaveTextContent('Acknowledged');
    expect(screen.queryByRole('button', { name: 'Acknowledge' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reset filters' })).toBeEnabled();

    const filteredCall = state.calls.find(
      (call) =>
        call.method === 'GET' &&
        call.path === '/api/alerts' &&
        call.search.includes('status=resolved') &&
        call.search.includes('alert_type=SENSOR_ERROR') &&
        call.search.includes('page=1') &&
        call.search.includes('page_size=10'),
    );
    expect(filteredCall).toBeDefined();
  });

  it('resets URL filters back to active alerts', async () => {
    const state = installMockApi();
    const { container } = renderApp('/alerts?status=all&bin_id=BIN001&ack=unacknowledged', {
      refreshMs: 0,
    });

    await waitFor(() =>
      expect(container.querySelector('.alert-list-summary')).toHaveTextContent(
        '1 alert match the current filters',
      ),
    );
    expect(screen.getByRole('tab', { name: 'All' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText('Filter by bin')).toHaveValue('BIN001');
    expect(screen.getByLabelText('Filter by acknowledgement')).toHaveValue('unacknowledged');
    expect(within(screen.getByRole('list')).getAllByRole('listitem')).toHaveLength(1);
    expect(container.querySelector('.alert-list-summary')).toHaveTextContent('1 active for BIN001');

    await userEvent.click(screen.getByRole('button', { name: 'Reset filters' }));
    await waitFor(() =>
      expect(container.querySelector('.alert-list-summary')).toHaveTextContent(
        '3 alerts match the current filters',
      ),
    );
    expect(container.querySelector('.alert-list-summary')).toHaveTextContent('3 active for all bins');
    expect(screen.getByLabelText('Filter by bin')).toHaveValue('');
    expect(screen.getByLabelText('Filter by alert type')).toHaveValue('');
    expect(screen.getByLabelText('Filter by acknowledgement')).toHaveValue('all');
    expect(screen.getByRole('tab', { name: /Active/ })).toHaveAttribute('aria-selected', 'true');
    expect(within(screen.getByRole('list')).getAllByRole('listitem')).toHaveLength(3);
    expect(state.calls.some((call) => call.path === '/api/alerts' && call.search.includes('bin_id=BIN001'))).toBe(true);
  });

  it('paginates large alert sets with Next/Previous controls', async () => {
    const extras: Alert[] = Array.from({ length: 10 }, (_, index) => ({
      id: 100 + index,
      bin_id: 'BIN004',
      alert_type: 'CRITICAL',
      fill_percentage: 95,
      message: `Generated telemetry alert ${index + 1}`,
      acknowledged: false,
      acknowledged_at: null,
      resolved_at: null,
      created_at: new Date(Date.now() - (60 + index) * 60_000).toISOString(),
      is_active: true,
    }));
    const state = installMockApi({ alerts: [...fixtureAlerts, ...extras] });
    const { container } = renderApp('/alerts', { refreshMs: 0 });

    await waitFor(() =>
      expect(container.querySelector('.alert-list-summary')).toHaveTextContent(
        '13 alerts match the current filters',
      ),
    );
    expect(within(screen.getByRole('list')).getAllByRole('listitem')).toHaveLength(10);
    expect(paginationSummary()).toBe('Showing 1–10 of 13 alerts');
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: 'Next page' }));
    await waitFor(() => expect(paginationSummary()).toBe('Showing 11–13 of 13 alerts'));
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(within(screen.getByRole('list')).getAllByRole('listitem')).toHaveLength(3);
    expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled();
    expect(
      state.calls.some((call) => call.path === '/api/alerts' && call.search.includes('page=2')),
    ).toBe(true);

    await userEvent.click(screen.getByRole('button', { name: 'Previous page' }));
    await waitFor(() => expect(paginationSummary()).toBe('Showing 1–10 of 13 alerts'));
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
  });

  it('shows empty filter results, the global empty state and API errors with retry', async () => {
    const empty = installMockApi({ alerts: [] });
    const first = renderApp('/alerts', { refreshMs: 0 });
    expect(await screen.findByText('No active alerts')).toBeInTheDocument();
    expect(
      screen.getByText(/Nothing needs attention right now\. Threshold alerts are raised when fill crosses 50%, 80% or 90%/),
    ).toBeInTheDocument();
    first.unmount();

    installMockApi();
    const filtered = renderApp('/alerts?type=CRITICAL&bin_id=BIN002', { refreshMs: 0 });
    expect(await screen.findByText('No alerts match these filters')).toBeInTheDocument();
    await waitFor(() =>
      expect(filtered.container.querySelector('.alert-list-summary')).toHaveTextContent(
        '0 alerts match the current filters',
      ),
    );
    expect(screen.getAllByRole('button', { name: 'Reset filters' })).toHaveLength(2);
    await userEvent.click(screen.getAllByRole('button', { name: 'Reset filters' })[0]!);
    await waitFor(() =>
      expect(filtered.container.querySelector('.alert-list-summary')).toHaveTextContent(
        '3 alerts match the current filters',
      ),
    );
    filtered.unmount();

    const failing = installMockApi();
    failing.failKeys.add('GET /api/alerts');
    renderApp('/alerts', { refreshMs: 0 });
    expect(await screen.findByText('Simulated backend failure')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load this data');
    failing.failKeys.clear();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() =>
      expect(document.querySelector('.alert-list-summary')).toHaveTextContent(
        '3 alerts match the current filters',
      ),
    );
    expect(empty.alerts).toHaveLength(0);
  });
});

describe('Analytics page', () => {
  it('renders trends, comparison tables, predictions and their explicit states', async () => {
    installMockApi();
    const { container } = renderApp('/analytics', { refreshMs: 0 });

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Analytics & predictions' }),
    ).toBeInTheDocument();
    expect(await screen.findByText(/5 bins evaluated over a 24-hour lookback/)).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Simulated data (5 simulated, 0 hardware).');

    await screen.findByRole('heading', { name: 'Daily fill trend' });
    expect(screen.getByRole('heading', { name: 'Estimated waste generation' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Per-bin daily fill series' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Bin comparison' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Time-to-full predictions' })).toBeInTheDocument();
    expect(container.querySelectorAll('.chart-box')).toHaveLength(3);
    expect(
      screen.getByText(/statistical estimates, not machine learning and not guarantees/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Estimated time-to-full = remaining capacity \/ fill rate/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Estimated as the sum of positive day-over-day increases/)).toBeInTheDocument();
    expect(
      screen.getByText('Showing all active bins. Trends use valid sensor readings only; sensor-error events are excluded.'),
    ).toBeInTheDocument();

    const comparison = sectionByHeading('Bin comparison');
    await waitFor(() => expect(within(comparison).getAllByRole('row')).toHaveLength(6));
    expect(within(comparison).getByText('No valid readings')).toBeInTheDocument();
    const bin001Row = within(comparison).getByRole('link', { name: 'BIN001' }).closest('tr') as HTMLElement;
    expect(bin001Row).toHaveTextContent('Critical');
    expect(bin001Row).toHaveTextContent('88.1%');
    expect(bin001Row).toHaveTextContent('94.2%');
    expect(within(bin001Row).getByRole('progressbar', { name: /BIN001 average fill/ })).toHaveAttribute(
      'aria-valuenow',
      '88.1',
    );
    const bin004Row = within(comparison).getByRole('link', { name: 'BIN004' }).closest('tr') as HTMLElement;
    expect(bin004Row).toHaveTextContent('Normal');
    expect(bin004Row).toHaveTextContent('30.4%');
    expect(bin004Row).toHaveTextContent('32.5%');

    const predictionsSection = sectionByHeading('Time-to-full predictions');
    const cards = await within(predictionsSection).findAllByRole('article');
    expect(cards).toHaveLength(5);

    expect(cards[0]).toHaveTextContent('BIN001');
    expect(cards[0]).toHaveTextContent('1.4 h');
    expect(cards[0]).toHaveTextContent('Predicted');
    expect(cards[0]).toHaveTextContent('4.20 pp/h');
    expect(cards[0]).toHaveTextContent('5.8%');
    expect(cards[0]).toHaveTextContent('High');
    expect(cards[0]).toHaveTextContent('Prediction only — confirm with the next sensor readings before scheduling collection.');
    expect(cards[1]).toHaveTextContent('BIN002');
    expect(cards[1]).toHaveTextContent('3.0 h');
    expect(cards[1]).toHaveTextContent('Medium');

    expect(cards[2]).toHaveTextContent('BIN003');
    expect(cards[2]).toHaveTextContent('Not filling');
    expect(cards[2]).toHaveTextContent('Fill rate is zero or decreasing');
    expect(cards[2]).not.toHaveTextContent('Prediction only');

    expect(cards[3]).toHaveTextContent('BIN004');
    expect(cards[3]).toHaveTextContent('Insufficient data');
    expect(cards[3]).toHaveTextContent('Needs at least 3 valid readings');

    expect(cards[4]).toHaveTextContent('BIN005');
    expect(cards[4]).toHaveTextContent('No data');
    expect(cards[4]).toHaveTextContent('No valid fill reading in the window');
  });

  it('re-queries trends and predictions when the controls change', async () => {
    const state = installMockApi();
    const { container } = renderApp('/analytics', { refreshMs: 0 });
    expect(await screen.findByText(/5 bins evaluated over a 24-hour lookback/)).toBeInTheDocument();

    const periodSelect = screen.getByLabelText(/Trend period/);
    expect(periodSelect).toHaveValue('7');
    await userEvent.selectOptions(periodSelect, '30');
    expect(
      await screen.findByText('Average, minimum and maximum fill per day over the last 30 days.'),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        state.calls.some(
          (call) =>
            call.path === '/api/analytics/fill-trends' && call.search === '?days=30',
        ),
      ).toBe(true),
    );

    const controls = screen.getByRole('region', { name: 'Analytics controls' });
    const binSelect = within(controls).getByLabelText(/^Bin/);
    expect(binSelect).toHaveValue('');
    await userEvent.selectOptions(binSelect, 'BIN001');
    expect(
      await screen.findByText('Showing BIN001 (Central Market - North Gate).'),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/1 bin evaluated over a 24-hour lookback/),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        state.calls.some(
          (call) =>
            call.path === '/api/analytics/fill-trends' &&
            call.search === '?days=30&bin_id=BIN001',
        ),
      ).toBe(true),
    );
    expect(
      state.calls.some(
        (call) =>
          call.path === '/api/analytics/predictions' &&
          call.search === '?window_hours=24&bin_id=BIN001',
      ),
    ).toBe(true);
    expect(screen.getAllByRole('article')).toHaveLength(1);

    const windowSelect = screen.getByLabelText(/Prediction lookback/);
    expect(windowSelect).toHaveValue('24');
    await userEvent.selectOptions(windowSelect, '48');
    expect(
      await screen.findByText(/1 bin evaluated over a 48-hour lookback/),
    ).toBeInTheDocument();
    expect(
      state.calls.some(
        (call) =>
          call.path === '/api/analytics/predictions' &&
          call.search === '?window_hours=48&bin_id=BIN001',
      ),
    ).toBe(true);
    expect(screen.getByRole('article')).toHaveTextContent('48 h');
    expect(container.querySelector('.control-bar')).toHaveTextContent('Prediction lookback');
  });

  it('shows trend API errors with retry while keeping predictions visible', async () => {
    const state = installMockApi();
    state.failKeys.add('GET /api/analytics/fill-trends');
    renderApp('/analytics', { refreshMs: 0 });

    expect(await screen.findByText('Simulated backend failure')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load this data');
    // Predictions load independently and stay on screen.
    expect(await screen.findByText(/5 bins evaluated over a 24-hour lookback/)).toBeInTheDocument();
    expect(screen.getAllByRole('article')).toHaveLength(5);

    state.failKeys.clear();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { name: 'Daily fill trend' })).toBeInTheDocument();
    expect(
      state.calls.filter((call) => call.path === '/api/analytics/fill-trends').length,
    ).toBeGreaterThanOrEqual(2);
  });

  it('renders empty analytics states for a network without historical data', async () => {
    installMockApi({
      trends: {
        ...fixtureTrends,
        daily_trends: [],
        bin_series: [],
        daily_waste_generation: [],
        bin_comparison: [],
      },
      predictions: { ...fixturePredictions, predictions: [] },
    });
    renderApp('/analytics', { refreshMs: 0 });

    expect(await screen.findByText('No trend data in this period')).toBeInTheDocument();
    expect(screen.getByText('No waste-generation estimate available')).toBeInTheDocument();
    expect(screen.getByText('No per-bin series available')).toBeInTheDocument();
    expect(screen.getByText('No bins to compare')).toBeInTheDocument();
    expect(await screen.findByText(/0 bins evaluated over a 24-hour lookback/)).toBeInTheDocument();
    expect(screen.getByText('No predictions to show')).toBeInTheDocument();
    expect(document.querySelectorAll('.chart-box')).toHaveLength(0);
    expect(fixtureReadings.length).toBeGreaterThan(0);
  });
});

describe('Collection planning page', () => {
  it('renders routes, stop priorities and the distance-method caveat', async () => {
    installMockApi();
    renderApp('/planning', { refreshMs: 0 });

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Collection planning' }),
    ).toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: /RT-00001/ }));

    expect(await screen.findByRole('table')).toBeInTheDocument();
    expect(screen.getByText(/straight-line \(Haversine\) distances/i)).toBeInTheDocument();
    expect(screen.getByText(/Urgent .* 82/)).toBeInTheDocument();
    expect(screen.getByText(/High .* 61/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /View on map/ })).toHaveAttribute(
      'href',
      '/map?route=1',
    );
  });

  it('plans a route from the modal and selects it', async () => {
    const state = installMockApi();
    renderApp('/planning', { refreshMs: 0 });
    await screen.findByText('RT-00001');

    await userEvent.click(screen.getByRole('button', { name: /^Plan route$/ }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /Plan route/ }));

    await waitFor(() =>
      expect(findCalls(state, 'POST', '/api/collection-routes')).toHaveLength(1),
    );
    expect(state.routes).toHaveLength(2);
    expect((await screen.findAllByText('RT-00002')).length).toBeGreaterThan(0);
  });

  it('starts a route and records a collected stop', async () => {
    const state = installMockApi();
    renderApp('/planning', { refreshMs: 0 });
    await userEvent.click(await screen.findByRole('button', { name: /RT-00001/ }));

    await userEvent.click(await screen.findByRole('button', { name: /Start route/ }));
    await waitFor(() => expect(state.routes[0]!.status).toBe('IN_PROGRESS'));

    const collectButtons = await screen.findAllByRole('button', { name: /Collect/ });
    await userEvent.click(collectButtons[0]!);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Confirm collection' }));

    await waitFor(() =>
      expect(findCalls(state, 'POST', '/api/collection-routes/1/stops/1/collect')).toHaveLength(1),
    );
    await waitFor(() => expect(state.routes[0]!.stops[0]!.status).toBe('COLLECTED'));
    expect(state.collections.length).toBeGreaterThan(0);
  });

  it('registers a vehicle and deactivates a crew from the fleet tab', async () => {
    const state = installMockApi();
    renderApp('/planning', { refreshMs: 0 });

    await userEvent.click(await screen.findByRole('tab', { name: /Fleet/ }));
    await userEvent.type(screen.getByLabelText('Vehicle code'), 'TRUCK-9');
    await userEvent.type(screen.getByLabelText('Name'), 'Night truck');
    await userEvent.click(screen.getByRole('button', { name: /Add vehicle/ }));

    await waitFor(() => expect(findCalls(state, 'POST', '/api/vehicles')).toHaveLength(1));
    await waitFor(() =>
      expect(state.vehicles.some((vehicle) => vehicle.vehicle_code === 'TRUCK-9')).toBe(true),
    );

    await userEvent.click(screen.getByRole('button', { name: 'Deactivate' }));
    await waitFor(() => expect(state.crews[0]!.active).toBe(false));
  });

  it('generates a route from a schedule', async () => {
    const state = installMockApi();
    renderApp('/planning', { refreshMs: 0 });

    await userEvent.click(await screen.findByRole('tab', { name: /Schedules/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Generate route' }));

    await waitFor(() =>
      expect(findCalls(state, 'POST', '/api/collection-schedules/1/routes')).toHaveLength(1),
    );
    await waitFor(() => expect(state.routes).toHaveLength(2));
    expect(state.routes[0]!.schedule_id).toBe(1);
  });
});

describe('Bin lifecycle', () => {
  it('shows inactive bins only when the inactive filter is enabled', async () => {
    installMockApi({
      bins: [
        ...fixtureBins,
        { ...fixtureBins[0]!, id: 99, bin_id: 'BIN099', active_status: false },
      ],
    });
    renderApp('/bins', { refreshMs: 0 });

    await screen.findAllByText('BIN001');
    expect(screen.queryByText('BIN099')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('checkbox', { name: /Include inactive/ }));
    expect(await screen.findByText('BIN099')).toBeInTheDocument();
    expect(screen.getAllByText('Inactive').length).toBeGreaterThan(0);
  });

  it('edits bin metadata from the detail page', async () => {
    const state = installMockApi();
    renderApp('/bins/BIN001', { refreshMs: 0 });

    await userEvent.click(await screen.findByRole('button', { name: /Edit bin/ }));
    const dialog = await screen.findByRole('dialog');
    const locationInput = within(dialog).getByLabelText('Location / name');
    await userEvent.clear(locationInput);
    await userEvent.type(locationInput, 'Updated market gate');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));

    await waitFor(() => expect(findCalls(state, 'PATCH', '/api/bins/BIN001')).toHaveLength(1));
    expect((await screen.findAllByText('Updated market gate')).length).toBeGreaterThan(0);
  });

  it('deactivates a bin after confirmation and shows the inactive state', async () => {
    const state = installMockApi();
    renderApp('/bins/BIN001', { refreshMs: 0 });

    await userEvent.click(await screen.findByRole('button', { name: /^Deactivate$/ }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Deactivate bin' }));

    await waitFor(() => expect(findCalls(state, 'PATCH', '/api/bins/BIN001')).toHaveLength(1));
    expect(await screen.findByText(/This bin is inactive/)).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: /^Activate$/ })).toBeInTheDocument();
    expect(state.bins.find((bin) => bin.bin_id === 'BIN001')!.active_status).toBe(false);
  });

  it('refuses to delete a bin with history and shows the API reason', async () => {
    installMockApi();
    renderApp('/bins/BIN001', { refreshMs: 0 });

    await userEvent.click(await screen.findByRole('button', { name: /^Delete$/ }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete bin permanently' }));

    expect(
      await within(dialog).findByText(/cannot be deleted because it has dependent records/),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Deactivate it instead/)).toBeInTheDocument();
  });
});
