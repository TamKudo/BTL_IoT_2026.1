import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/errors.js';
import { confirmationOperation, confirmationPayload } from './confirmation.js';

describe('Payload theo PredictionConfirmationIn', () => {
  it('giữ kiểu bool, số 0 và text, không tự xác nhận nhãn/context', () => {
    expect(confirmationPayload('boolean', 'false')).toEqual({ answer: false });
    expect(confirmationPayload('boolean', 'true')).toEqual({ answer: true });
    expect(confirmationPayload('integer', '0')).toEqual({ answer: 0 });
    expect(confirmationPayload('text', '  Có đang lau nhà  ')).toEqual({ answer: 'Có đang lau nhà' });
    expect(confirmationPayload('boolean', 'true', 'cleaning')).toEqual({ answer: true, confirmed_source_label: 'cleaning' });
    expect(confirmationPayload('integer', '4')).not.toHaveProperty('context_patch');
  });
  it.each([
    ['boolean', ''], ['integer', '-1'], ['integer', '1.5'], ['integer', ''],
    ['integer', '9007199254740992'], ['text', '   '], ['text', 'a'.repeat(201)],
  ])('từ chối %s = %s', (type, value) => {
    expect(() => confirmationPayload(type, value)).toThrow();
  });
  it('giới hạn 200 code points như Python, chặn nhãn lạ', () => {
    expect(confirmationPayload('text', '🙂'.repeat(200)).answer).toHaveLength(400);
    expect(() => confirmationPayload('text', '🙂'.repeat(201))).toThrow();
    expect(() => confirmationPayload('text', 'yes', 'invented')).toThrow();
  });
});

describe('POST retry idempotency', () => {
  it('lỗi mạng rồi thử lại giữ key/payload, không tự gửi lại', async () => {
    const payload = { answer: false };
    const record = { answer: false, answered_at: '2026-11-26T01:00:00.000Z' };
    const api = { submitPredictionConfirmation: vi.fn()
      .mockRejectedValueOnce(new ApiError(0, 'NETWORK_ERROR', 'network'))
      .mockResolvedValueOnce({ prediction_id: 'prediction', confirmation: record }) };
    const createKey = vi.fn(() => 'stable-uuid');
    const operation = confirmationOperation(api, 'prediction', payload, createKey);
    payload.answer = true;
    await expect(operation()).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
    expect(api.submitPredictionConfirmation).toHaveBeenCalledTimes(1);
    await expect(operation()).resolves.toEqual(record);
    expect(createKey).toHaveBeenCalledTimes(1);
    for (const args of api.submitPredictionConfirmation.mock.calls) expect(args).toEqual(['prediction', { answer: false }, 'stable-uuid']);
  });
  it('không coi response rỗng/sai prediction là đã ghi nhận', async () => {
    const api = { submitPredictionConfirmation: async () => ({ prediction_id: 'other', confirmation: { answer: 1 } }) };
    await expect(confirmationOperation(api, 'prediction', { answer: 1 }, () => 'uuid')()).rejects.toThrow('Chưa xác minh');
  });
});
