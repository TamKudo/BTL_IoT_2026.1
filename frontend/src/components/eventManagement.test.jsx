import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import { questionPredictionIds } from '../lib/events.js';
import { ConfirmationForm } from './ConfirmationForm.jsx';
import { EventDetail, EventList, loadEventDetail } from './Events.jsx';

const NOW = Date.parse('2026-11-26T02:00:00Z');
const api = createMockApi();

describe('Events management', () => {
  it('không tạo severity hay event type khi Backend không cung cấp', async () => {
    const list = await api.listEvents();
    const html = renderToStaticMarkup(<EventList events={list.items} nowMs={NOW} onSelect={() => {}} />);
    expect(html).toContain('Mã sự kiện');
    expect(html).toContain('Loại sự kiện');
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).not.toContain('<th>Severity</th>');
    expect(html).not.toContain('Critical');
  });
  it('không mất ML/LLM và snapshot, hiển thị câu trả lời false và 0', async () => {
    const data = await loadEventDetail(api, { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    for (const answer of [false, 0]) {
      data.confirmations.P002.confirmation = { answer, answered_at: '2026-11-26T01:00:00Z' };
      const html = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} api={{ mode: 'api' }} />);
      for (const prediction of data.detail.predictions) {
        expect(html).toContain(prediction.prediction_id);
        expect(html).toContain(prediction.model_version);
      }
      expect(html).toContain(answer === false ? 'Trả lời:</strong> Không' : 'Trả lời:</strong> 0');
      expect(html).not.toContain('Gửi phản hồi');
      expect(html).toContain('Bộ đặc trưng tại mốc dự đoán');
      expect(html).toContain('Bộ đặc trưng của lượt LLM');
      expect(html).toContain('Thông tin cảm biến');
    }
  });
  it('chặn form khi chưa đọc được confirmation; phần khác vẫn hiển thị', async () => {
    const data = await loadEventDetail({ ...api, getPredictionConfirmation: async () => { throw new ApiError(403, 'FORBIDDEN', 'denied'); } },
      { event: { event_id: 'E001' }, homeId: 'H01', nowMs: NOW });
    const html = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} api={{ mode: 'api' }} />);
    expect(html).not.toContain('Gửi phản hồi');
    expect(html).toContain('Token không có quyền');
    expect(html).toContain('Random Forest');
  });
  it('ground truth thiếu không bị coi là lệch; dùng home từ event detail', async () => {
    let filters;
    const data = await loadEventDetail({ ...api, listLabels: async (query) => { filters = query; return { items: [], truncated: true }; } },
      { event: { event_id: 'E001' }, homeId: 'wrong', nowMs: NOW });
    expect(filters.home_id).toBe(data.detail.home_id);
    expect(data.labelsIncomplete).toBe(true);
    const html = renderToStaticMarkup(<EventDetail data={data} nowMs={NOW} />);
    expect(html).toContain('Chưa đủ nhãn thực tế để đối chiếu');
    expect(html).not.toContain('Lệch:');
  });
  it('câu hỏi chỉ có khoảng trắng không được gửi xác nhận', () => {
    expect(questionPredictionIds([{ method: 'llm', prediction_id: 'p', follow_up_question: '   ' }])).toEqual([]);
  });
  it('lọc Home trong fixture không trộn dữ liệu hộ khác', async () => {
    expect((await api.listEvents({ home_id: 'other' })).items).toEqual([]);
  });
});

describe('Confirmation form', () => {
  it('fixture chỉ xem, không có form ghi', () => {
    const html = renderToStaticMarkup(<ConfirmationForm api={api} predictionId="p" onSaved={() => {}} />);
    expect(html).toContain('Chế độ dữ liệu mẫu chỉ xem');
    expect(html).not.toContain('<form');
  });
  it('kiểu trả lời và nhãn nguồn là lựa chọn riêng, mặc định text', () => {
    const html = renderToStaticMarkup(<ConfirmationForm api={{ mode: 'api' }} predictionId="p" onSaved={() => {}} />);
    expect(html).toContain('value="text" selected=""');
    expect(html).toContain('Không xác nhận nhãn nguồn');
    expect(html).toContain('Gửi phản hồi');
    expect(html).toContain('Kiểm tra kết quả');
    expect(html).toContain('Chỉ gửi một lần');
  });
});
