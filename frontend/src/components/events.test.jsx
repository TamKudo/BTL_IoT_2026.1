import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import rest from '../../../contracts/fixtures/rest_api.json';
import { EventDetail, EventList, Events, loadEventDetail } from './Events.jsx';

const NOW = Date.parse('2026-11-26T02:00:00.000Z');

function fakeApi(overrides = {}) {
  const base = createMockApi();
  return { ...base, ...overrides };
}

describe('loadEventDetail', () => {
  it('đọc chi tiết, nhãn thật gắn với sự kiện và câu trả lời của câu hỏi LLM (fixture)', async () => {
    const data = await loadEventDetail(createMockApi(), { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    expect(data.detail.predictions).toHaveLength(3);
    expect(data.labels.map((l) => l.label_id)).toEqual(['L001']);
    expect(data.labelsError).toBeNull();
    expect(data.confirmations).toEqual({ P002: { confirmation: null, error: null } });
  });

  it('gửi khoảng nhãn theo sự kiện và bỏ nhãn không thuộc label_ids', async () => {
    const calls = [];
    const api = fakeApi({
      getEvent: async () => ({ event_id: 'E9', room_id: 'R02', start_at: '2026-11-26T01:00:00Z', end_at: null, label_ids: ['L1'], predictions: [] }),
      listLabels: async (f) => (calls.push(f), { items: [{ label_id: 'L1' }, { label_id: 'L2' }] }),
    });
    const data = await loadEventDetail(api, { event: { event_id: 'E9' }, homeId: 'H01', nowMs: NOW });
    expect(calls).toEqual([{ home_id: 'H01', room_id: 'R02', from: '2026-11-26T01:00:00Z', to: '2026-11-26T02:00:00.000Z' }]);
    expect(data.labels.map((l) => l.label_id)).toEqual(['L1']);
  });

  it('không gọi API nhãn khi sự kiện chưa có nhãn', async () => {
    let called = false;
    const api = fakeApi({
      getEvent: async () => ({ event_id: 'E9', label_ids: [], predictions: [], start_at: '2026-11-26T01:00:00Z', end_at: null }),
      listLabels: async () => ((called = true), { items: [] }),
    });
    await loadEventDetail(api, { event: { event_id: 'E9' }, homeId: 'H01', nowMs: NOW });
    expect(called).toBe(false);
  });

  it('lỗi đọc nhãn hay câu trả lời chỉ đánh dấu phần đó', async () => {
    const boom = new ApiError(503, 'SERVICE_UNAVAILABLE', 'x');
    const api = fakeApi({
      listLabels: async () => Promise.reject(boom),
      getPredictionConfirmation: async () => Promise.reject(boom),
    });
    const data = await loadEventDetail(api, { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    expect(data.labels).toEqual([]);
    expect(data.labelsError).toBe(boom);
    expect(data.confirmations.P002).toEqual({ confirmation: null, error: boom });
    expect(data.detail.event_id).toBe('E001');
  });

  it('sự kiện không tồn tại thì báo lỗi NOT_FOUND', async () => {
    await expect(loadEventDetail(createMockApi(), { event: { event_id: 'E404' }, homeId: 'H01' })).rejects.toMatchObject({
      code: 'NOT_FOUND',
    });
  });
});

describe('API giả lập: câu trả lời xác nhận', () => {
  it('dự đoán có trong fixture thì trả confirmation null, không có thì 404', async () => {
    const api = createMockApi();
    expect(await api.getPredictionConfirmation('P002')).toEqual({ prediction_id: 'P002', event_id: 'E001', confirmation: null });
    await expect(api.getPredictionConfirmation('P999')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' });
  });
});

describe('Events', () => {
  it('render lần đầu hiện thanh lọc và trạng thái đang tải', () => {
    const html = renderToStaticMarkup(<Events api={createMockApi()} homeId="H01" defaultRange="all" />);
    expect(html).toContain('Tất cả');
    expect(html).toContain('Đang tải…');
    expect(html).toContain('Chiên xào');
  });
});

describe('EventList và EventDetail', () => {
  it('câu hỏi mốc 60 trùng mốc 30 đã trả lời trên Bot thì hiện phản hồi và ẩn form trùng', async () => {
    const data = await loadEventDetail(createMockApi(), { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    const original = data.detail.predictions.find((p) => p.prediction_id === 'P002');
    original.window_s = 30;
    original.as_of = '2026-11-26T01:00:33.000Z';
    data.detail.predictions.push({ ...original, prediction_id: 'P60', window_s: 60, as_of: '2026-11-26T01:01:00.000Z' });
    data.confirmations.P002.confirmation = { answer: false, answered_at: '2026-11-26T01:00:44.000Z' };
    data.confirmations.P60 = { confirmation: null, error: null };
    const html = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} api={{ mode: 'api' }} />);
    expect(html).toContain('Câu hỏi trùng, đã trả lời tại mốc 30 giây (P002).');
    expect(html.match(/Trả lời:<\/strong> Không/gu)).toHaveLength(2);
    expect(html).not.toContain('Chủ nhà chưa trả lời.');
    expect(html).not.toContain('confirmation-form');
    expect(data.confirmations.P60.confirmation).toBeNull();
  });

  it('hai câu trùng chưa trả lời chỉ hiện một form ở mốc mới nhất', async () => {
    const data = await loadEventDetail(createMockApi(), { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    const original = data.detail.predictions.find((p) => p.prediction_id === 'P002');
    original.window_s = 30;
    original.as_of = '2026-11-26T01:00:33.000Z';
    data.detail.predictions.push({ ...original, prediction_id: 'P60', window_s: 60, as_of: '2026-11-26T01:01:00.000Z' });
    data.confirmations.P60 = { confirmation: null, error: null };
    const html = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} api={{ mode: 'api' }} />);
    expect(html).toContain('Câu hỏi trùng, trả lời tại mốc 60 giây (P60).');
    expect(html.match(/class="confirmation-form"/gu)).toHaveLength(1);
  });

  it('bảng sự kiện hiện nguồn, quyết định và số nhãn', () => {
    const html = renderToStaticMarkup(<EventList events={rest.events.items} selectedId="E001" onSelect={() => {}} nowMs={NOW} />);
    expect(html).toContain('class="selected"');
    expect(html).toContain('Không xác định');
    expect(html).toContain('Chưa chắc chắn');
    expect(html).toContain('1 nhãn');
    expect(html).toContain('2 phút');
  });

  it('danh sách rỗng gợi ý chọn "Tất cả"', () => {
    expect(renderToStaticMarkup(<EventList events={[]} onSelect={() => {}} nowMs={NOW} />)).toContain('Tất cả');
  });

  it.each([-380, 0, 380, null])('hiện rõ chiều VOC và giữ nguyên delta %s', async (delta) => {
    const data = await loadEventDetail(createMockApi(), { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    data.detail.features.values.voc_raw_delta = delta;
    const html = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} />);
    expect(html).toContain(`<th>Chênh lệch VOC thô (âm = VOC tăng)</th><td>${delta === null ? '—' : `${delta} ticks`}</td>`);
  });

  it('chi tiết hiện so sánh nhãn thật, câu hỏi LLM và câu trả lời', async () => {
    const data = await loadEventDetail(createMockApi(), { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    const empty = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} />);
    expect(empty).toContain('Lệch: nhãn thực tế là Đông người / bí phòng');
    expect(empty).toContain('Lúc đó có bao nhiêu người trong phòng?');
    expect(empty).toContain('Chủ nhà chưa trả lời.');
    expect(empty).toContain('Kết quả cuối');
    expect(empty).toContain('97%');

    data.confirmations.P002.confirmation = {
      answer: 4,
      confirmed_source_label: 'occupied_room',
      context_patch: { occupancy: 4, window_open: false },
      answered_at: '2026-11-26T01:02:15.000Z',
      recorded_at: '2026-11-26T01:02:15.120Z',
    };
    const answered = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} />);
    expect(answered).toContain('Trả lời:</strong> 4');
    expect(answered).toContain('xác nhận nguồn: Đông người / bí phòng');
    expect(answered).toContain('Cửa sổ đóng, 4 người');
  });
});
