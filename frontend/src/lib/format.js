// Hàm định dạng dùng chung cho dashboard: null, giờ Việt Nam, tên nhãn, đơn vị.

export const TIME_ZONE = 'Asia/Ho_Chi_Minh';
export const EMPTY = '—';

// Mã lớp cố định theo mục 3 của docs/Data_API_Contract.md.
export const SOURCE_LABELS = {
  incense: 'Thắp hương',
  frying: 'Chiên xào',
  boiling: 'Nấu canh / luộc',
  mosquito_incense: 'Hương muỗi',
  cleaning: 'Hóa chất tẩy rửa',
  occupied_room: 'Đông người / bí phòng',
  outdoor_inflow: 'Ô nhiễm ngoài trời tràn vào',
  background: 'Mức nền',
  unknown: 'Không xác định',
  mixed: 'Nhiều nguồn đồng thời',
};

// Các kênh đo trong telemetry v1 (SDS011 + SGP41 + SCD40).
export const MEASUREMENTS = [
  { key: 'pm25', name: 'PM2.5', unit: 'µg/m³', digits: 0 },
  { key: 'pm10', name: 'PM10', unit: 'µg/m³', digits: 0 },
  { key: 'voc_raw', name: 'VOC raw', unit: 'ticks', digits: 0 },
  { key: 'nox_raw', name: 'NOx raw', unit: 'ticks', digits: 0 },
  { key: 'co2', name: 'CO₂', unit: 'ppm', digits: 0 },
  { key: 'temperature', name: 'Nhiệt độ', unit: '°C', digits: 1 },
  { key: 'humidity', name: 'Độ ẩm', unit: '%RH', digits: 1 },
];

const SENSOR_FLAG_TEXT = {
  ok: 'Bình thường',
  warming_up: 'Đang khởi động',
  stale: 'Dữ liệu cũ',
  error: 'Lỗi',
};

const DECISION_TEXT = {
  accepted: 'Chấp nhận',
  uncertain: 'Chưa chắc chắn',
  mixed: 'Nhiều nguồn',
};

function isMissing(value) {
  return value === null || value === undefined || (typeof value === 'number' && Number.isNaN(value));
}

export function labelName(code) {
  if (isMissing(code)) return EMPTY;
  return SOURCE_LABELS[code] ?? code;
}

export function sensorFlagText(flag) {
  if (isMissing(flag)) return EMPTY;
  return SENSOR_FLAG_TEXT[flag] ?? flag;
}

export function decisionText(status) {
  if (isMissing(status)) return EMPTY;
  return DECISION_TEXT[status] ?? status;
}

export function formatNumber(value, digits = 0) {
  if (isMissing(value)) return EMPTY;
  return value.toLocaleString('vi-VN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatMeasurement(value, unit, digits = 0) {
  if (isMissing(value)) return EMPTY;
  return `${formatNumber(value, digits)} ${unit}`;
}

// Confidence null nghĩa là chưa có xác suất có ý nghĩa, không phải 0%.
export function formatConfidence(confidence) {
  if (isMissing(confidence)) return 'chưa có';
  return `${Math.round(confidence * 100)}%`;
}

export function formatRatio(ratio) {
  if (isMissing(ratio)) return EMPTY;
  return `${Math.round(ratio * 100)}%`;
}

// Chỉ nhận chuỗi ISO 8601 có múi giờ rõ ràng (Z hoặc +hh:mm); chuỗi khác trả null.
export function parseUtc(iso) {
  if (typeof iso !== 'string' || !/(Z|[+-]\d{2}:\d{2})$/.test(iso)) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

function vnParts(date) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date);
  return Object.fromEntries(parts.map((p) => [p.type, p.value]));
}

// Hiển thị "dd/mm/yyyy HH:MM" (hoặc kèm giây) theo giờ Việt Nam.
export function formatVnTime(iso, { seconds = false, date = true } = {}) {
  const parsed = parseUtc(iso);
  if (!parsed) return EMPTY;
  const p = vnParts(parsed);
  const time = seconds ? `${p.hour}:${p.minute}:${p.second}` : `${p.hour}:${p.minute}`;
  return date ? `${p.day}/${p.month}/${p.year} ${time}` : time;
}

export function formatDuration(totalSeconds) {
  if (isMissing(totalSeconds)) return EMPTY;
  const s = Math.max(0, Math.round(totalSeconds));
  if (s < 60) return `${s} giây`;
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  if (hours === 0) return `${minutes} phút`;
  return minutes === 0 ? `${hours} giờ` : `${hours} giờ ${minutes} phút`;
}

// Ngày thứ Hai (giờ Việt Nam) của tuần chứa thời điểm `date`, dạng YYYY-MM-DD.
export function vnWeekStart(date = new Date()) {
  const p = vnParts(date);
  const local = Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day));
  const weekday = new Date(local).getUTCDay(); // 0 = Chủ nhật
  const offset = (weekday + 6) % 7;
  return new Date(local - offset * 864e5).toISOString().slice(0, 10);
}

export function addDays(ymd, days) {
  const base = Date.parse(`${ymd}T00:00:00Z`);
  return new Date(base + days * 864e5).toISOString().slice(0, 10);
}
