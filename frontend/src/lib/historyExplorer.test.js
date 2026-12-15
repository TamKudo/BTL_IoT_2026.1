import { describe, expect, it } from 'vitest';
import { defaultHistoryDraft, groupHistoryReadings, historyQuery, labelPageFilters, nextHistoryPage, readingLabels, readingPageFrame } from './historyExplorer.js';

const draft = () => ({ ...defaultHistoryDraft('house'), from: '2026-11-26T08:00', to: '2026-11-26T09:00' });
const query = () => historyQuery(draft());

describe('History filters', () => {
  it('đổi giờ Việt Nam sang UTC, chỉ gửi query được Backend hỗ trợ', () => {
    expect(historyQuery({ ...draft(), room_id: 'room', node_id: 'node', measurements: ['co2'] })).toEqual({
      home_id: 'house', room_id: 'room', node_id: 'node', from: '2026-11-26T01:00:00.000Z',
      to: '2026-11-26T02:00:00.000Z', limit: 100,
    });
    expect(query()).not.toHaveProperty('measurements');
    expect(query()).not.toHaveProperty('node_id');
    expect(query()).not.toHaveProperty('room_id');
  });
  it.each([
    { from: '' }, { to: 'bad' }, { from: '2026-11-26T10:00' },
    { from: '2026-02-31T08:00' }, { from: '2026-11-26T09:00' },
    { limit: 501 }, { measurements: [] },
  ])('từ chối thời gian/số trang/thông số không hợp lệ %j', (changes) => {
    expect(() => historyQuery({ ...draft(), ...changes })).toThrow();
  });
  it('Reset có đủ 6 thông số và khoảng 1 giờ mới', () => {
    const reset = defaultHistoryDraft('other', Date.parse('2026-11-26T02:00:00Z'));
    expect(reset.measurements).toHaveLength(6);
    expect(reset.from).toBe('2026-11-26T08:00');
    expect(reset.to).toBe('2026-11-26T09:00');
    expect(reset.home_id).toBe('other');
    expect(reset.node_id).toBe('');
    expect(reset.room_id).toBe('');
  });
});

describe('Cursor pagination', () => {
  it('giữ nguyên cursor và bộ lọc; xóa nhánh forward khi nhận cursor mới', () => {
    const page = { filters: query(), cursors: [null], index: 0, revision: 1 };
    const next = nextHistoryPage(page, 'opaque+/==');
    expect(next.filters).toBe(page.filters);
    expect(next.cursors).toEqual([null, 'opaque+/==']);
    expect(next.index).toBe(1);
    const oldForward = { ...next, cursors: [null, 'old'], index: 0 };
    expect(nextHistoryPage(oldForward, 'new').cursors).toEqual([null, 'new']);
    expect(nextHistoryPage(page, null)).toBe(page);
  });
});

describe('Reading labels and chart window', () => {
  const readings = [
    { timestamp: '2026-11-26T01:00:10.000Z', home_id: 'house', room_id: 'room', node_id: 'node' },
    { timestamp: '2026-11-26T01:00:00.000Z', home_id: 'house', room_id: 'room', node_id: 'node' },
  ];
  const label = { label_id: 'one', home_id: 'house', room_id: 'room', source_label: 'frying',
    start_at: '2026-11-26T01:00:00Z', end_at: '2026-11-26T01:00:10Z', state: 'completed' };
  it('nhãn theo cùng hộ/phòng, đầu bao gồm và cuối loại trừ', () => {
    expect(readingLabels(readings[1], [label])).toEqual([label]);
    expect(readingLabels(readings[0], [label])).toEqual([]);
    expect(readingLabels(readings[1], [{ ...label, room_id: 'elsewhere' }, { ...label, home_id: 'other' }, { ...label, state: 'cancelled' }])).toEqual([]);
    expect(readingLabels(readings[0], [{ ...label, end_at: null }])).toHaveLength(1);
  });
  it('cửa sổ nhãn chỉ bao quanh trang đọc và không gửi node_id', () => {
    const filters = labelPageFilters(readings, { ...query(), room_id: 'room', node_id: 'node' });
    expect(filters).toEqual({ home_id: 'house', room_id: 'room', from: '2026-11-26T01:00:00.000Z', to: '2026-11-26T01:00:11.000Z', limit: 100 });
    const frame = readingPageFrame(readings, query());
    expect(frame.toMs - frame.fromMs).toBe(11000);
  });
  it('không vượt to đã áp dụng, trang rỗng vẫn có frame hợp lệ', () => {
    expect(readingPageFrame(readings, { ...query(), to: '2026-11-26T01:00:10.001Z' }).to).toBe('2026-11-26T01:00:10.001Z');
    expect(readingPageFrame([], query()).from).toBe(query().from);
  });
  it('không trộn phòng khi node có dữ liệu lịch sử ở nhiều phòng', () => {
    const groups = groupHistoryReadings([readings[0], { ...readings[1], room_id: 'other' }]);
    expect(groups).toHaveLength(2);
    expect(groups[0].room).toBe('room');
    expect(groups[1].room).toBe('other');
    expect(groups[0].readings).toHaveLength(1);
  });
});
