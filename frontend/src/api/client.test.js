import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { createHttpApi } from './client.js';
import { ApiError, friendlyError } from './errors.js';

function jsonResponse(status, body) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function fakeFetch(responses) {
  const calls = [];
  const impl = async (url, init) => {
    calls.push({ url: new URL(url), init });
    const next = responses.shift();
    if (next instanceof Error) throw next;
    return next;
  };
  return { impl, calls };
}

const baseUrl = 'http://127.0.0.1:8000';

describe('createHttpApi', () => {
  it('gắn Bearer token và bỏ tham số rỗng', async () => {
    const { impl, calls } = fakeFetch([jsonResponse(200, rest.node_status)]);
    const api = createHttpApi({ baseUrl, token: 'dev-home-h01', fetchImpl: impl });

    const status = await api.getNodeStatus('N01');

    expect(status.online).toBe(true);
    expect(calls[0].url.pathname).toBe('/api/v1/nodes/N01/status');
    expect(calls[0].init.headers.Authorization).toBe('Bearer dev-home-h01');
  });

  it('đọc hết các trang theo next_cursor và giữ bộ lọc', async () => {
    const reading = rest.readings.items[0];
    const { impl, calls } = fakeFetch([
      jsonResponse(200, { items: [reading], next_cursor: 'c2' }),
      jsonResponse(200, { items: [{ ...reading, seq: 121 }], next_cursor: null }),
    ]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });

    const result = await api.listReadings({ node_id: 'N01', from: '2026-11-26T00:00:00Z', to: undefined });

    expect(result.items.map((r) => r.seq)).toEqual([120, 121]);
    expect(result.truncated).toBe(false);
    expect(calls).toHaveLength(2);
    expect(calls[0].url.searchParams.get('cursor')).toBeNull();
    expect(calls[1].url.searchParams.get('cursor')).toBe('c2');
    for (const call of calls) {
      expect(call.url.searchParams.get('node_id')).toBe('N01');
      expect(call.url.searchParams.get('limit')).toBe('500');
      expect(call.url.searchParams.has('to')).toBe(false);
    }
  });

  it('chuẩn hóa lỗi theo {"error": {code, message}}', async () => {
    const { impl } = fakeFetch([jsonResponse(404, rest.no_reading_error)]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });

    const error = await api.getLatest('N09').catch((e) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(404);
    expect(error.code).toBe('NO_READING');
    expect(friendlyError(error)).toBe('Nút chưa có bản ghi nào.');
  });

  it('lỗi không có body JSON vẫn có mã HTTP', async () => {
    const { impl } = fakeFetch([{ ok: false, status: 502, json: async () => { throw new SyntaxError(); } }]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });

    const error = await api.health().catch((e) => e);

    expect(error.code).toBe('HTTP_ERROR');
    expect(error.status).toBe(502);
  });

  it('mất kết nối thành NETWORK_ERROR', async () => {
    const { impl } = fakeFetch([new TypeError('Failed to fetch')]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });

    const error = await api.listNodes('H01').catch((e) => e);

    expect(error.code).toBe('NETWORK_ERROR');
    expect(friendlyError(error)).toMatch(/uvicorn/);
  });

  it('mã hóa ID trong đường dẫn', async () => {
    const { impl, calls } = fakeFetch([jsonResponse(200, {})]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });

    await api.getEvent('E 1/2');

    expect(calls[0].url.pathname).toBe('/api/v1/events/E%201%2F2');
  });
});
