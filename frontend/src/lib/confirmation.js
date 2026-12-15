import { SOURCE_LABELS } from './format.js';

export function confirmationPayload(type, value, source = '') {
  let answer;
  if (type === 'boolean') {
    if (!['true', 'false'].includes(value)) throw new Error('Chọn Có hoặc Không.');
    answer = value === 'true';
  } else if (type === 'integer') {
    if (!/^\d+$/.test(value.trim()) || !Number.isSafeInteger(Number(value))) {
      throw new Error('Nhập số nguyên không âm trong phạm vi số nguyên an toàn của trình duyệt.');
    }
    answer = Number(value);
  } else {
    answer = value.trim();
    if (!answer || Array.from(answer).length > 200) throw new Error('Câu trả lời phải có từ 1 đến 200 ký tự.');
  }
  if (source && !Object.hasOwn(SOURCE_LABELS, source)) throw new Error('Nhãn xác nhận không hợp lệ.');
  return source ? { answer, confirmed_source_label: source } : { answer };
}

export function requestId() {
  if (globalThis.crypto.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = [...bytes].map((v) => v.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

// Mỗi thao tác giữ cùng key và payload cho mọi lần thử lại.
export function confirmationOperation(api, predictionId, payload, createKey = requestId) {
  const key = createKey();
  const body = structuredClone(payload);
  return async () => {
    const response = await api.submitPredictionConfirmation(predictionId, body, key);
    if (response?.prediction_id !== predictionId || !response.confirmation) {
      throw new Error('Chưa xác minh được kết quả lưu. Hãy kiểm tra lại phản hồi.');
    }
    return response.confirmation;
  };
}
