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
  async function request(path, params) {
    const url = new URL(path, baseUrl);
    for (const [key, value] of cleanParams(params)) url.searchParams.set(key, String(value));

    let response;
    try {
      response = await fetchImpl(url.toString(), {
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
      });
    } catch {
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
  async function listAll(path, params) {
    const items = [];
    let cursor = null;
    let pages = 0;
    do {
      const page = await request(path, { ...params, cursor });
      items.push(...page.items);
      cursor = page.next_cursor;
      pages += 1;
    } while (cursor && pages < MAX_PAGES);
    return { items, truncated: Boolean(cursor) };
  }

  const enc = encodeURIComponent;
  return {
    mode: 'api',
    health: () => request('/health'),
    listNodes: (homeId) => listAll('/api/v1/nodes', { home_id: homeId }),
    getNodeStatus: (nodeId) => request(`/api/v1/nodes/${enc(nodeId)}/status`),
    getLatest: (nodeId) => request(`/api/v1/nodes/${enc(nodeId)}/latest`),
    getRecentReadings: (nodeId) => request('/api/v1/readings', { node_id: nodeId, limit: 60 }),
    listReadings: (filters) => listAll('/api/v1/readings', { limit: 500, ...filters }),
    listLabels: (filters) => listAll('/api/v1/labels', filters),
    listEvents: (filters) => listAll('/api/v1/events', filters),
    getEvent: (eventId) => request(`/api/v1/events/${enc(eventId)}`),
    getPredictionConfirmation: (predictionId) =>
      request(`/api/v1/predictions/${enc(predictionId)}/confirmation`),
    getWeeklyReport: (filters) => request('/api/v1/reports/weekly', filters),
  };
}

export function createApi({ useMock, baseUrl, token, fetchImpl }) {
  if (useMock) return createMockApi();
  return createHttpApi({ baseUrl, token, fetchImpl });
}
