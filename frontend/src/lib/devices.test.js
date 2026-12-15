import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import { MEASUREMENTS } from './format.js';
import { deviceSeries, deviceState, filterDevices, loadDevice, loadDevices, nodeIdFromHash, sensorReport } from './devices.js';

const row = (id, room, online) => ({
  node: { node_id: id, room_id: room, home_id: 'house' },
  status: online === null ? { ok: false } : { ok: true, value: { online } },
  latest: { ok: false },
});

describe('Device routes and filters', () => {
  it('đọc node ID hợp lệ, từ chối path không hợp lệ', () => {
    expect(nodeIdFromHash('#devices/dynamic_node-9')).toBe('dynamic_node-9');
    expect(nodeIdFromHash('#/devices/node')).toBe('node');
    for (const hash of ['#devices', '#devices/../secret', '#devices/a/b', `#devices/${'a'.repeat(65)}`, '#devices/%2F']) {
      expect(nodeIdFromHash(hash)).toBeNull();
    }
  });
  it('kết hợp trạng thái/phòng, không chuyển lỗi thành Offline', () => {
    const items = [row('a', 'room1', true), row('b', 'room2', false), row('c', 'room1', null)];
    expect(filterDevices(items, 'all', '')).toHaveLength(3);
    expect(filterDevices(items, 'online', '')).toEqual([items[0]]);
    expect(filterDevices(items, 'offline', '')).toEqual([items[1]]);
    expect(filterDevices(items, 'offline', 'room1')).toEqual([]);
    expect(filterDevices(items, 'all', 'room1')).toHaveLength(2);
    expect(deviceState(items[2])).toEqual({ tone: 'unknown', text: 'Chưa xác minh' });
  });
});

describe('Device data loading', () => {
  it('dùng node trả từ API, không gọi events hoặc recent readings', async () => {
    const api = createMockApi();
    api.listEvents = vi.fn();
    api.getRecentReadings = vi.fn();
    const result = await loadDevices(api, 'H01');
    expect(result.items[0].node.node_id).toBe('N01');
    expect(result.items[0].status.ok).toBe(true);
    expect(result.items[0].latest.value).toHaveProperty('pm25');
    expect(api.listEvents).not.toHaveBeenCalled();
    expect(api.getRecentReadings).not.toHaveBeenCalled();
  });
  it('lỗi một node không làm mất node khác hoặc latest của node đó', async () => {
    const api = {
      listNodes: async () => ({ items: [row('a', 'r', true).node, row('b', 'r', false).node], truncated: true }),
      getNodeStatus: async (id) => { if (id === 'b') throw new ApiError(0, 'NETWORK_ERROR', 'offline'); return { online: true }; },
      getLatest: async () => ({ pm25: 0 }),
    };
    const result = await loadDevices(api, 'house');
    expect(result.truncated).toBe(true);
    expect(result.items[0].status.ok).toBe(true);
    expect(result.items[1].status.ok).toBe(false);
    expect(result.items[1].latest.value.pm25).toBe(0);
  });
  it('detail chỉ đọc status/latest của node đã xác minh trong hộ', async () => {
    const api = createMockApi();
    api.getNodeStatus = vi.fn(api.getNodeStatus);
    api.getLatest = vi.fn(api.getLatest);
    const data = await loadDevice(api, 'H01', 'N01');
    expect(data.node.home_id).toBe('H01');
    expect(api.getNodeStatus).toHaveBeenCalledExactlyOnceWith('N01', undefined);
    expect(api.getLatest).toHaveBeenCalledExactlyOnceWith('N01', undefined);
    await expect(loadDevice(api, 'H01', 'other')).rejects.toMatchObject({ code: 'NOT_FOUND' });
    expect(api.getLatest).toHaveBeenCalledTimes(1);
  });
  it('không tuyên bố not found khi danh sách bị cắt, hoặc khi API lỗi', async () => {
    await expect(loadDevice({ listNodes: async () => ({ items: [], truncated: true }) }, 'h', 'n'))
      .rejects.toMatchObject({ code: 'INCOMPLETE_LIST' });
    const api = { listNodes: async () => { throw new ApiError(403, 'FORBIDDEN', 'denied'); } };
    await expect(loadDevices(api, 'h')).rejects.toMatchObject({ code: 'FORBIDDEN' });
    await expect(loadDevice(api, 'h', 'n')).rejects.toMatchObject({ code: 'FORBIDDEN' });
  });
});

describe('Sensor data đúng nguồn', () => {
  it('ưu tiên flags từ status và ghi rõ fallback từ latest', () => {
    const snapshot = row('a', 'r', true);
    snapshot.status.value.sensor_flags = { sds011: 'error' };
    snapshot.latest = { ok: true, value: { sensor_flags: { sds011: 'ok' } } };
    expect(sensorReport(snapshot)).toEqual({ flags: { sds011: 'error' }, source: 'API trạng thái' });
    snapshot.status.value.sensor_flags = null;
    expect(sensorReport(snapshot).source).toBe('Số đo gần nhất');
    snapshot.latest = { ok: false };
    expect(sensorReport(snapshot).flags).toBeNull();
  });
  it('dedup SCD40, giữ null và giá trị 0, ngắt khi sensor lỗi', () => {
    const rows = [
      { timestamp: '2026-11-26T01:00:01Z', scd40_sample_at: '2026-11-26T01:00:00Z', co2: 0, pm25: 0, sensor_flags: { scd40: 'ok', sds011: 'ok' } },
      { timestamp: '2026-11-26T01:00:02Z', scd40_sample_at: '2026-11-26T01:00:00Z', co2: 0, pm25: null, sensor_flags: { scd40: 'ok', sds011: 'error' } },
      { timestamp: '2026-11-26T01:00:05Z', scd40_sample_at: '2026-11-26T01:00:05Z', co2: 600, pm25: 10, sensor_flags: { scd40: 'ok', sds011: 'ok' } },
    ];
    const co2 = deviceSeries(rows, MEASUREMENTS.find((m) => m.key === 'co2'));
    expect(co2.map((p) => p.v)).toEqual([0, 600]);
    expect(co2[0].t).toBe(Date.parse('2026-11-26T01:00:00Z'));
    expect(deviceSeries(rows, MEASUREMENTS[0]).map((p) => p.v)).toEqual([0, null, 10]);
  });
});
