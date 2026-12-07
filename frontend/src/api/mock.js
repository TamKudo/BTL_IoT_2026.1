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

// Giống backend: giữ khoảng [start, end) có giao với [from, to); end null là đang diễn ra.
function overlaps(item, { from, to } = {}) {
  const start = Date.parse(item.start_at);
  const end = item.end_at === null ? Infinity : Date.parse(item.end_at);
  if (from && end <= Date.parse(from)) return false;
  if (to && start >= Date.parse(to)) return false;
  return true;
}

function notFound(code, message) {
  return new ApiError(404, code, message);
}

// Tuần và phòng có báo cáo trong fixture, để chế độ mẫu mở sẵn đúng báo cáo đó.
export const MOCK_REPORT_SCOPE = { weekStart: rest.weekly_report.week_start, roomId: rest.weekly_report.room_id };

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
      items: clone(
        rest.labels.items.filter((l) => (!filters.room_id || l.room_id === filters.room_id) && overlaps(l, filters)),
      ),
      truncated: false,
    }),
    listEvents: async (filters = {}) => ({
      items: clone(
        rest.events.items.filter(
          (e) =>
            (!filters.source_label || e.latest_prediction?.source_label === filters.source_label) &&
            (!filters.room_id || e.room_id === filters.room_id) &&
            overlaps(e, filters),
        ),
      ),
      truncated: false,
    }),
    getEvent: async (eventId) => {
      if (flow.event_detail_response.event_id !== eventId) {
        throw notFound('NOT_FOUND', `Không tìm thấy sự kiện ${eventId}`);
      }
      return clone(flow.event_detail_response);
    },
    // Fixture chưa có câu trả lời nào, nên mọi dự đoán đều trả confirmation null.
    getPredictionConfirmation: async (predictionId) => {
      const pred = flow.event_detail_response.predictions.find((p) => p.prediction_id === predictionId);
      if (!pred) throw notFound('NOT_FOUND', `Không tìm thấy dự đoán ${predictionId}`);
      return { prediction_id: pred.prediction_id, event_id: pred.event_id, confirmation: null };
    },
    // Giống backend: không gửi room_id là báo cáo cả hộ (room_id null trong response).
    getWeeklyReport: async ({ week_start: weekStart, room_id: roomId } = {}) => {
      const report = rest.weekly_report;
      if (report.week_start !== weekStart || report.room_id !== (roomId ?? null)) {
        throw notFound('NO_REPORT', `Chưa có báo cáo tuần bắt đầu từ ${weekStart}`);
      }
      return clone(rest.weekly_report);
    },
  };
}
