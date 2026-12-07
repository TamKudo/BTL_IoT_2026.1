// Cảnh báo trên Dashboard (A1–A3), tính từ dữ liệu tab Tổng quan đã đọc:
//   A1: sự kiện phát thải đang diễn ra (event chưa có end_at);
//   A2: PM2.5 hoặc CO₂ của số đo mới nhất vượt mức tham khảo;
//   A3: nút mất kết nối, số đo cũ hoặc cảm biến báo lỗi.
// Đây là nhắc nhở thông gió và tình trạng thiết bị, không phải cảnh báo y tế.
import { STALE_READING_S } from './nodeHealth.js';
import {
  SENSORS,
  decisionText,
  formatAgo,
  formatNumber,
  formatVnTime,
  labelName,
  secondsSince,
  sensorFlagText,
} from './format.js';

// PM2.5: mốc AQI 2024 của US EPA (35,5 = "kém với nhóm nhạy cảm", 55,5 = "kém"). EPA tính các mốc này
// trên trung bình 24 giờ; ở đây áp lên số đo tức thời nên chỉ là mức tham khảo để nhắc.
// CO₂: 1000 ppm là mức thường dùng để nhắc thông gió trong nhà; 1500 ppm là phòng rất bí.
export const THRESHOLDS = [
  { key: 'pm25', sensor: 'sds011', name: 'PM2.5', unit: 'µg/m³', digits: 0, warn: 35.5, danger: 55.5 },
  { key: 'co2', sensor: 'scd40', name: 'CO₂', unit: 'ppm', digits: 0, warn: 1000, danger: 1500 },
];

const LEVEL_RANK = { danger: 0, warn: 1, info: 2 };

function sensorName(key) {
  return SENSORS.find((s) => s.key === key)?.name ?? key;
}

// A3: tình trạng kết nối và cảm biến của một nút.
function deviceAlerts({ node, status, latest }, now) {
  const where = `${node.node_id} (phòng ${node.room_id})`;
  if (!status.ok) {
    return [{ level: 'warn', kind: 'device', title: `Không đọc được trạng thái nút ${where}`, detail: '' }];
  }
  const s = status.value;
  if (!s.online) {
    const detail = s.last_seen_at ? `Lần cuối thấy ${formatAgo(s.last_seen_at, now)}.` : 'Nút chưa từng gửi dữ liệu.';
    return [{ level: 'danger', kind: 'device', title: `Nút ${where} mất kết nối`, detail }];
  }
  const alerts = [];
  const reading = latest.ok ? latest.value : null;
  const age = reading?.timestamp ? secondsSince(reading.timestamp, now) : null;
  if (age !== null && age > STALE_READING_S) {
    alerts.push({
      level: 'warn',
      kind: 'device',
      title: `Nút ${where} không gửi số đo mới`,
      detail: `Số đo mới nhất từ ${formatAgo(reading.timestamp, now)}.`,
    });
  }
  const flags = reading?.sensor_flags ?? s.sensor_flags ?? {};
  for (const { key } of SENSORS) {
    const flag = flags[key];
    if (flag === 'error' || flag === 'stale') {
      alerts.push({
        level: flag === 'error' ? 'danger' : 'warn',
        kind: 'device',
        title: `Cảm biến ${sensorName(key)} ở nút ${node.node_id}: ${sensorFlagText(flag).toLowerCase()}`,
        detail: 'Kiểm tra dây nối và nguồn của cảm biến.',
      });
    }
  }
  return alerts;
}

// A2: chỉ xét số đo còn mới, cảm biến tạo ra kênh đó đang 'ok' và giá trị khác null.
function thresholdAlerts({ node, status, latest }, now) {
  if (!status.ok || !status.value.online || !latest.ok) return [];
  const reading = latest.value;
  const age = reading.timestamp ? secondsSince(reading.timestamp, now) : null;
  if (age === null || age > STALE_READING_S) return [];
  const alerts = [];
  for (const t of THRESHOLDS) {
    const value = reading[t.key];
    if (value === null || value === undefined || reading.sensor_flags?.[t.sensor] !== 'ok') continue;
    const level = value >= t.danger ? 'danger' : value >= t.warn ? 'warn' : null;
    if (!level) continue;
    const mark = level === 'danger' ? t.danger : t.warn;
    alerts.push({
      level,
      kind: 'threshold',
      title: `${t.name} ở phòng ${node.room_id} đang ${level === 'danger' ? 'rất cao' : 'cao'}: ${formatNumber(value, t.digits)} ${t.unit}`,
      detail: `Từ mức ${formatNumber(mark, t.key === 'pm25' ? 1 : 0)} ${t.unit} trở lên. Nên mở cửa hoặc bật quạt hút để thông gió.`,
    });
  }
  return alerts;
}

// A1: mỗi sự kiện chưa đóng là một cảnh báo; nêu nguồn dự đoán gần nhất nếu đã có.
function eventAlerts(events, now) {
  return events
    .filter((e) => e.end_at === null)
    .map((e) => {
      const p = e.latest_prediction;
      const guess = p ? `Dự đoán: ${labelName(p.source_label)} (${decisionText(p.decision_status).toLowerCase()}).` : 'Chưa có dự đoán nguồn.';
      return {
        level: 'warn',
        kind: 'event',
        title: `Đang có sự kiện phát thải ở phòng ${e.room_id} từ ${formatVnTime(e.start_at, { seconds: false, date: false })} (${formatAgo(e.start_at, now)})`,
        detail: `${guess} Xem chi tiết ở tab Sự kiện.`,
      };
    });
}

// Gộp và sắp: mức nặng trước; cùng mức thì sự kiện, rồi ngưỡng, rồi thiết bị.
export function buildAlerts({ snapshots = [], events = [], now = new Date() }) {
  const kindRank = { event: 0, threshold: 1, device: 2 };
  const alerts = [
    ...eventAlerts(events, now),
    ...snapshots.flatMap((s) => [...thresholdAlerts(s, now), ...deviceAlerts(s, now)]),
  ];
  return alerts.sort((a, b) => LEVEL_RANK[a.level] - LEVEL_RANK[b.level] || kindRank[a.kind] - kindRank[b.kind]);
}

// Bộ lọc đọc sự kiện cho cảnh báo: sự kiện chưa đóng luôn giao với khoảng [now - 1 giờ, now).
export function openEventFilters(homeId, nowMs) {
  return {
    home_id: homeId,
    from: new Date(nowMs - 3600 * 1000).toISOString(),
    to: new Date(nowMs).toISOString(),
  };
}

export function alertTitle(alerts, baseTitle) {
  const serious = alerts.filter((a) => a.level !== 'info').length;
  return serious > 0 ? `(${serious}) ${baseTitle}` : baseTitle;
}
