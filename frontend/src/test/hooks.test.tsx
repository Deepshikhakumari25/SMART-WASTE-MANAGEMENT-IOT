import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import {
  DEFAULT_REFRESH_MS,
  REFRESH_OPTIONS,
  STORAGE_KEY,
  SettingsProvider,
  useSettings,
} from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';

interface ProbeProps {
  loader: (signal: AbortSignal) => Promise<string>;
  refreshMs: number;
  deps?: readonly unknown[];
}

function ResourceProbe({ loader, refreshMs, deps = [] }: ProbeProps) {
  const resource = useResource(loader, refreshMs, deps);
  return (
    <div>
      <span data-testid="value">
        {resource.loading ? 'loading' : resource.data ?? 'empty'}
      </span>
      <span data-testid="error">{resource.error ?? ''}</span>
      <span data-testid="refreshing">{resource.refreshing ? 'yes' : 'no'}</span>
      <span data-testid="updated">{resource.lastUpdatedAt ? 'set' : 'unset'}</span>
      <button type="button" onClick={resource.refresh}>
        refresh
      </button>
    </div>
  );
}

function SettingsProbe() {
  const settings = useSettings();
  return (
    <div>
      <span data-testid="refresh-ms">{settings.refreshMs}</span>
      <span data-testid="refresh-label">{settings.refreshLabel}</span>
      <button type="button" onClick={() => settings.setRefreshMs(10000)}>
        ten
      </button>
      <button type="button" onClick={() => settings.setRefreshMs(12345)}>
        invalid
      </button>
      <button type="button" onClick={settings.resetSettings}>
        reset
      </button>
    </div>
  );
}

describe('useResource', () => {
  it('loads data, exposes timestamps and clears loading state', async () => {
    const loader = vi.fn().mockResolvedValue('hello');
    render(<ResourceProbe loader={loader} refreshMs={0} />);
    expect(screen.getByTestId('value')).toHaveTextContent('loading');
    await waitFor(() => expect(screen.getByTestId('value')).toHaveTextContent('hello'));
    expect(screen.getByTestId('updated')).toHaveTextContent('set');
    expect(loader).toHaveBeenCalledTimes(1);
    expect(loader.mock.calls[0]![0]).toBeInstanceOf(AbortSignal);
  });

  it('shows an error and recovers through refresh()', async () => {
    const loader = vi
      .fn()
      .mockRejectedValueOnce(new Error('Temporary failure'))
      .mockResolvedValueOnce('recovered');
    render(<ResourceProbe loader={loader} refreshMs={0} />);
    await waitFor(() => expect(screen.getByTestId('error')).toHaveTextContent('Temporary failure'));
    expect(screen.getByTestId('value')).toHaveTextContent('empty');

    await userEvent.click(screen.getByRole('button', { name: 'refresh' }));
    await waitFor(() => expect(screen.getByTestId('value')).toHaveTextContent('recovered'));
    expect(screen.getByTestId('error')).toHaveTextContent('');
    expect(loader).toHaveBeenCalledTimes(2);
  });

  it('keeps previous data visible when a later refresh fails', async () => {
    const loader = vi
      .fn()
      .mockResolvedValueOnce('first')
      .mockRejectedValueOnce(new Error('Second call failed'));
    render(<ResourceProbe loader={loader} refreshMs={0} />);
    await waitFor(() => expect(screen.getByTestId('value')).toHaveTextContent('first'));
    await userEvent.click(screen.getByRole('button', { name: 'refresh' }));
    await waitFor(() => expect(screen.getByTestId('error')).toHaveTextContent('Second call failed'));
    expect(screen.getByTestId('value')).toHaveTextContent('first');
  });

  it('aborts the in-flight request on unmount', async () => {
    let capturedSignal: AbortSignal | null = null;
    const pending: { reject?: (reason: unknown) => void } = {};
    const loader = (signal: AbortSignal) => {
      capturedSignal = signal;
      return new Promise<string>((_resolve, reject) => {
        pending.reject = reject;
      });
    };
    const { unmount } = render(<ResourceProbe loader={loader} refreshMs={0} />);
    expect(capturedSignal).not.toBeNull();
    expect(capturedSignal!.aborted).toBe(false);
    unmount();
    expect(capturedSignal!.aborted).toBe(true);
    pending.reject?.(new DOMException('Aborted', 'AbortError'));
  });

  it('polls on the configured interval and pauses while the tab is hidden', async () => {
    vi.useFakeTimers();
    let counter = 0;
    const loader = vi.fn(async () => {
      counter += 1;
      return `value-${counter}`;
    });
    render(<ResourceProbe loader={loader} refreshMs={3000} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByTestId('value')).toHaveTextContent('value-1');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(screen.getByTestId('value')).toHaveTextContent('value-2');

    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(loader).toHaveBeenCalledTimes(2);

    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(screen.getByTestId('value')).toHaveTextContent('value-3');
  });

  it('does not poll when refreshMs is 0', async () => {
    vi.useFakeTimers();
    const loader = vi.fn().mockResolvedValue('static');
    render(<ResourceProbe loader={loader} refreshMs={0} />);
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(loader).toHaveBeenCalledTimes(1);
  });

  it('reloads when dependencies change', async () => {
    const loader = vi.fn().mockResolvedValue('x');
    const { rerender } = render(<ResourceProbe loader={loader} refreshMs={0} deps={['a']} />);
    await waitFor(() => expect(loader).toHaveBeenCalledTimes(1));
    rerender(<ResourceProbe loader={loader} refreshMs={0} deps={['b']} />);
    await waitFor(() => expect(loader).toHaveBeenCalledTimes(2));
    rerender(<ResourceProbe loader={loader} refreshMs={0} deps={['b']} />);
    expect(loader).toHaveBeenCalledTimes(2);
  });
});

describe('SettingsContext', () => {
  it('starts with the default interval and persists changes to localStorage', async () => {
    render(
      <SettingsProvider>
        <SettingsProbe />
      </SettingsProvider>,
    );
    expect(screen.getByTestId('refresh-ms')).toHaveTextContent(String(DEFAULT_REFRESH_MS));
    expect(screen.getByTestId('refresh-label')).toHaveTextContent('Every 5 seconds');
    expect(JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? '{}')).toEqual({
      refreshMs: DEFAULT_REFRESH_MS,
    });

    await userEvent.click(screen.getByRole('button', { name: 'ten' }));
    expect(screen.getByTestId('refresh-ms')).toHaveTextContent('10000');
    expect(screen.getByTestId('refresh-label')).toHaveTextContent('Every 10 seconds');
    expect(JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? '{}')).toEqual({
      refreshMs: 10000,
    });

    await userEvent.click(screen.getByRole('button', { name: 'reset' }));
    expect(screen.getByTestId('refresh-ms')).toHaveTextContent('5000');
  });

  it('ignores intervals that are not offered in the UI', async () => {
    render(
      <SettingsProvider>
        <SettingsProbe />
      </SettingsProvider>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'invalid' }));
    expect(screen.getByTestId('refresh-ms')).toHaveTextContent('5000');
  });

  it('reads a stored interval and falls back safely for malformed storage', () => {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ refreshMs: 30000 }));
    const first = render(
      <SettingsProvider>
        <SettingsProbe />
      </SettingsProvider>,
    );
    expect(screen.getByTestId('refresh-label')).toHaveTextContent('Every 30 seconds');
    first.unmount();

    window.localStorage.setItem(STORAGE_KEY, '{not-json');
    render(
      <SettingsProvider>
        <SettingsProbe />
      </SettingsProvider>,
    );
    expect(screen.getByTestId('refresh-ms')).toHaveTextContent('5000');
  });

  it('labels paused mode explicitly and offers all documented options', () => {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ refreshMs: 0 }));
    render(
      <SettingsProvider>
        <SettingsProbe />
      </SettingsProvider>,
    );
    expect(screen.getByTestId('refresh-label')).toHaveTextContent('Paused');
    expect(REFRESH_OPTIONS.map((option) => option.value)).toEqual([3000, 5000, 10000, 30000, 0]);
  });

  it('throws when useSettings is used outside the provider', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(() => render(<SettingsProbe />)).toThrow(/SettingsProvider/);
    spy.mockRestore();
  });
});
