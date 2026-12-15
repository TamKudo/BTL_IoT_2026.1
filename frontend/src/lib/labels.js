import { SOURCE_LABELS } from './format.js';
import { requestId } from './confirmation.js';

export const CONTEXT_FLAGS = [['door_open', 'Cửa ra vào'], ['window_open', 'Cửa sổ'], ['fan_on', 'Quạt'], ['hood_on', 'Hút mùi']];
export const LABEL_STATES = { active: ['active', 'completed', 'cancelled'], completed: ['completed', 'cancelled'], cancelled: [] };
export const LABEL_STATE_TEXT = { active: 'Đang hoạt động', completed: 'Đã hoàn tất', cancelled: 'Đã hủy' };
export const LABEL_QUALITY_TEXT = { confirmed: 'Đã xác nhận', uncertain: 'Chưa chắc chắn' };
export function labelLocalTime(iso) { return new Date(Date.parse(iso) + 7 * 36e5).toISOString().slice(0, 23); }
export function labelUtcTime(value) {
  const match = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?$/.exec(value);
  if (!match) throw new Error('Thời gian không hợp lệ.');
  const local = `${match[1]}:${match[2] ?? '00'}.${(match[3] ?? '').padEnd(3, '0')}`;
  const date = new Date(`${local}+07:00`);
  if (!Number.isFinite(date.getTime()) || labelLocalTime(date.toISOString()) !== local) throw new Error('Ngày/giờ không hợp lệ.');
  return date.toISOString();
}
export function labelDraft(label, homeId) {
  const context = label?.context ?? {};
  return { home_id: label?.home_id ?? homeId, room_id: label?.room_id ?? '', source_label: label?.source_label ?? '',
    start: labelLocalTime(label?.start_at ?? new Date().toISOString()), end: label?.end_at ? labelLocalTime(label.end_at) : '',
    state: label?.state ?? 'active', label_quality: label?.label_quality ?? 'confirmed', details: label?.details ?? '',
    ...Object.fromEntries(CONTEXT_FLAGS.map(([key]) => [key, typeof context[key] === 'boolean' ? String(context[key]) : ''])),
    occupancy: context.occupancy === null || context.occupancy === undefined ? '' : String(context.occupancy) };
}
export function labelPayload(draft, original) {
  if (![draft.home_id, draft.room_id].every((id) => /^[A-Za-z0-9_-]{1,64}$/.test(id))) throw new Error('Mã hộ/mã phòng chỉ gồm chữ, số, _ hoặc -, tối đa 64 ký tự.');
  if (!Object.hasOwn(SOURCE_LABELS, draft.source_label) || !['confirmed', 'uncertain'].includes(draft.label_quality)) throw new Error('Chọn nguồn và chất lượng nhãn hợp lệ.');
  const context = {};
  for (const [key] of CONTEXT_FLAGS) {
    if (!['', 'true', 'false'].includes(draft[key])) throw new Error('Ngữ cảnh boolean không hợp lệ.');
    if (draft[key] !== '') context[key] = draft[key] === 'true';
    else if (original && Object.hasOwn(original.context, key)) context[key] = null;
  }
  if (draft.occupancy !== '') {
    if (!/^\d+$/.test(draft.occupancy) || !Number.isSafeInteger(Number(draft.occupancy))) throw new Error('Số người phải là số nguyên không âm an toàn.');
    context.occupancy = Number(draft.occupancy);
  } else if (original && Object.hasOwn(original.context, 'occupancy')) context.occupancy = null;
  const body = { source_label: draft.source_label, start_at: labelUtcTime(draft.start), context,
    details: draft.details || null, label_quality: draft.label_quality };
  if (!original) return { home_id: draft.home_id, room_id: draft.room_id, ...body };
  if (!LABEL_STATES[original.state]?.includes(draft.state)) throw new Error('Chuyển trạng thái nhãn không được phép.');
  const end = draft.end ? labelUtcTime(draft.end) : null;
  if ((draft.state === 'active' && end) || (draft.state === 'completed' && !end) || (end && end <= body.start_at)) throw new Error('Kiểm tra trạng thái và giờ kết thúc: end phải sau start, active không có end.');
  const patch = { revision: original.revision };
  const stable = (v) => typeof v === 'object' && v !== null ? JSON.stringify(Object.entries(v).sort()) : JSON.stringify(v);
  for (const [key, value] of Object.entries({ ...body, state: draft.state, end_at: end })) {
    const old = ['start_at', 'end_at'].includes(key) && original[key] ? new Date(original[key]).toISOString() : original[key];
    if (stable(value) !== stable(old)) patch[key] = value;
  }
  if (Object.keys(patch).length === 1) throw new Error('Chưa có thay đổi để lưu.');
  return patch;
}
export function labelOperation(api, original, payload, createKey = requestId) {
  const body = structuredClone(payload);
  const key = original ? null : createKey();
  return async () => {
    const saved = original ? await api.patchLabel(original.label_id, body) : await api.createLabel(body, key);
    if (!saved?.label_id || !Number.isInteger(saved.revision) || (original && saved.label_id !== original.label_id)) throw new Error('Chưa xác minh được kết quả lưu; hãy thử lại cùng thao tác.');
    return saved;
  };
}
