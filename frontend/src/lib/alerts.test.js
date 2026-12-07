import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { THRESHOLDS, alertTitle, buildAlerts, openEventFilters } from './alerts.js';

const NOW = new Date('2026-11-26T01:00:10.000Z');
const node = { node_id: 'N01', room_id: 'R01' };
const ok = (value) => ({ ok: true, value });
const fail = { ok: false, error: new Error('x') };
const status = (over = {}) => ok({ ...rest.node_status, ...over });
const reading = (over = {}) =>
  ok({
    ...rest.latest,
    timestamp: '2026-11-26T01:00:05.000Z',
    pm25: 12,
    co2: 600,
    sensor_flags: { sds011: 'ok', sgp40: 'ok', scd40: 'ok' },
    ...over,
  });
const snap = (over = {}) => ({ node, status: status(), latest: reading(), ...over });
const alertsFor = (s, events = []) => buildAlerts({ snapshots: [s], events, now: NOW });

describe('A2: vượt mức tham khảo', () => {
  it('số đo bình thường thì không cảnh báo', () => {
    expect(alertsFor(snap())).toEqual([]);
  });

  it('PM2.5 cao và rất cao, đúng tại mốc', () => {
    const warn = alertsFor(snap({ latest: reading({ pm25: 35.5 }) }));
    expect(warn).toHaveLength(1);
    expect(warn[0]).toMatchObject({ level: 'warn', kind: 'threshold' });
    expect(warn[0].title).toBe('PM2.5 ở phòng R01 đang cao: 36 µg/m³');
    expect(alertsFor(snap({ latest: reading({ pm25: 35.4 }) }))).toEqual([]);
    const danger = alertsFor(snap({ latest: reading({ pm25: 80 }) }));
    expect(danger[0].level).toBe('danger');
    expect(danger[0].title).toContain('rất cao: 80 µg/m³');
    expect(danger[0].detail).toContain('55,5 µg/m³');
  });

  it('CO₂ cao', () => {
    const [a] = alertsFor(snap({ latest: reading({ co2: 1200 }) }));
    expect(a.title).toBe('CO₂ ở phòng R01 đang cao: 1.200 ppm');
    expect(alertsFor(snap({ latest: reading({ co2: 1600 }) }))[0].level).toBe('danger');
  });

  it('bỏ qua giá trị null, cảm biến không ok, số đo cũ hoặc nút offline', () => {
    expect(alertsFor(snap({ latest: reading({ pm25: null }) }))).toEqual([]);
    const flagged = alertsFor(snap({ latest: reading({ pm25: 90, sensor_flags: { sds011: 'warming_up', sgp40: 'ok', scd40: 'ok' } }) }));
    expect(flagged).toEqual([]);
    const old = alertsFor(snap({ latest: reading({ pm25: 90, timestamp: '2026-11-26T00:59:00.000Z' }) }));
    expect(old.map((a) => a.kind)).toEqual(['device']);
    const noTime = alertsFor(snap({ latest: reading({ pm25: 90, timestamp: null }) }));
    expect(noTime).toEqual([]);
  });

  it('mốc khớp thang AQI 2024 của EPA và mức nhắc thông gió CO₂', () => {
    expect(THRESHOLDS.map((t) => [t.key, t.warn, t.danger])).toEqual([
      ['pm25', 35.5, 55.5],
      ['co2', 1000, 1500],
    ]);
  });
});

describe('A3: thiết bị', () => {
  it('nút offline và chưa từng kết nối', () => {
    const [off] = alertsFor(snap({ status: status({ online: false, last_seen_at: '2026-11-26T00:58:10.000Z' }) }));
    expect(off).toMatchObject({ level: 'danger', kind: 'device', title: 'Nút N01 (phòng R01) mất kết nối' });
    expect(off.detail).toBe('Lần cuối thấy 2 phút trước.');
    const [never] = alertsFor(snap({ status: status({ online: false, last_seen_at: null }), latest: fail }));
    expect(never.detail).toBe('Nút chưa từng gửi dữ liệu.');
  });

  it('nút offline thì không báo vượt mức dù số đo cuối cao', () => {
    const alerts = alertsFor(snap({ status: status({ online: false }), latest: reading({ pm25: 200 }) }));
    expect(alerts.map((a) => a.kind)).toEqual(['device']);
  });

  it('không đọc được trạng thái', () => {
    expect(alertsFor(snap({ status: fail }))[0].title).toBe('Không đọc được trạng thái nút N01 (phòng R01)');
  });

  it('số đo cũ hơn 30 giây', () => {
    const [a] = alertsFor(snap({ latest: reading({ timestamp: '2026-11-26T00:59:30.000Z' }) }));
    expect(a).toMatchObject({ level: 'warn', title: 'Nút N01 (phòng R01) không gửi số đo mới' });
    expect(a.detail).toBe('Số đo mới nhất từ 40 giây trước.');
  });

  it('cảm biến lỗi là nặng, dữ liệu cũ là nhẹ, đang khởi động thì không báo', () => {
    const flags = { sds011: 'error', sgp40: 'stale', scd40: 'warming_up' };
    const alerts = alertsFor(snap({ latest: reading({ sensor_flags: flags, pm25: null }) }));
    expect(alerts.map((a) => [a.level, a.title])).toEqual([
      ['danger', 'Cảm biến SDS011 ở nút N01: lỗi'],
      ['warn', 'Cảm biến SGP40 ở nút N01: dữ liệu cũ'],
    ]);
  });

  it('chưa có số đo thì lấy cờ cảm biến từ trạng thái nút', () => {
    const s = status({ sensor_flags: { sds011: 'ok', sgp40: 'ok', scd40: 'error' } });
    expect(alertsFor(snap({ status: s, latest: fail }))[0].title).toBe('Cảm biến SCD40 ở nút N01: lỗi');
  });
});

describe('A1: sự kiện đang diễn ra', () => {
  const open = { ...rest.events.items[0], end_at: null, start_at: '2026-11-26T00:58:00.000Z' };

  it('chỉ sự kiện chưa đóng, kèm dự đoán gần nhất', () => {
    const alerts = alertsFor(snap(), [open, rest.events.items[0]]);
    expect(alerts).toHaveLength(1);
    expect(alerts[0]).toMatchObject({ level: 'warn', kind: 'event' });
    expect(alerts[0].title).toBe('Đang có sự kiện phát thải ở phòng R01 từ 07:58 (2 phút trước)');
    expect(alerts[0].detail).toContain('Dự đoán: Không xác định (chưa chắc chắn).');
  });

  it('chưa có dự đoán', () => {
    const [a] = alertsFor(snap(), [{ ...open, latest_prediction: null }]);
    expect(a.detail).toBe('Chưa có dự đoán nguồn. Xem chi tiết ở tab Sự kiện.');
  });
});

describe('sắp xếp và tiêu đề', () => {
  it('nặng trước; cùng mức thì sự kiện, vượt mức, thiết bị', () => {
    const open = { ...rest.events.items[0], end_at: null };
    const s = snap({ latest: reading({ pm25: 40, co2: 1700, sensor_flags: { sds011: 'ok', sgp40: 'stale', scd40: 'ok' } }) });
    const alerts = alertsFor(s, [open]);
    expect(alerts.map((a) => `${a.level}:${a.kind}`)).toEqual(['danger:threshold', 'warn:event', 'warn:threshold', 'warn:device']);
  });

  it('tiêu đề tab có số cảnh báo', () => {
    expect(alertTitle([], 'Dashboard')).toBe('Dashboard');
    expect(alertTitle([{ level: 'warn' }, { level: 'danger' }], 'Dashboard')).toBe('(2) Dashboard');
  });

  it('bộ lọc sự kiện là 1 giờ gần nhất', () => {
    expect(openEventFilters('H01', Date.parse('2026-11-26T02:00:00.000Z'))).toEqual({
      home_id: 'H01',
      from: '2026-11-26T01:00:00.000Z',
      to: '2026-11-26T02:00:00.000Z',
    });
  });
});
