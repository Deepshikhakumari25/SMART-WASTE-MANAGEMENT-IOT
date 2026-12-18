import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiBaseUrl, apiGet, apiPost, buildQuery, getErrorMessage, request } from '../api/client';
import {
  acknowledgeAlert,
  createBin,
  createCollection,
  getHealth,
  listAlerts,
  listBins,
  listReadings,
} from '../api/endpoints';
import { installMockApi } from './mockApi';

function mockFetchOnce(response: Response) {
  const spy = vi.fn().mockResolvedValue(response);
  vi.stubGlobal('fetch', spy);
  return spy;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('buildQuery', () => {
  it('omits empty values and encodes the rest', () => {
    expect(buildQuery({ a: 1, b: 'x y', c: undefined, d: null, e: '', f: false })).toBe(
      '?a=1&b=x+y&f=false',
    );
  });

  it('returns an empty string when nothing is provided', () => {
    expect(buildQuery()).toBe('');
    expect(buildQuery({ a: undefined })).toBe('');
  });
});

describe('apiBaseUrl', () => {
  it('defaults to the relative /api base and strips trailing slashes', () => {
    expect(apiBaseUrl()).toBe('/api');
    vi.stubEnv('VITE_API_URL', 'http://localhost:8010/api/');
    expect(apiBaseUrl()).toBe('http://localhost:8010/api');
    vi.stubEnv('VITE_API_URL', '   ');
    expect(apiBaseUrl()).toBe('/api');
  });
});

describe('request', () => {
  it('parses JSON and sends JSON bodies with headers', async () => {
    const spy = mockFetchOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    const result = await request<{ ok: boolean }>('/thing', { method: 'POST', body: { name: 'x' } });
    expect(result).toEqual({ ok: true });
    const [url, init] = spy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/thing');
    expect(init.method).toBe('POST');
    expect(init.body).toBe('{"name":"x"}');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
  });

  it('returns undefined for 204 responses', async () => {
    mockFetchOnce(new Response(null, { status: 204 }));
    await expect(apiPost('/no-content')).resolves.toBeUndefined();
  });

  it('maps string, array and object error details into readable ApiErrors', async () => {
    mockFetchOnce(new Response(JSON.stringify({ detail: 'Bin is already registered' }), { status: 409 }));
    await expect(apiGet('/bins')).rejects.toMatchObject({
      name: 'ApiError',
      status: 409,
      message: 'Bin is already registered',
    });

    mockFetchOnce(
      new Response(
        JSON.stringify({
          detail: [
            { loc: ['body', 'bin_depth_cm'], msg: 'Input should be greater than 0' },
            { loc: ['body', 'sensor_min_cm'], msg: 'Must be less than bin_depth_cm' },
          ],
        }),
        { status: 422 },
      ),
    );
    await expect(apiPost('/bins', {})).rejects.toMatchObject({
      status: 422,
      message: 'bin_depth_cm: Input should be greater than 0; sensor_min_cm: Must be less than bin_depth_cm',
    });

    mockFetchOnce(new Response(JSON.stringify({ detail: { code: 'X', reason: 'bad' } }), { status: 400 }));
    await expect(apiGet('/x')).rejects.toMatchObject({
      message: '{"code":"X","reason":"bad"}',
    });
  });

  it('uses a plain-text error body as the message and falls back for empty bodies', async () => {
    mockFetchOnce(new Response('upstream exploded', { status: 502, statusText: 'Bad Gateway' }));
    await expect(apiGet('/x')).rejects.toMatchObject({
      status: 502,
      message: 'upstream exploded',
    });

    mockFetchOnce(new Response(null, { status: 503, statusText: 'Service Unavailable' }));
    try {
      await apiGet('/x');
      expect.unreachable('expected apiGet to reject');
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).status).toBe(503);
      expect((error as ApiError).message).toBe('Request failed with status 503 (Service Unavailable)');
    }
  });

  it('converts network failures into a friendly ApiError and rethrows aborts', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(apiGet('/health')).rejects.toMatchObject({
      status: null,
      message: expect.stringContaining('Could not reach the backend API'),
    });

    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('Aborted', 'AbortError')));
    await expect(apiGet('/health')).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('describes unknown errors safely', () => {
    expect(getErrorMessage(new ApiError('boom', 500))).toBe('boom');
    expect(getErrorMessage(new Error('plain'))).toBe('plain');
    expect(getErrorMessage('weird')).toContain('unexpected error');
  });
});

describe('endpoint helpers', () => {
  it('builds query strings for bins, readings, alerts and collections', async () => {
    const state = installMockApi();
    await getHealth();
    const bins = await listBins({ status: 'CRITICAL', simulated: true, include_inactive: false });
    expect(bins.total).toBe(1);
    expect(bins.items[0]?.bin_id).toBe('BIN001');

    const readings = await listReadings({ bin_id: 'BIN001', valid_only: true, page: 1, page_size: 3 });
    expect(readings.items).toHaveLength(3);
    expect(readings.page_size).toBe(3);
    expect(readings.total).toBe(5);

    const alerts = await listAlerts({
      status: 'active',
      bin_id: 'BIN001',
      acknowledged: false,
      alert_type: 'CRITICAL',
      page: 1,
      page_size: 10,
    });
    expect(alerts.items).toHaveLength(1);
    expect(alerts.active_count).toBe(1);

    const acked = await acknowledgeAlert(1);
    expect(acked.acknowledged).toBe(true);

    const collections = await createCollection('BIN001', { collected_by: 'Crew 9', notes: 'Emptied' });
    expect(collections.source).toBe('manual');
    expect(collections.collected_by).toBe('Crew 9');

    const created = await createBin({
      bin_id: 'BIN900',
      location: 'Test Site',
      latitude: 12.9,
      longitude: 77.6,
      bin_depth_cm: 40,
      is_simulated: false,
    });
    expect(created.bin_id).toBe('BIN900');
    expect(created.is_simulated).toBe(false);
    expect(created.sensor_max_cm).toBe(45);

    const urls = state.calls.map((call) => `${call.method} ${call.path}${call.search}`);
    expect(urls).toContain('GET /api/health');
    expect(urls).toContain('GET /api/bins?status=CRITICAL&simulated=true');
    expect(urls).toContain('GET /api/readings?bin_id=BIN001&valid_only=true&page=1&page_size=3');
    expect(urls).toContain(
      'GET /api/alerts?bin_id=BIN001&status=active&acknowledged=false&alert_type=CRITICAL&page=1&page_size=10',
    );
    expect(urls).toContain('POST /api/alerts/1/acknowledge');
    expect(urls).toContain('POST /api/bins/BIN001/collections');
    expect(urls).toContain('POST /api/bins');
  });
});
