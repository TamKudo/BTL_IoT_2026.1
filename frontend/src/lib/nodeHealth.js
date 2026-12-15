// Diễn giải trạng thái nút từ response /status và /latest thành chữ + mức màu cho giao diện.
import { formatAgo, secondsSince, sensorFlagText } from './format.js';

// Số đo mới nhất cũ hơn ngưỡng này thì nhắc người xem (khớp mốc offline 30 giây của backend).
export const STALE_READING_S = 30;

const FLAG_TONE = { ok: 'ok', warming_up: 'warn', stale: 'warn', error: 'off' };

export function connectionState(status) {
  if (!status) return { tone: 'unknown', text: 'Chưa rõ' };
  if (status.online) return { tone: 'ok', text: 'Trực tuyến' };
  if (status.last_seen_at === null) return { tone: 'off', text: 'Chưa từng kết nối' };
  return { tone: 'off', text: 'Ngoại tuyến' };
}

export function sensorState(flags, sensorKey) {
  const flag = flags?.[sensorKey] ?? null;
  return { tone: FLAG_TONE[flag] ?? 'unknown', text: sensorFlagText(flag) };
}

// Nhắc khi số đo hiển thị không còn mới, hoặc nút chưa đồng bộ giờ.
export function readingNotice(latest, now = new Date()) {
  if (!latest) return null;
  if (latest.timestamp === null) return 'Nút chưa đồng bộ giờ, chưa biết số đo này đo lúc nào.';
  const age = secondsSince(latest.timestamp, now);
  if (age !== null && age > STALE_READING_S) return `Số đo mới nhất từ ${formatAgo(latest.timestamp, now)}.`;
  return null;
}

// Lý do một ô số đo đang trống: dựa vào cờ của cảm biến tạo ra kênh đó.
export function missingReason(flags, sensorKey) {
  const flag = flags?.[sensorKey];
  if (!flag || flag === 'ok') return null;
  return sensorFlagText(flag);
}
