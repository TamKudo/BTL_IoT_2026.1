// Logic thuần cho tab Sự kiện (D4): bộ lọc, đặc trưng features_v1, dự đoán và xác nhận.
import { EMPTY, formatDuration, formatNumber, formatRatio, labelName, parseUtc } from './format.js';

export const EVENT_RANGES = [
  { id: '24h', name: '24 giờ', seconds: 86400 },
  { id: '7d', name: '7 ngày', seconds: 7 * 86400 },
  { id: '30d', name: '30 ngày', seconds: 30 * 86400 },
  { id: 'all', name: 'Tất cả', seconds: null },
];

// Bộ lọc gửi lên GET /api/v1/events; khoảng là [now - seconds, now), bỏ khóa rỗng.
export function eventFilters({ homeId, roomId, sourceLabel, rangeId, nowMs }) {
  const range = EVENT_RANGES.find((r) => r.id === rangeId) ?? EVENT_RANGES[1];
  const filters = { home_id: homeId };
  if (roomId) filters.room_id = roomId;
  if (sourceLabel) filters.source_label = sourceLabel;
  if (range.seconds !== null) {
    filters.from = new Date(nowMs - range.seconds * 1000).toISOString();
    filters.to = new Date(nowMs).toISOString();
  }
  return filters;
}

// 11 đặc trưng features_v1 theo mục 6 của docs/Data_API_Contract.md.
export const FEATURES = [
  { key: 'pm25_peak', name: 'Đỉnh PM2.5', unit: 'µg/m³', digits: 0 },
  { key: 'pm25_delta', name: 'PM2.5 tăng so với nền', unit: 'µg/m³', digits: 0 },
  { key: 'pm25_slope', name: 'Tốc độ tăng PM2.5', unit: 'µg/m³/giây', digits: 2 },
  { key: 'pm10_peak', name: 'Đỉnh PM10', unit: 'µg/m³', digits: 0 },
  { key: 'pm25_pm10_ratio', name: 'Tỷ lệ đỉnh PM2.5/PM10', unit: '', digits: 2 },
  { key: 'voc_raw_delta', name: 'Chênh lệch VOC thô (âm = VOC tăng)', unit: 'ticks', digits: 0 },
  { key: 'co2_delta', name: 'CO₂ tăng', unit: 'ppm', digits: 0 },
  { key: 'temperature_delta', name: 'Nhiệt độ tăng', unit: '°C', digits: 1 },
  { key: 'humidity_delta', name: 'Độ ẩm tăng', unit: '%RH', digits: 1 },
  { key: 'duration_s', name: 'Thời lượng quan sát', kind: 'duration' },
  { key: 'valid_sample_ratio', name: 'Tỷ lệ mẫu hợp lệ', kind: 'ratio' },
];

export function formatFeature(feature, value) {
  if (feature.kind === 'duration') return formatDuration(value);
  if (feature.kind === 'ratio') return formatRatio(value);
  const text = formatNumber(value, feature.digits);
  return text === EMPTY || !feature.unit ? text : `${text} ${feature.unit}`;
}

const METHOD_TEXT = { rule: 'Luật', rf: 'Random Forest', xgb: 'XGBoost', llm: 'LLM xem lại' };

export function methodText(method) {
  return METHOD_TEXT[method] ?? method ?? EMPTY;
}

export function windowText(windowS) {
  return windowS === null || windowS === undefined ? 'Kết quả cuối' : `Mốc ${windowS} giây`;
}

// Thời lượng sự kiện; đang diễn ra thì tính tới nowMs.
export function eventDurationS(event, nowMs) {
  const start = parseUtc(event.start_at);
  const end = event.end_at === null ? nowMs : parseUtc(event.end_at)?.getTime();
  if (!start || end === undefined || end === null) return null;
  return Math.max(0, (end - start.getTime()) / 1000);
}

// Ghép mỗi dự đoán ML với các lượt LLM xem lại nó; LLM không tìm thấy gốc thì đứng riêng.
export function groupPredictions(predictions) {
  const ml = predictions.filter((p) => p.method !== 'llm');
  const ids = new Set(ml.map((p) => p.prediction_id));
  const reviewsOf = (id) => predictions.filter((p) => p.method === 'llm' && p.review_of_prediction_id === id);
  const groups = ml.map((p) => ({ prediction: p, reviews: reviewsOf(p.prediction_id) }));
  for (const p of predictions) {
    if (p.method === 'llm' && !ids.has(p.review_of_prediction_id)) groups.push({ prediction: p, reviews: [] });
  }
  return groups;
}

// Dự đoán ML dùng để so với nhãn thật: ưu tiên kết quả cuối, không thì mốc mới nhất.
export function finalMlPrediction(predictions) {
  const ml = predictions.filter((p) => p.method !== 'llm');
  return ml.find((p) => p.window_s === null) ?? ml[ml.length - 1] ?? null;
}

// So nhãn dự đoán với các nhãn thật (label_sessions) gắn với sự kiện.
export function compareWithTruth(prediction, labels) {
  if (labels.length === 0) return { state: 'none', text: 'Chưa có nhãn thực tế để đối chiếu' };
  if (!prediction) return { state: 'none', text: 'Chưa có dự đoán ML' };
  const truth = labels.map((l) => l.source_label);
  if (truth.includes(prediction.source_label)) return { state: 'match', text: 'Khớp nhãn thực tế' };
  return { state: 'mismatch', text: `Lệch: nhãn thực tế là ${truth.map(labelName).join(', ')}` };
}

export function answerText(answer) {
  if (answer === true) return 'Có';
  if (answer === false) return 'Không';
  if (typeof answer === 'number') return String(answer);
  if (typeof answer === 'string') return labelName(answer);
  return EMPTY;
}

const CONTEXT_TEXT = {
  door_open: ['Cửa ra vào mở', 'Cửa ra vào đóng'],
  window_open: ['Cửa sổ mở', 'Cửa sổ đóng'],
  fan_on: ['Quạt bật', 'Quạt tắt'],
  hood_on: ['Máy hút mùi bật', 'Máy hút mùi tắt'],
};

export function contextText(context) {
  if (!context) return EMPTY;
  const parts = Object.entries(CONTEXT_TEXT)
    .filter(([key]) => typeof context[key] === 'boolean')
    .map(([key, [on, off]]) => (context[key] ? on : off));
  if (Number.isInteger(context.occupancy)) parts.push(`${context.occupancy} người`);
  return parts.length ? parts.join(', ') : EMPTY;
}

// Các dự đoán LLM có câu hỏi cho người dùng, cần đọc lại câu trả lời qua API xác nhận.
export function questionPredictionIds(predictions) {
  return predictions.filter((p) => p.method === 'llm' && p.follow_up_question?.trim()).map((p) => p.prediction_id);
}

// Chỉ gộp câu hỏi trong chi tiết một event; giữ nguyên bản ghi phản hồi từ API.
// Giống Bot: chuẩn hóa khoảng trắng, dùng phản hồi đã có hoặc form ở mốc mới nhất.
export function questionAnswerStates(predictions, confirmations) {
  const groups = new Map();
  const states = { ...confirmations };
  const ordered = [...predictions].sort((a, b) => Date.parse(a.as_of) - Date.parse(b.as_of));
  for (const p of ordered) {
    if (p.method !== 'llm' || !p.follow_up_question?.trim()) continue;
    const question = p.follow_up_question.trim().replace(/\s+/gu, ' ');
    if (!groups.has(question)) groups.set(question, []);
    groups.get(question).push(p);
  }
  for (const group of groups.values()) {
    const answered = group.find((p) => confirmations[p.prediction_id]?.confirmation);
    const latest = group[group.length - 1];
    for (const p of group) {
      const own = confirmations[p.prediction_id];
      if (own?.confirmation) continue;
      if (answered) {
        states[p.prediction_id] = {
          ...own, error: null, confirmation: confirmations[answered.prediction_id].confirmation,
          repeatedFrom: answered,
        };
      } else if (p !== latest && confirmations[latest.prediction_id]?.error === null) {
        states[p.prediction_id] = { ...own, repeatedAt: latest };
      }
    }
  }
  return states;
}
