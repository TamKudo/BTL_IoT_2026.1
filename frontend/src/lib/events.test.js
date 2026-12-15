import { describe, expect, it } from 'vitest';
import flow from '../../../contracts/fixtures/event_flow.json';
import {
  FEATURES,
  answerText,
  compareWithTruth,
  contextText,
  eventDurationS,
  eventFilters,
  finalMlPrediction,
  formatFeature,
  groupPredictions,
  methodText,
  questionAnswerStates,
  questionPredictionIds,
  windowText,
} from './events.js';

const NOW = Date.parse('2026-11-26T02:00:00.000Z');
const feature = (key) => FEATURES.find((f) => f.key === key);
const preds = flow.event_detail_response.predictions;

describe('eventFilters', () => {
  it('tạo khoảng [now - 24h, now) và bỏ các bộ lọc rỗng', () => {
    expect(eventFilters({ homeId: 'H01', roomId: '', sourceLabel: '', rangeId: '24h', nowMs: NOW })).toEqual({
      home_id: 'H01',
      from: '2026-11-25T02:00:00.000Z',
      to: '2026-11-26T02:00:00.000Z',
    });
  });

  it('"Tất cả" không gửi from/to; phòng và nguồn đi kèm khi có', () => {
    expect(eventFilters({ homeId: 'H01', roomId: 'R01', sourceLabel: 'frying', rangeId: 'all', nowMs: NOW })).toEqual({
      home_id: 'H01',
      room_id: 'R01',
      source_label: 'frying',
    });
  });

  it('mã khoảng lạ thì về mặc định 7 ngày', () => {
    const f = eventFilters({ homeId: 'H01', rangeId: 'xx', nowMs: NOW });
    expect(Date.parse(f.to) - Date.parse(f.from)).toBe(7 * 86400 * 1000);
  });
});

describe('đặc trưng features_v1', () => {
  it('đủ 11 khóa đúng như fixture của contract', () => {
    expect(FEATURES.map((f) => f.key).sort()).toEqual(Object.keys(flow.event_detail_response.features.values).sort());
  });

  it('định dạng theo đơn vị, giữ null là "—" chứ không thành 0', () => {
    expect(formatFeature(feature('pm25_peak'), 39)).toBe('39 µg/m³');
    expect(formatFeature(feature('pm25_slope'), 0.42)).toBe('0,42 µg/m³/giây');
    expect(formatFeature(feature('pm25_pm10_ratio'), 0.85)).toBe('0,85');
    expect(formatFeature(feature('duration_s'), 120)).toBe('2 phút');
    expect(formatFeature(feature('valid_sample_ratio'), 0.97)).toBe('97%');
    expect(formatFeature(feature('co2_delta'), null)).toBe('—');
  });
});

describe('dự đoán', () => {
  it('tên phương pháp và mốc', () => {
    expect(methodText('rf')).toBe('Random Forest');
    expect(methodText('llm')).toBe('LLM xem lại');
    expect(windowText(60)).toBe('Mốc 60 giây');
    expect(windowText(null)).toBe('Kết quả cuối');
  });

  it('ghép lượt LLM vào ngay dưới dự đoán ML mà nó xem lại', () => {
    const groups = groupPredictions(preds);
    expect(groups.map((g) => g.prediction.prediction_id)).toEqual(['P001', 'P003']);
    expect(groups[0].reviews.map((r) => r.prediction_id)).toEqual(['P002']);
    expect(groups[1].reviews).toEqual([]);
  });

  it('lượt LLM không tìm thấy dự đoán gốc vẫn được hiện riêng', () => {
    const orphan = { ...preds[1], prediction_id: 'P9', review_of_prediction_id: 'PX' };
    expect(groupPredictions([preds[0], orphan]).map((g) => g.prediction.prediction_id)).toEqual(['P001', 'P9']);
  });

  it('chọn kết quả cuối của ML để so nhãn, bỏ qua LLM', () => {
    expect(finalMlPrediction(preds).prediction_id).toBe('P003');
    expect(finalMlPrediction(preds.slice(0, 2)).prediction_id).toBe('P001');
    expect(finalMlPrediction([preds[1]])).toBeNull();
  });

  it('chỉ hỏi lại câu trả lời cho dự đoán LLM có câu hỏi', () => {
    expect(questionPredictionIds(preds)).toEqual(['P002']);
    expect(questionPredictionIds([{ ...preds[1], follow_up_question: null }])).toEqual([]);
  });
});

describe('so với nhãn thật', () => {
  const label = (source_label) => ({ label_id: 'L1', source_label });
  it('khớp, lệch và chưa có nhãn', () => {
    expect(compareWithTruth({ source_label: 'frying' }, [label('frying')]).state).toBe('match');
    const miss = compareWithTruth({ source_label: 'unknown' }, [label('occupied_room')]);
    expect(miss).toEqual({ state: 'mismatch', text: 'Lệch: nhãn thực tế là Đông người / bí phòng' });
    expect(compareWithTruth({ source_label: 'frying' }, []).state).toBe('none');
    expect(compareWithTruth(null, [label('frying')]).state).toBe('none');
  });
});

describe('câu trả lời và ngữ cảnh', () => {
  const questions = [
    { prediction_id: 'q30', method: 'llm', window_s: 30, as_of: '2026-12-15T01:00:30.000Z', follow_up_question: 'Có chiên xào không?' },
    { prediction_id: 'q60', method: 'llm', window_s: 60, as_of: '2026-12-15T01:01:00.000Z', follow_up_question: ' Có  chiên xào không?\n' },
    { prediction_id: 'qEnd', method: 'llm', window_s: null, as_of: '2026-12-15T01:01:30.000Z', follow_up_question: 'Có mở cửa sổ không?' },
  ];

  it.each([false, 0, 'unknown'])('câu hỏi trùng dùng phản hồi đã có, giữ giá trị %s và không sửa dữ liệu gốc', (value) => {
    const record = { answer: value };
    const raw = { q30: { confirmation: record, error: null }, q60: { confirmation: null, error: null } };
    const result = questionAnswerStates(questions, raw);
    expect(result.q30).toEqual(raw.q30);
    expect(result.q60.confirmation).toBe(record);
    expect(result.q60.repeatedFrom.prediction_id).toBe('q30');
    expect(raw.q60.confirmation).toBeNull();
    expect(result.qEnd?.confirmation).toBeUndefined();
    expect(questionAnswerStates([questions[1]], { q60: raw.q60 }).q60.confirmation).toBeNull();
  });

  it('chưa trả lời thì chỉ để form ở mốc mới nhất, kể cả danh sách đảo thứ tự', () => {
    const result = questionAnswerStates([...questions].reverse(), {
      q30: { confirmation: null, error: null }, q60: { confirmation: null, error: null },
    });
    expect(result.q30.repeatedAt.prediction_id).toBe('q60');
    expect(result.q60.repeatedAt).toBeUndefined();
    expect(result.qEnd?.repeatedAt).toBeUndefined();
  });

  it('không che lỗi đọc phản hồi nếu chưa có phản hồi khác, ưu tiên phản hồi riêng khi có', () => {
    const error = new Error('offline');
    const result = questionAnswerStates(questions, {
      q30: { confirmation: null, error: null }, q60: { confirmation: null, error },
    });
    expect(result.q60.error).toBe(error);
    expect(result.q30.repeatedAt).toBeUndefined();
    const own = { confirmation: { answer: true }, error: null };
    expect(questionAnswerStates(questions, { q30: { confirmation: { answer: false } }, q60: own }).q60).toBe(own);
  });

  it('đổi câu trả lời Bot sang chữ', () => {
    expect(answerText(true)).toBe('Có');
    expect(answerText(false)).toBe('Không');
    expect(answerText(0)).toBe('0');
    expect(answerText('4-6')).toBe('4-6');
    expect(answerText('frying')).toBe('Chiên xào');
    expect(answerText(null)).toBe('—');
  });

  it('ngữ cảnh chỉ nêu trường có giá trị', () => {
    expect(contextText({ window_open: true, occupancy: 3 })).toBe('Cửa sổ mở, 3 người');
    expect(contextText({ hood_on: false, door_open: null })).toBe('Máy hút mùi tắt');
    expect(contextText({})).toBe('—');
    expect(contextText(null)).toBe('—');
  });
});

describe('thời lượng sự kiện', () => {
  it('đã đóng tính tới end_at, đang diễn ra tính tới bây giờ', () => {
    expect(eventDurationS({ start_at: '2026-11-26T01:00:00Z', end_at: '2026-11-26T01:02:00Z' }, NOW)).toBe(120);
    expect(eventDurationS({ start_at: '2026-11-26T01:00:00Z', end_at: null }, NOW)).toBe(3600);
    expect(eventDurationS({ start_at: 'sai', end_at: null }, NOW)).toBeNull();
  });
});
