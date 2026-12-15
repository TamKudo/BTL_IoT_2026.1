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
  it('aborting pagination prevents the next page and preserves cancellation', async () => {
    const controller = new AbortController();
    const calls = [];
    const api = createHttpApi({ baseUrl, token: 'test', fetchImpl: async (url) => {
      calls.push(url);
      controller.abort();
      return jsonResponse(200, { items: [], next_cursor: 'should-not-load' });
    } });
    await expect(api.listNodes('H01', { signal: controller.signal })).rejects.toMatchObject({ name: 'AbortError' });
    expect(calls).toHaveLength(1);
    await expect(api.listEvents({}, { signal: controller.signal })).rejects.toMatchObject({ name: 'AbortError' });
    expect(calls).toHaveLength(1);
  });
  it('label POST/PATCH đúng public path, Bearer, body và idempotency/revision', async () => {
    const { impl, calls } = fakeFetch([jsonResponse(201, rest.label_create_response), jsonResponse(200, rest.label_patch_response)]);
    const api = createHttpApi({ baseUrl, token: 'test', fetchImpl: impl });
    await api.createLabel(rest.label_create_request, 'create-key');
    await api.patchLabel('label/id', { revision: 1, details: null });
    expect(calls[0].url.pathname).toBe('/api/v1/labels');
    expect(calls[0].init.method).toBe('POST');
    expect(calls[0].init.headers).toMatchObject({ Authorization: 'Bearer test', 'Idempotency-Key': 'create-key', 'Content-Type': 'application/json' });
    expect(JSON.parse(calls[0].init.body)).toEqual(rest.label_create_request);
    expect(calls[1].url.pathname).toBe('/api/v1/labels/label%2Fid');
    expect(calls[1].init.method).toBe('PATCH');
    expect(JSON.parse(calls[1].init.body)).toEqual({ revision: 1, details: null });
    expect(calls[1].init.headers.Authorization).toBe('Bearer test');
  });
  it('label conflict preserves 409 and Backend error', async () => {
    const { impl } = fakeFetch([jsonResponse(409, { error: { code: 'CONFLICT', message: 'Revision changed' } })]);
    const api = createHttpApi({ baseUrl, token: 'test', fetchImpl: impl });
    await expect(api.patchLabel('id', { revision: 1, details: 'x' })).rejects.toMatchObject({ status: 409, code: 'CONFLICT', message: 'Revision changed' });
  });
  it('weekly report sends only supported scope and retains AbortSignal', async () => {
    const { impl, calls } = fakeFetch([jsonResponse(200, rest.weekly_report)]);
    const api = createHttpApi({ baseUrl, token: 'test', fetchImpl: impl });
    const controller = new AbortController();
    await api.getWeeklyReport({ home_id: 'H01', room_id: 'R01', week_start: '2026-11-23' }, { signal: controller.signal });
    expect(calls[0].url.pathname).toBe('/api/v1/reports/weekly');
    expect(Object.fromEntries(calls[0].url.searchParams)).toEqual({ home_id: 'H01', room_id: 'R01', week_start: '2026-11-23' });
    expect(calls[0].init.signal).toBe(controller.signal);
  });
  it('POST confirmation công khai có Bearer, JSON và Idempotency-Key; giữ false', async () => {
    const response = { prediction_id: 'p', event_id: 'e', confirmation: { answer: false } };
    const { impl, calls } = fakeFetch([jsonResponse(201, response)]);
    const api = createHttpApi({ baseUrl, token: 'test', fetchImpl: impl });
    await expect(api.submitPredictionConfirmation('p', { answer: false }, 'uuid-one')).resolves.toEqual(response);
    expect(calls).toHaveLength(1);
    const call = calls[0];
    expect(call.url.pathname).toBe('/api/v1/predictions/p/confirmation');
    expect(call.init.method).toBe('POST');
    expect(call.init.headers).toMatchObject({ Authorization: 'Bearer test', 'Content-Type': 'application/json', 'Idempotency-Key': 'uuid-one' });
    expect(JSON.parse(call.init.body)).toEqual({ answer: false });
    expect(call.url.pathname).not.toContain('/internal/');
  });
  it.each([[400, 'VALIDATION_ERROR'], [401, 'UNAUTHENTICATED'], [403, 'FORBIDDEN'], [409, 'CONFLICT'], [503, 'SERVICE_UNAVAILABLE']])('POST lỗi %s giữ đúng code', async (status, code) => {
    const { impl, calls } = fakeFetch([jsonResponse(status, { error: { code, message: 'error' } })]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });
    await expect(api.submitPredictionConfirmation('p', { answer: 0 }, 'uuid')).rejects.toMatchObject({ status, code });
    expect(calls).toHaveLength(1);
  });
  it('History lấy đúng một trang, giữ nguyên next_cursor và signal', async () => {
    const body = { items: [], next_cursor: 'opaque+/==' };
    const { impl, calls } = fakeFetch([jsonResponse(200, body), jsonResponse(200, { items: [], next_cursor: null })]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });
    const filters = { home_id: 'home', room_id: 'room', node_id: 'node', from: '2026-11-26T01:00:00Z', to: '2026-11-26T02:00:00Z', limit: 25 };
    const controller = new AbortController();
    const first = await api.getReadingsPage(filters, { signal: controller.signal });
    expect(first).toEqual(body);
    expect(calls).toHaveLength(1);
    await api.getReadingsPage({ ...filters, cursor: first.next_cursor }, { signal: controller.signal });
    expect(calls).toHaveLength(2);
    expect(calls[1].url.searchParams.get('cursor')).toBe('opaque+/==');
    for (const [key, value] of Object.entries(filters)) expect(calls[1].url.searchParams.get(key)).toBe(String(value));
    expect(calls[1].init.signal).toBe(controller.signal);
  });
  it('nhãn History lấy một trang, không tự chạy theo cursor', async () => {
    const { impl, calls } = fakeFetch([jsonResponse(200, { items: [], next_cursor: 'label-next' })]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });
    const result = await api.getLabelsPage({ home_id: 'home', room_id: 'room', limit: 100 });
    expect(result.next_cursor).toBe('label-next');
    expect(calls).toHaveLength(1);
    expect(calls[0].url.pathname).toBe('/api/v1/labels');
    expect(calls[0].url.searchParams.has('node_id')).toBe(false);
  });
  it('truyền AbortSignal qua mọi trang lịch sử node', async () => {
    const { impl, calls } = fakeFetch([
      jsonResponse(200, { items: [], next_cursor: 'next' }), jsonResponse(200, { items: [], next_cursor: null }),
    ]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });
    const controller = new AbortController();
    await api.listReadings({ node_id: 'device_test-42' }, { signal: controller.signal });
    expect(calls).toHaveLength(2);
    for (const call of calls) {
      expect(call.init.signal).toBe(controller.signal);
      expect(call.url.searchParams.get('node_id')).toBe('device_test-42');
    }
  });
  it('đọc aggregate qua API client và truyền signal hủy', async () => {
    const body = { node_id: 'N01', items: [] };
    const { impl, calls } = fakeFetch([jsonResponse(200, body)]);
    const api = createHttpApi({ baseUrl, token: 't', fetchImpl: impl });
    const controller = new AbortController();
    await expect(api.getReadingAggregates({ node_id: 'N01', from: '2026-11-26T00:00:00Z', to: '2026-11-27T00:00:00Z', bucket_s: 300 }, { signal: controller.signal })).resolves.toEqual(body);
    expect(calls).toHaveLength(1);
    expect(calls[0].url.pathname).toBe('/api/v1/readings/aggregate');
    expect(calls[0].url.searchParams.get('bucket_s')).toBe('300');
    expect(calls[0].init.signal).toBe(controller.signal);
  });
  it('truyền AbortSignal để health check có thể timeout', async () => {
    const { impl, calls } = fakeFetch([jsonResponse(200, { ok: true })]);
    const api = createHttpApi({ baseUrl, token: 'test-token', fetchImpl: impl });
    const controller = new AbortController();
    await expect(api.health({ signal: controller.signal })).resolves.toEqual({ ok: true });
    expect(calls[0].url.pathname).toBe('/health');
    expect(calls[0].init.signal).toBe(controller.signal);
  });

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
