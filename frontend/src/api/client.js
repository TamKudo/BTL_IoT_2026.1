// Lớp gọi REST v1. Dashboard chỉ gọi qua các hàm ở đây, không fetch trực tiếp.
import { ApiError } from './errors.js';
import { createMockApi } from './mock.js';

const MAX_PAGES = 50;

function cleanParams(params) {
  return Object.entries(params ?? {}).filter(
    ([, value]) => value !== undefined && value !== null && value !== '',
  );
}

// Gọi fetch qua hàm bọc: trình duyệt báo "Illegal invocation" nếu fetch bị tách khỏi window.
const defaultFetch = (...args) => globalThis.fetch(...args);

export function createHttpApi({ baseUrl, token, fetchImpl = defaultFetch }) {
  async function request(path, params, options = {}) {
    options.signal?.throwIfAborted();
    const url = new URL(path, baseUrl);
    for (const [key, value] of cleanParams(params)) url.searchParams.set(key, String(value));

    let response;
    try {
      response = await fetchImpl(url.toString(), {
        ...options,
        headers: { ...options.headers, Authorization: `Bearer ${token}`, Accept: 'application/json' },
      });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError(0, 'NETWORK_ERROR', 'Không kết nối được backend');
    }

    const body = await response.json().catch(() => null);
    if (!response.ok) {
      const error = body?.error;
      throw new ApiError(response.status, error?.code ?? 'HTTP_ERROR', error?.message ?? `HTTP ${response.status}`);
    }
    return body;
  }

  // Đọc hết các trang theo next_cursor, giữ nguyên bộ lọc giữa các trang.
  async function listAll(path, params, options) {
    const items = [];
    let cursor = null;
    let pages = 0;
    do {
      const page = await request(path, { ...params, cursor }, options);
      items.push(...page.items);
      cursor = page.next_cursor;
      pages += 1;
    } while (cursor && pages < MAX_PAGES);
    return { items, truncated: Boolean(cursor) };
  }

  const enc = encodeURIComponent;
  return {
    mode: 'api',
    health: (options) => request('/health', undefined, options),
    listNodes: (homeId, options) => listAll('/api/v1/nodes', { home_id: homeId }, options),
    getNodeStatus: (nodeId, options) => request(`/api/v1/nodes/${enc(nodeId)}/status`, undefined, options),
    getLatest: (nodeId, options) => request(`/api/v1/nodes/${enc(nodeId)}/latest`, undefined, options),
    getRecentReadings: (nodeId, options) => request('/api/v1/readings', { node_id: nodeId, limit: 60 }, options),
    listReadings: (filters, options) => listAll('/api/v1/readings', { limit: 500, ...filters }, options),
    getReadingsPage: (filters, options) => request('/api/v1/readings', filters, options),
    getReadingAggregates: (filters, options) => request('/api/v1/readings/aggregate', filters, options),
    listLabels: (filters, options) => listAll('/api/v1/labels', filters, options),
    getLabelsPage: (filters, options) => request('/api/v1/labels', filters, options),
    createLabel: (payload, key) => request('/api/v1/labels', undefined,
      { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: JSON.stringify(payload) }),
    patchLabel: (labelId, payload) => request(`/api/v1/labels/${enc(labelId)}`, undefined,
      { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
    listEvents: (filters, options) => listAll('/api/v1/events', filters, options),
    getEvent: (eventId, options) => request(`/api/v1/events/${enc(eventId)}`, undefined, options),
    getPredictionConfirmation: (predictionId, options) =>
      request(`/api/v1/predictions/${enc(predictionId)}/confirmation`, undefined, options),
    submitPredictionConfirmation: (predictionId, payload, key) => request(
      `/api/v1/predictions/${enc(predictionId)}/confirmation`, undefined,
      { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: JSON.stringify(payload) },
    ),
    getWeeklyReport: (filters, options) => request('/api/v1/reports/weekly', filters, options),
  };
}

export function createApi({ useMock, baseUrl, token, fetchImpl }) {
  if (useMock) return createMockApi();
  return createHttpApi({ baseUrl, token, fetchImpl });
}
