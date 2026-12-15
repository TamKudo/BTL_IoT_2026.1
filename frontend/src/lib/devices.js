import { ApiError } from '../api/errors.js';
import { toSeries } from './history.js';

export function nodeIdFromHash(hash) {
  return /^#\/?devices\/([A-Za-z0-9_-]{1,64})$/.exec(hash)?.[1] ?? null;
}

const settle = (promise) => promise.then((value) => ({ ok: true, value }))
  .catch((error) => ({ ok: false, error }));

async function readDevice(api, node, options) {
  options?.signal?.throwIfAborted();
  const [status, latest] = await Promise.all([
    settle(api.getNodeStatus(node.node_id, options)), settle(api.getLatest(node.node_id, options)),
  ]);
  return { node, status, latest };
}

export async function loadDevices(api, homeId, options) {
  const nodes = await api.listNodes(homeId, options);
  return { ...nodes, items: await Promise.all(nodes.items.map((node) => readDevice(api, node, options))) };
}

export async function loadDevice(api, homeId, nodeId, options) {
  const nodes = await api.listNodes(homeId, options);
  const node = nodes.items.find((item) => item.node_id === nodeId);
  if (!node) throw new ApiError(nodes.truncated ? 0 : 404, nodes.truncated ? 'INCOMPLETE_LIST' : 'NOT_FOUND',
    nodes.truncated ? 'Danh sách node bị giới hạn, chưa thể xác minh node này.' : 'Không tìm thấy node trong phạm vi hộ.');
  return readDevice(api, node, options);
}

export function deviceState(snapshot) {
  const online = snapshot.status.ok ? snapshot.status.value.online : null;
  if (online === true) return { tone: 'ok', text: 'Online' };
  if (online === false) return { tone: 'off', text: 'Offline' };
  return { tone: 'unknown', text: 'Chưa xác minh' };
}

export function filterDevices(snapshots, connection, room) {
  return snapshots.filter((s) => (!room || s.node.room_id === room)
    && (connection === 'all' || deviceState(s).text.toLowerCase() === connection));
}

export function sensorReport(snapshot) {
  const current = snapshot.status.ok ? snapshot.status.value.sensor_flags : null;
  if (current) return { flags: current, source: 'Status API' };
  const reading = snapshot.latest.ok ? snapshot.latest.value : null;
  return { flags: reading?.sensor_flags ?? null, source: reading?.sensor_flags ? 'Số đo gần nhất' : 'Chưa có sensor status' };
}

// Không đếm mẫu SCD40 phát lặp; giữ null và thời gian thực để biểu đồ ngắt đúng.
export function deviceSeries(readings, measurement) {
  const seen = new Set();
  const rows = [...readings].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
  return toSeries(rows.flatMap((row) => {
    const scd = measurement.sensor === 'scd40';
    if (scd && row.scd40_sample_at && seen.has(row.scd40_sample_at)) return [];
    if (scd && row.scd40_sample_at) seen.add(row.scd40_sample_at);
    return [{ ...row, timestamp: scd ? row.scd40_sample_at ?? row.timestamp : row.timestamp,
      [measurement.key]: row.sensor_flags?.[measurement.sensor] === 'ok' ? row[measurement.key] ?? null : null }];
  }), measurement.key);
}
