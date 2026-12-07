// Xử lý dữ liệu cho tab Lịch sử: khung thời gian, chuỗi điểm, đoạn liền, vùng nhãn/sự kiện.
import { parseUtc } from './format.js';

// /readings không gộp mẫu: 6 giờ ở 1 Hz là ~21.600 bản ghi (44 trang × 500), đã là mức trần hợp lý.
export const RANGES = [
  { id: '15m', name: '15 phút', seconds: 900, tickMinutes: 5 },
  { id: '1h', name: '1 giờ', seconds: 3600, tickMinutes: 10 },
  { id: '6h', name: '6 giờ', seconds: 21600, tickMinutes: 60 },
];

// Telemetry 1 Hz: hai điểm cách nhau quá ngưỡng này coi là mất dữ liệu, không nối liền.
export const MAX_GAP_S = 5;

const VN_OFFSET_MS = 7 * 3600 * 1000;

export function toIso(ms) {
  return new Date(ms).toISOString();
}

// Khung [from, to) kết thúc ở `endMs`, dạng UTC 24 ký tự như backend yêu cầu.
export function buildWindow(endMs, seconds) {
  return { from: toIso(endMs - seconds * 1000), to: toIso(endMs), fromMs: endMs - seconds * 1000, toMs: endMs };
}

// Ô <input type="datetime-local"> nhập theo giờ Việt Nam ("2026-11-26T08:05") → mốc UTC (ms).
export function vnLocalToMs(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value ?? '');
  if (!match) return null;
  const [, y, mo, d, h, mi] = match.map(Number);
  return Date.UTC(y, mo - 1, d, h, mi) - VN_OFFSET_MS;
}

export function msToVnLocal(ms) {
  return new Date(ms + VN_OFFSET_MS).toISOString().slice(0, 16);
}

// Chuỗi điểm tăng dần theo thời gian cho một kênh đo; bỏ bản ghi không có timestamp.
export function toSeries(readings, key) {
  return readings
    .map((r) => ({ t: parseUtc(r.timestamp)?.getTime() ?? null, v: r[key] ?? null }))
    .filter((p) => p.t !== null)
    .sort((a, b) => a.t - b.t);
}

// Chia thành các đoạn liền: ngắt ở giá trị null và ở khoảng trống quá MAX_GAP_S.
export function splitSegments(points, maxGapS = MAX_GAP_S) {
  const segments = [];
  let current = [];
  let prevT = null;
  for (const p of points) {
    const gap = prevT !== null && p.t - prevT > maxGapS * 1000;
    if (p.v === null || gap) {
      if (current.length) segments.push(current);
      current = [];
    }
    if (p.v !== null) current.push(p);
    prevT = p.t;
  }
  if (current.length) segments.push(current);
  return segments;
}

// Khoảng mất dữ liệu trong khung, kể cả đầu và cuối khung, tính bằng giây.
export function missingSeconds(points, fromMs, toMs, maxGapS = MAX_GAP_S) {
  const times = points.filter((p) => p.v !== null).map((p) => p.t);
  if (times.length === 0) return Math.round((toMs - fromMs) / 1000);
  const edges = [fromMs, ...times, toMs];
  let missing = 0;
  for (let i = 1; i < edges.length; i += 1) {
    const gap = (edges.at(i) - edges.at(i - 1)) / 1000;
    if (gap > maxGapS) missing += gap;
  }
  return Math.round(missing);
}

// Miền giá trị trục y, nới 10% để đường không chạm mép; null nếu không có điểm.
export function valueExtent(points) {
  const values = points.map((p) => p.v).filter((v) => v !== null);
  if (values.length === 0) return null;
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const pad = (max - min) * 0.1;
  return [min - pad, max + pad];
}

// Cắt khoảng [start, end) vào khung; end null (đang diễn ra) kéo tới cuối khung.
export function clipInterval(startIso, endIso, fromMs, toMs) {
  const start = parseUtc(startIso)?.getTime();
  if (start === undefined) return null;
  const end = endIso === null ? toMs : parseUtc(endIso)?.getTime();
  if (end === undefined) return null;
  const s = Math.max(start, fromMs);
  const e = Math.min(end, toMs);
  return e > s ? [s, e] : null;
}

// Vùng tô lên biểu đồ: nhãn ground truth và sự kiện kèm nhãn dự đoán mới nhất.
export function buildBands(labels, events, fromMs, toMs) {
  const bands = [];
  for (const l of labels) {
    const span = clipInterval(l.start_at, l.end_at, fromMs, toMs);
    if (span) bands.push({ kind: 'label', id: l.label_id, span, sourceLabel: l.source_label });
  }
  for (const e of events) {
    const span = clipInterval(e.start_at, e.end_at, fromMs, toMs);
    if (span) bands.push({ kind: 'event', id: e.event_id, span, sourceLabel: e.latest_prediction?.source_label ?? null });
  }
  return bands;
}

// Mốc trục thời gian chia đều theo phút; giờ Việt Nam lệch đúng 7 giờ nên mốc tròn phút vẫn tròn.
export function timeTicks(fromMs, toMs, stepMinutes) {
  const step = stepMinutes * 60 * 1000;
  const ticks = [];
  for (let t = Math.ceil(fromMs / step) * step; t <= toMs; t += step) ticks.push(t);
  return ticks;
}

// Điểm gần nhất với thời điểm t (points đã sắp tăng dần), dùng cho chú thích khi rê chuột.
export function nearestPoint(points, t) {
  if (points.length === 0) return null;
  let lo = 0;
  let hi = points.length - 1;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (points.at(mid).t < t) lo = mid + 1;
    else hi = mid;
  }
  const after = points.at(lo);
  const before = lo > 0 ? points.at(lo - 1) : after;
  return Math.abs(before.t - t) <= Math.abs(after.t - t) ? before : after;
}
