// API giả lập đọc fixture chung trong contracts/fixtures, cùng chữ ký với client.js.
import rest from '../../../contracts/fixtures/rest_api.json';
import flow from '../../../contracts/fixtures/event_flow.json';
import { ApiError } from './errors.js';

const clone = (value) => structuredClone(value);

function inRange(iso, { from, to } = {}) {
  const t = Date.parse(iso);
  if (from && t < Date.parse(from)) return false;
  if (to && t >= Date.parse(to)) return false;
  return true;
}

function notFound(code, message) {
  return new ApiError(404, code, message);
}

export function createMockApi() {
  const nodeIds = new Set(rest.nodes.items.map((n) => n.node_id));
  const requireNode = (nodeId) => {
    if (!nodeIds.has(nodeId)) throw notFound('NOT_FOUND', `Không tìm thấy nút ${nodeId}`);
  };

  return {
    mode: 'mock',
    health: async () => ({ ok: true }),
    listNodes: async (homeId) => ({
      items: clone(rest.nodes.items.filter((n) => !homeId || n.home_id === homeId)),
      truncated: false,
    }),
    getNodeStatus: async (nodeId) => {
      requireNode(nodeId);
      return clone(rest.node_status);
    },
    getLatest: async (nodeId) => {
      requireNode(nodeId);
      return clone(rest.latest);
    },
    getRecentReadings: async (nodeId) => {
      requireNode(nodeId);
      return { items: clone(rest.readings.items.filter((r) => r.node_id === nodeId).slice(0, 60)), next_cursor: null };
    },
    listReadings: async (filters = {}) => ({
      items: clone(
        rest.readings.items.filter(
          (r) => (!filters.node_id || r.node_id === filters.node_id) && inRange(r.timestamp, filters),
        ),
      ),
      truncated: false,
    }),
    listLabels: async (filters = {}) => ({
      items: clone(rest.labels.items.filter((l) => !filters.room_id || l.room_id === filters.room_id)),
      truncated: false,
    }),
    listEvents: async (filters = {}) => ({
      items: clone(
        rest.events.items.filter((e) => !filters.source_label || e.latest_prediction?.source_label === filters.source_label),
      ),
      truncated: false,
    }),
    getEvent: async (eventId) => {
      if (flow.event_detail_response.event_id !== eventId) {
        throw notFound('NOT_FOUND', `Không tìm thấy sự kiện ${eventId}`);
      }
      return clone(flow.event_detail_response);
    },
    getWeeklyReport: async ({ week_start: weekStart } = {}) => {
      if (rest.weekly_report.week_start !== weekStart) {
        throw notFound('NO_REPORT', `Chưa có báo cáo tuần bắt đầu từ ${weekStart}`);
      }
      return clone(rest.weekly_report);
    },
  };
}
