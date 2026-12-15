import { describe, expect, it } from 'vitest';
import { MEASUREMENTS } from './format.js';
import { aggregatePoints, metricState, recentValues, systemCounts, TREND_RANGES } from './overview.js';

const now = new Date('2026-11-26T01:00:10Z');
const measurement = (key) => MEASUREMENTS.find((m) => m.key === key);
function snapshot(values = {}, status = { ok: true, value: { online: true } }) {
  return {
    status,
    latest: { ok: true, value: { timestamp: '2026-11-26T01:00:05Z', scd40_sample_at: '2026-11-26T01:00:05Z',
      sensor_flags: { sds011: 'ok', sgp40: 'ok', scd40: 'ok' }, ...values } },
  };
}

describe('System counts', () => {
  it('không đếm status lỗi là Offline; chỉ đếm event chưa đóng', () => {
    expect(systemCounts([snapshot(), snapshot({}, { ok: true, value: { online: false } }), snapshot({}, { ok: false })],
      [{ end_at: null }, { end_at: '2026-11-26T01:00:00Z' }])).toEqual({ total: 3, online: 1, offline: 1, unknown: 1, active: 1 });
  });
});

describe('Metric states giữ ngưỡng hiện có', () => {
  it.each([
    ['pm25', 35.4, 'ok'], ['pm25', 35.5, 'warn'], ['pm25', 55.5, 'off'],
    ['co2', 999, 'ok'], ['co2', 1000, 'warn'], ['co2', 1500, 'off'],
  ])('%s = %s → %s', (key, value, tone) => {
    expect(metricState(snapshot({ [key]: value }), measurement(key), now).tone).toBe(tone);
  });
  it.each(['pm10', 'voc_raw', 'temperature', 'humidity'])('không tạo ngưỡng cho %s', (key) => {
    expect(metricState(snapshot({ [key]: 20 }), measurement(key), now)).toEqual({ tone: 'unknown', text: 'Chưa có ngưỡng đánh giá' });
  });
  it('giữ null khác 0, cảnh báo sensor lỗi trước khi xét mức', () => {
    expect(metricState(snapshot({ pm25: null }), measurement('pm25'), now).tone).toBe('unknown');
    expect(metricState(snapshot({ pm25: 0 }), measurement('pm25'), now).tone).toBe('ok');
    expect(metricState(snapshot({ pm25: null, sensor_flags: { sds011: 'error' } }), measurement('pm25'), now).text).toBe('Lỗi');
  });
  it('mẫu cũ, node offline, status lỗi không được báo bình thường', () => {
    const stale = snapshot({ pm25: 0, timestamp: '2026-11-26T00:00:00Z' });
    const offline = snapshot({ pm25: 0 }, { ok: true, value: { online: false } });
    const failed = snapshot({ pm25: 0 }, { ok: false });
    for (const item of [stale, offline, failed]) expect(metricState(item, measurement('pm25'), now).tone).toBe('unknown');
  });
});

describe('Biểu đồ dùng mẫu thực', () => {
  it('loại mẫu SCD40 lặp và giữ khoảng null', () => {
    const rows = [
      { timestamp: '2026-11-26T01:00:05Z', scd40_sample_at: '2026-11-26T01:00:05Z', co2: 600, sensor_flags: { scd40: 'ok' } },
      { timestamp: '2026-11-26T01:00:01Z', scd40_sample_at: '2026-11-26T01:00:00Z', co2: 500, sensor_flags: { scd40: 'ok' } },
      { timestamp: '2026-11-26T01:00:00Z', scd40_sample_at: '2026-11-26T01:00:00Z', co2: 500, sensor_flags: { scd40: 'ok' } },
    ];
    expect(recentValues({ recent: { ok: true, value: { items: rows } } }, measurement('co2'))).toEqual([500, 600]);
    rows.push({ timestamp: '2026-11-26T01:00:10Z', pm25: null, sensor_flags: { sds011: 'error' } });
    expect(recentValues({ recent: { ok: true, value: { items: rows } } }, measurement('pm25'))).toEqual([null, null, null, null]);
  });
  it('không nội suy nhóm trống và giới hạn số nhóm trong mọi bộ lọc', () => {
    const points = aggregatePoints({ items: [{ timestamp: '2026-11-26T01:00:00Z', values: { pm25: null } }] }, 'pm25');
    expect(points[0].v).toBeNull();
    for (const range of TREND_RANGES) expect(range.hours * 3600 / range.bucket).toBeLessThanOrEqual(1440);
  });
});
