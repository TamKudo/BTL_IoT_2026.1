import { describe, expect, it } from 'vitest';
import {
  EMPTY,
  addDays,
  decisionText,
  formatConfidence,
  formatDuration,
  formatMeasurement,
  formatNumber,
  formatRatio,
  formatVnTime,
  labelName,
  parseUtc,
  sensorFlagText,
  vnWeekStart,
} from './format.js';

describe('giá trị thiếu', () => {
  it('null và undefined hiện dấu gạch, không hiện 0', () => {
    expect(formatNumber(null)).toBe(EMPTY);
    expect(formatNumber(undefined)).toBe(EMPTY);
    expect(formatNumber(Number.NaN)).toBe(EMPTY);
    expect(formatMeasurement(null, 'ppm')).toBe(EMPTY);
    expect(labelName(null)).toBe(EMPTY);
    expect(sensorFlagText(null)).toBe(EMPTY);
    expect(decisionText(undefined)).toBe(EMPTY);
    expect(formatRatio(null)).toBe(EMPTY);
    expect(formatDuration(null)).toBe(EMPTY);
  });

  it('số 0 thật vẫn hiện là 0', () => {
    expect(formatNumber(0)).toBe('0');
    expect(formatMeasurement(0, 'µg/m³')).toBe('0 µg/m³');
  });

  it('confidence null là "chưa có", không phải 0%', () => {
    expect(formatConfidence(null)).toBe('chưa có');
    expect(formatConfidence(0)).toBe('0%');
    expect(formatConfidence(0.724)).toBe('72%');
  });
});

describe('định dạng số', () => {
  it('dùng dấu phân cách kiểu Việt Nam', () => {
    expect(formatNumber(25000)).toBe('25.000');
    expect(formatNumber(25.44, 1)).toBe('25,4');
    expect(formatMeasurement(62.1, '%RH', 1)).toBe('62,1 %RH');
  });
});

describe('tên nhãn và trạng thái', () => {
  it('đổi mã lớp sang tên tiếng Việt', () => {
    expect(labelName('frying')).toBe('Chiên xào');
    expect(labelName('occupied_room')).toBe('Đông người / bí phòng');
    expect(labelName('unknown')).toBe('Không xác định');
  });

  it('mã lạ giữ nguyên để không giấu lỗi', () => {
    expect(labelName('smoking')).toBe('smoking');
  });

  it('đổi cờ cảm biến và trạng thái quyết định', () => {
    expect(sensorFlagText('warming_up')).toBe('Đang khởi động');
    expect(sensorFlagText('error')).toBe('Lỗi');
    expect(decisionText('uncertain')).toBe('Chưa chắc chắn');
  });
});

describe('thời gian', () => {
  it('đổi UTC sang giờ Việt Nam (UTC+7)', () => {
    expect(formatVnTime('2026-11-26T01:00:00.000Z')).toBe('26/11/2026 08:00');
    expect(formatVnTime('2026-11-26T01:00:05Z', { seconds: true })).toBe('26/11/2026 08:00:05');
    expect(formatVnTime('2026-11-26T01:00:00Z', { date: false })).toBe('08:00');
  });

  it('qua nửa đêm UTC+7 thì sang ngày mới', () => {
    expect(formatVnTime('2026-11-26T17:30:00Z')).toBe('27/11/2026 00:30');
  });

  it('từ chối chuỗi không có múi giờ hoặc sai định dạng', () => {
    expect(parseUtc('2026-11-26T01:00:00')).toBeNull();
    expect(parseUtc('không phải ngày')).toBeNull();
    expect(parseUtc(null)).toBeNull();
    expect(formatVnTime('2026-11-26T01:00:00')).toBe(EMPTY);
  });

  it('định dạng thời lượng', () => {
    expect(formatDuration(45)).toBe('45 giây');
    expect(formatDuration(120)).toBe('2 phút');
    expect(formatDuration(3600)).toBe('1 giờ');
    expect(formatDuration(4980)).toBe('1 giờ 23 phút');
  });

  it('tìm thứ Hai đầu tuần theo giờ Việt Nam', () => {
    expect(vnWeekStart(new Date('2026-11-26T01:00:00Z'))).toBe('2026-11-23'); // thứ Năm
    expect(vnWeekStart(new Date('2026-11-23T00:00:00Z'))).toBe('2026-11-23'); // thứ Hai
    // Chủ nhật 22h UTC = 05h thứ Hai giờ Việt Nam.
    expect(vnWeekStart(new Date('2026-11-29T22:00:00Z'))).toBe('2026-11-30');
    expect(addDays('2026-11-30', -7)).toBe('2026-11-23');
  });
});
