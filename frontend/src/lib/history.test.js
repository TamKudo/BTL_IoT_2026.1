import { describe, expect, it } from 'vitest';
import {
  buildBands,
  buildWindow,
  clipInterval,
  missingSeconds,
  msToVnLocal,
  nearestPoint,
  splitSegments,
  timeTicks,
  toSeries,
  valueExtent,
  vnLocalToMs,
} from './history.js';

const T0 = Date.parse('2026-11-26T01:00:00.000Z');
const at = (s) => T0 + s * 1000;
const iso = (s) => new Date(at(s)).toISOString();

describe('khung thời gian', () => {
  it('tạo [from, to) dạng UTC 24 ký tự', () => {
    const w = buildWindow(at(3600), 3600);
    expect(w.from).toBe('2026-11-26T01:00:00.000Z');
    expect(w.to).toBe('2026-11-26T02:00:00.000Z');
    expect(w.from).toHaveLength(24);
  });

  it('đổi qua lại giữa ô nhập giờ Việt Nam và UTC', () => {
    expect(vnLocalToMs('2026-11-26T08:00')).toBe(T0);
    expect(msToVnLocal(T0)).toBe('2026-11-26T08:00');
    expect(vnLocalToMs('2026-11-27T00:30')).toBe(Date.parse('2026-11-26T17:30:00Z'));
    expect(vnLocalToMs('')).toBeNull();
    expect(vnLocalToMs('26/11/2026 08:00')).toBeNull();
  });

  it('mốc trục chia tròn theo phút', () => {
    expect(timeTicks(at(30), at(30 + 900), 5)).toEqual([at(300), at(600), at(900)]);
  });
});

describe('chuỗi điểm', () => {
  const readings = [
    { timestamp: iso(2), pm25: 14 },
    { timestamp: iso(0), pm25: 12 },
    { timestamp: null, pm25: 99 },
    { timestamp: iso(1), pm25: null },
  ];

  it('sắp tăng dần, bỏ bản ghi chưa có giờ, giữ null', () => {
    expect(toSeries(readings, 'pm25')).toEqual([
      { t: at(0), v: 12 },
      { t: at(1), v: null },
      { t: at(2), v: 14 },
    ]);
  });

  it('ngắt đoạn ở giá trị null và khoảng trống quá 5 giây', () => {
    const points = [
      { t: at(0), v: 1 },
      { t: at(1), v: 2 },
      { t: at(2), v: null },
      { t: at(3), v: 3 },
      { t: at(4), v: 4 },
      { t: at(20), v: 5 },
      { t: at(21), v: 6 },
    ];
    expect(splitSegments(points).map((s) => s.map((p) => p.v))).toEqual([[1, 2], [3, 4], [5, 6]]);
  });

  it('đếm thời gian mất dữ liệu cả ở đầu, giữa và cuối khung', () => {
    const points = [0, 1, 2, 30, 31].map((s) => ({ t: at(10 + s), v: 1 }));
    expect(missingSeconds(points, at(0), at(60))).toBe(10 + 28 + 19);
    expect(missingSeconds([], at(0), at(60))).toBe(60);
    expect(missingSeconds([{ t: at(1), v: 1 }, { t: at(2), v: 1 }], at(0), at(3))).toBe(0);
  });

  it('miền trục y nới 10% và xử lý trường hợp đặc biệt', () => {
    expect(valueExtent([{ v: 10 }, { v: 20 }, { v: null }])).toEqual([9, 21]);
    expect(valueExtent([{ v: 5 }])).toEqual([3.8, 6.2]);
    expect(valueExtent([{ v: null }])).toBeNull();
  });

  it('tìm điểm gần nhất khi rê chuột', () => {
    const points = [0, 10, 20].map((s) => ({ t: at(s), v: s }));
    expect(nearestPoint(points, at(4)).v).toBe(0);
    expect(nearestPoint(points, at(6)).v).toBe(10);
    expect(nearestPoint(points, at(99)).v).toBe(20);
    expect(nearestPoint([], at(1))).toBeNull();
  });
});

describe('vùng nhãn và sự kiện', () => {
  it('cắt khoảng vào khung, đang diễn ra thì kéo tới cuối khung', () => {
    expect(clipInterval(iso(-30), iso(30), at(0), at(60))).toEqual([at(0), at(30)]);
    expect(clipInterval(iso(50), null, at(0), at(60))).toEqual([at(50), at(60)]);
    expect(clipInterval(iso(70), iso(80), at(0), at(60))).toBeNull();
    expect(clipInterval('sai', iso(10), at(0), at(60))).toBeNull();
  });

  it('dựng vùng cho nhãn và sự kiện kèm nhãn dự đoán', () => {
    const labels = [{ label_id: 'L1', source_label: 'frying', start_at: iso(10), end_at: iso(20) }];
    const events = [
      { event_id: 'E1', start_at: iso(12), end_at: null, latest_prediction: { source_label: 'unknown' } },
      { event_id: 'E2', start_at: iso(100), end_at: iso(110), latest_prediction: null },
    ];
    expect(buildBands(labels, events, at(0), at(60))).toEqual([
      { kind: 'label', id: 'L1', span: [at(10), at(20)], sourceLabel: 'frying' },
      { kind: 'event', id: 'E1', span: [at(12), at(60)], sourceLabel: 'unknown' },
    ]);
  });
});
