import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import {
  coverageText,
  formatIntegral,
  formatShare,
  lastFinishedWeek,
  recommendationState,
  reportFilters,
  shiftWeek,
  sourceRows,
  summarize,
  weekLabel,
} from './report.js';

const report = (over = {}) => ({ ...rest.weekly_report, ...over });
const row = (source_label, event_count, duration_s, pm) => ({
  source_label,
  event_count,
  duration_s,
  pm25_integral_ug_min_m3: pm,
});

describe('tuần', () => {
  it('mặc định là tuần đã kết thúc, tính theo giờ Việt Nam', () => {
    // Thứ Hai 07/12/2026 lúc 01:00 giờ Việt Nam = Chủ nhật 18:00 UTC.
    expect(lastFinishedWeek(new Date('2026-12-06T18:00:00Z'))).toBe('2026-11-30');
    // Chủ nhật 06/12/2026 lúc 23:00 giờ Việt Nam vẫn thuộc tuần 30/11, nên tuần trước là 23/11.
    expect(lastFinishedWeek(new Date('2026-12-06T16:00:00Z'))).toBe('2026-11-23');
  });

  it('lùi/tiến tuần qua ranh tháng và năm', () => {
    expect(shiftWeek('2026-11-30', 1)).toBe('2026-12-07');
    expect(shiftWeek('2026-12-28', 1)).toBe('2027-01-04');
    expect(shiftWeek('2026-11-23', -1)).toBe('2026-11-16');
  });

  it('nhãn tuần là thứ Hai tới Chủ nhật', () => {
    expect(weekLabel('2026-11-23')).toBe('23/11 – 29/11/2026');
    expect(weekLabel('2026-12-28')).toBe('28/12 – 03/01/2027');
  });

  it('cả hộ thì không gửi room_id', () => {
    expect(reportFilters({ homeId: 'H01', weekStart: '2026-11-23', roomId: '' })).toEqual({
      home_id: 'H01',
      week_start: '2026-11-23',
    });
    expect(reportFilters({ homeId: 'H01', weekStart: '2026-11-23', roomId: 'R01' }).room_id).toBe('R01');
  });
});

describe('số liệu', () => {
  it('đọc totals Backend và tính tỷ trọng hiển thị', () => {
    const r = report({ total_event_count: 4, total_duration_s: 1800, total_pm25_integral_ug_min_m3: 80,
      by_source: [row('frying', 3, 1500, 60), row('incense', 1, 300, 20)] });
    expect(summarize(r)).toEqual({ eventCount: 4, durationS: 1800, pm25Total: 80 });
    expect(sourceRows(r).map((x) => x.share)).toEqual([0.75, 0.25]);
    expect(sourceRows(r).map((x) => x.source_label)).toEqual(['frying', 'incense']);
  });

  it('tổng PM2.5 bằng 0 thì không chia, tỷ trọng là "—"', () => {
    const rows = sourceRows(report({ total_pm25_integral_ug_min_m3: 0, by_source: [row('unknown', 1, 10, 0)] }));
    expect(rows[0].share).toBeNull();
    expect(formatShare(rows[0].share)).toBe('—');
  });

  it('báo cáo v1 chỉ có by_source vẫn có tổng và tỷ trọng, giữ nguyên payload', () => {
    const r = report({ by_source: [row('frying', 3, 1500, 60), row('incense', 1, 300, 20)] });
    const original = structuredClone(r);
    expect(summarize(r)).toEqual({ eventCount: 4, durationS: 1800, pm25Total: 80 });
    expect(sourceRows(r).map((x) => x.share)).toEqual([0.75, 0.25]);
    expect(r).toEqual(original);
    expect(summarize(report())).toEqual({ eventCount: 1, durationS: 120, pm25Total: 54 });
  });

  it('cộng cả mixed đã được backend tách chồng lấn, không tạo thêm event cho mixed', () => {
    const r = report({ by_source: [row('frying', 1, 2, 2), row('mixed', 0, 2, 2),
      row('incense', 2, 3, 3), row('unknown', 1, 1, 1)] });
    expect(summarize(r)).toEqual({ eventCount: 4, durationS: 8, pm25Total: 8 });
    expect(sourceRows(r).map((x) => x.share)).toEqual([0.25, 0.25, 0.375, 0.125]);
  });

  it('báo cáo rỗng có tổng bằng 0 và không có hàng tỷ trọng', () => {
    const r = report({ by_source: [] });
    expect(summarize(r)).toEqual({ eventCount: 0, durationS: 0, pm25Total: 0 });
    expect(sourceRows(r)).toEqual([]);
  });

  it('fallback từng trường thiếu/null, ưu tiên cả giá trị 0 của totals nếu backend có gửi', () => {
    const r = report({ total_event_count: 0, total_duration_s: null });
    expect(summarize(r)).toEqual({ eventCount: 0, durationS: 120, pm25Total: 54 });
    expect(summarize(report({ by_source: [], total_event_count: 1 })).eventCount).toBe(1);
    expect(summarize(report({ total_pm25_integral_ug_min_m3: 0 })).pm25Total).toBe(0);
  });

  it('giữ thời lượng thập phân và độ phủ thiếu lịch thu khi cộng số liệu', () => {
    const r = report({ coverage_ratio: null, by_source: [row('incense', 1, 1.25, 0.1), row('unknown', 1, 2.5, 0.2)] });
    expect(summarize(r).durationS).toBe(3.75);
    expect(summarize(r).pm25Total).toBeCloseTo(0.3);
    expect(sourceRows(r)[0].share).toBeCloseTo(1 / 3);
    expect(r.coverage_ratio).toBeNull();
  });

  it('định dạng đơn vị và độ phủ', () => {
    expect(formatIntegral(54)).toBe('54,0 µg·phút/m³');
    expect(formatIntegral(null)).toBe('—');
    expect(formatShare(0.756)).toBe('76%');
    expect(coverageText(0.8)).toBe('80%');
    expect(coverageText(null)).toBe('Chưa có lịch thu');
  });
});

describe('khuyến nghị', () => {
  it('có câu thì hiện danh sách', () => {
    expect(recommendationState(report({ recommendations: ['Câu 1'] }))).toEqual({ kind: 'list', items: ['Câu 1'] });
  });

  it('độ phủ dưới 70% thì giải thích vì sao không có', () => {
    const state = recommendationState(report({ coverage_ratio: 0.42 }));
    expect(state.kind).toBe('note');
    expect(state.text).toContain('42%');
  });

  it('đủ độ phủ hoặc chưa có lịch thu mà vẫn rỗng thì báo chưa có', () => {
    expect(recommendationState(report({ coverage_ratio: 0.8 })).text).toBe('Chưa có khuyến nghị cho tuần này.');
    expect(recommendationState(report({ coverage_ratio: null })).text).toBe('Chưa có khuyến nghị cho tuần này.');
  });
});
