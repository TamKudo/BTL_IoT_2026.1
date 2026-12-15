import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { formatAgo, secondsSince } from './format.js';
import { connectionState, missingReason, readingNotice, sensorState } from './nodeHealth.js';

const now = new Date('2026-11-26T01:00:10Z');

describe('connectionState', () => {
  it('phân biệt online, offline, chưa từng kết nối và chưa rõ', () => {
    expect(connectionState(rest.node_status)).toEqual({ tone: 'ok', text: 'Trực tuyến' });
    expect(connectionState({ ...rest.node_status, online: false })).toEqual({ tone: 'off', text: 'Ngoại tuyến' });
    expect(connectionState({ online: false, last_seen_at: null }).text).toBe('Chưa từng kết nối');
    expect(connectionState(null).tone).toBe('unknown');
  });
});

describe('sensorState và missingReason', () => {
  const flags = { sds011: 'ok', sgp40: 'warming_up', scd40: 'error' };

  it('đổi cờ cảm biến thành mức màu', () => {
    expect(sensorState(flags, 'sds011').tone).toBe('ok');
    expect(sensorState(flags, 'sgp40')).toEqual({ tone: 'warn', text: 'Đang khởi động' });
    expect(sensorState(flags, 'scd40').tone).toBe('off');
    expect(sensorState(null, 'scd40')).toEqual({ tone: 'unknown', text: '—' });
  });

  it('chỉ giải thích ô trống khi cảm biến không ở trạng thái ok', () => {
    expect(missingReason(flags, 'sds011')).toBeNull();
    expect(missingReason(flags, 'scd40')).toBe('Lỗi');
    expect(missingReason(null, 'scd40')).toBeNull();
  });
});

describe('readingNotice', () => {
  it('không nhắc khi số đo còn mới', () => {
    expect(readingNotice({ timestamp: '2026-11-26T01:00:00Z' }, now)).toBeNull();
  });

  it('nhắc khi số đo cũ hơn 30 giây', () => {
    expect(readingNotice({ timestamp: '2026-11-26T00:58:00Z' }, now)).toBe('Số đo mới nhất từ 2 phút trước.');
  });

  it('nhắc khi nút chưa đồng bộ giờ', () => {
    expect(readingNotice({ timestamp: null }, now)).toMatch(/chưa đồng bộ giờ/);
    expect(readingNotice(null, now)).toBeNull();
  });
});

describe('formatAgo', () => {
  it('ghi thời gian tương đối', () => {
    expect(secondsSince('2026-11-26T01:00:05Z', now)).toBe(5);
    expect(formatAgo('2026-11-26T01:00:05Z', now)).toBe('5 giây trước');
    expect(formatAgo('2026-11-26T00:57:10Z', now)).toBe('3 phút trước');
    expect(formatAgo('2026-11-25T23:00:10Z', now)).toBe('2 giờ trước');
    expect(formatAgo('2026-11-24T01:00:00Z', now)).toBe('24/11/2026 08:00');
    expect(formatAgo(null, now)).toBe('—');
  });

  it('đồng hồ máy lệch về sau không cho số âm', () => {
    expect(secondsSince('2026-11-26T01:00:20Z', now)).toBe(0);
  });
});
