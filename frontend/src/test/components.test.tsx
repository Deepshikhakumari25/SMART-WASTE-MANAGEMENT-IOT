import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { DataModeBadge, DataModeBanner } from '../components/DataModeBadge';
import { FillBar } from '../components/FillBar';
import { Modal } from '../components/Modal';
import { PageHeader } from '../components/PageHeader';
import { Pagination } from '../components/Pagination';
import { PredictionStateBadge } from '../components/PredictionStateBadge';
import { EmptyState, ErrorState, LoadingState, Notice } from '../components/StateViews';
import { AlertTypeBadge, SensorBadge, StatusBadge } from '../components/StatusBadge';
import { STATUS_ORDER } from '../utils/format';

describe('StatusBadge family', () => {
  it('renders a readable label for every fill status', () => {
    render(
      <div>
        {STATUS_ORDER.map((status) => (
          <StatusBadge key={status} status={status} />
        ))}
      </div>,
    );
    expect(screen.getByText('Normal')).toBeInTheDocument();
    expect(screen.getByText('Monitor')).toBeInTheDocument();
    expect(screen.getByText('Almost full')).toBeInTheDocument();
    expect(screen.getByText('Critical')).toBeInTheDocument();
    expect(screen.getByText('Offline')).toBeInTheDocument();
  });

  it('keeps an accessible label in compact mode', () => {
    render(<StatusBadge status="CRITICAL" compact />);
    expect(screen.getByText('Critical')).toHaveClass('sr-only');
  });

  it('renders alert type badges and sensor badges', () => {
    render(
      <div>
        <AlertTypeBadge type="CRITICAL" />
        <AlertTypeBadge type="SENSOR_ERROR" />
        <SensorBadge status="OK" />
        <SensorBadge status="NO_ECHO" />
      </div>,
    );
    expect(screen.getByText('Critical')).toBeInTheDocument();
    expect(screen.getByText('Sensor error')).toBeInTheDocument();
    expect(screen.getByText('OK')).toHaveClass('sensor-ok');
    expect(screen.getByText('No echo')).toHaveClass('sensor-error');
  });
});

describe('FillBar', () => {
  it('exposes progressbar semantics and clamps the visual width', () => {
    const { container } = render(<FillBar value={94.24} status="CRITICAL" label="BIN001 fill" />);
    const bar = screen.getByRole('progressbar', { name: 'BIN001 fill: 94.2%' });
    expect(bar).toHaveAttribute('aria-valuenow', '94.2');
    expect(bar).toHaveAttribute('aria-valuemin', '0');
    expect(bar).toHaveAttribute('aria-valuemax', '100');
    expect(screen.getByText('94.2%')).toBeInTheDocument();
    expect(container.querySelector('.fill-bar-fill')).toHaveStyle({ width: '94.24%' });

    const over = render(<FillBar value={140} status="CRITICAL" showValue={false} />);
    expect(over.container.querySelector('.fill-bar-fill')).toHaveStyle({ width: '100%' });
  });

  it('renders an explicit unknown state instead of 0% for null fills', () => {
    const { container } = render(<FillBar value={null} status="OFFLINE" />);
    const bar = screen.getByRole('progressbar');
    expect(bar).not.toHaveAttribute('aria-valuenow');
    expect(bar).toHaveAttribute('aria-valuetext', 'No valid reading');
    expect(screen.getByText('No valid reading')).toBeInTheDocument();
    expect(container.querySelector('.fill-bar-unknown')).not.toBeNull();
  });
});

describe('Pagination', () => {
  function Harness({ pages = 3, total = 25, pageSize = 10 }: { pages?: number; total?: number; pageSize?: number }) {
    const [page, setPage] = useState(1);
    return (
      <>
        <Pagination page={page} pages={pages} total={total} pageSize={pageSize} onPageChange={setPage} itemLabel="alerts" />
        <span data-testid="current">current {page}</span>
      </>
    );
  }

  it('moves between pages and disables out-of-range buttons', async () => {
    render(<Harness />);
    expect(screen.getByText(/Showing/)).toHaveTextContent('Showing 1–10 of 25 alerts');
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(screen.getByTestId('current')).toHaveTextContent('current 2');
    expect(screen.getByText('Page 2 of 3')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled();
    expect(screen.getByText(/Showing/)).toHaveTextContent('Showing 21–25 of 25 alerts');
  });

  it('renders nothing when there are no items', () => {
    const { container } = render(
      <Pagination page={1} pages={0} total={0} pageSize={10} onPageChange={() => {}} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe('Modal', () => {
  function ModalHarness() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Open modal
        </button>
        <Modal
          open={open}
          title="Record collection"
          description="Resets active alerts"
          onClose={() => setOpen(false)}
          footer={<button type="button">Save</button>}
        >
          <label>
            Notes
            <input />
          </label>
        </Modal>
      </>
    );
  }

  it('opens as an accessible dialog, focuses the first field, and closes with Escape', async () => {
    render(<ModalHarness />);
    await userEvent.click(screen.getByRole('button', { name: 'Open modal' }));
    const dialog = screen.getByRole('dialog', { name: 'Record collection' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveAccessibleDescription('Resets active alerts');
    await waitFor(() => expect(screen.getByLabelText('Notes')).toHaveFocus());
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('closes when the backdrop or close button is clicked', async () => {
    const { container } = render(<ModalHarness />);
    await userEvent.click(screen.getByRole('button', { name: 'Open modal' }));
    await userEvent.click(screen.getByRole('button', { name: 'Close dialog' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Open modal' }));
    const backdrop = container.ownerDocument.querySelector('.modal-backdrop') as HTMLElement;
    await userEvent.click(backdrop);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('state views and notices', () => {
  it('renders loading, empty and notice variants', () => {
    render(
      <div>
        <LoadingState label="Loading things…" />
        <EmptyState title="Nothing here" message="Add some data." action={<button type="button">Add</button>} />
        <Notice tone="success">Saved</Notice>
        <Notice tone="warning">Careful</Notice>
        <Notice tone="danger">Failed</Notice>
        <DataModeBadge mode="simulation" />
        <DataModeBadge mode="hardware" />
        <DataModeBadge mode="mixed" />
        <PredictionStateBadge state="PREDICTED" />
        <PredictionStateBadge state="INSUFFICIENT_DATA" />
      </div>,
    );
    expect(screen.getAllByRole('status').length).toBeGreaterThanOrEqual(3);
    expect(screen.getByText('Loading things…')).toBeInTheDocument();
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
    expect(screen.getByText('Saved')).toBeInTheDocument();
    expect(screen.getByText('Careful')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(screen.getByText('Simulated data')).toBeInTheDocument();
    expect(screen.getByText('Hardware data')).toBeInTheDocument();
    expect(screen.getByText('Mixed data')).toBeInTheDocument();
    expect(screen.getByText('Predicted')).toBeInTheDocument();
    expect(screen.getByText('Insufficient data')).toBeInTheDocument();
  });

  it('shows a retry button on errors and a network hint for unreachable backends', async () => {
    const onRetry = vi.fn();
    render(<ErrorState message="Could not reach the backend API. Check that the backend is running." onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Backend unreachable');
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    const second = render(<ErrorState message="Validation failed" title="Bad request" compact />);
    expect(within(second.container).getByRole('alert')).toHaveTextContent('Bad request');
    expect(within(second.container).getByRole('alert')).toHaveTextContent('Validation failed');
  });

  it('labels simulated and mixed data clearly in banners and hides the banner for hardware', () => {
    const { container, rerender } = render(
      <DataModeBanner mode="simulation" simulatedBins={5} hardwareBins={0} />,
    );
    expect(screen.getByRole('note')).toHaveTextContent('Simulated data (5 simulated, 0 hardware)');
    expect(screen.getByRole('note')).toHaveTextContent('not measured by physical bins');

    rerender(<DataModeBanner mode="mixed" simulatedBins={3} hardwareBins={2} />);
    expect(screen.getByRole('note')).toHaveTextContent('Mixed data (3 simulated, 2 hardware)');

    rerender(<DataModeBanner mode="hardware" simulatedBins={0} hardwareBins={5} />);
    expect(container.querySelector('[role="note"]')).toBeNull();
  });

  it('renders page headers with actions and eyebrow', () => {
    render(
      <PageHeader
        eyebrow="Registry"
        title="All bins"
        subtitle="Every registered bin"
        actions={<button type="button">Refresh</button>}
      />,
    );
    expect(screen.getByRole('heading', { level: 1, name: 'All bins' })).toBeInTheDocument();
    expect(screen.getByText('Registry')).toBeInTheDocument();
    expect(screen.getByText('Every registered bin')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument();
  });
});
