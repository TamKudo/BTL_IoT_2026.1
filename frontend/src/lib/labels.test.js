import { describe, expect, it, vi } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { labelDraft, labelLocalTime, labelOperation, labelPayload, labelUtcTime } from './labels.js';

const original = { ...rest.label_create_response, start_at: '2026-11-26T01:00:00.123Z', context: { fan_on: false, occupancy: 0 } };
const newDraft = () => ({ ...labelDraft(null, 'H01'), room_id: 'R01', source_label: 'frying', start: '2026-11-26T08:00' });

describe('Label form schema and time', () => {
  it('creates active labels with only POST fields; preserves false and zero', () => {
    const body = labelPayload({ ...newDraft(), fan_on: 'false', occupancy: '0' });
    expect(body).toEqual({ home_id: 'H01', room_id: 'R01', source_label: 'frying', start_at: '2026-11-26T01:00:00.000Z',
      context: { fan_on: false, occupancy: 0 }, details: null, label_quality: 'confirmed' });
  });
  it('keeps milliseconds and explicit nulls without an unintended PATCH', () => {
    const row = { ...original, context: { ...original.context, door_open: null } };
    const draft = labelDraft(row, 'H01');
    expect(draft.start).toBe('2026-11-26T08:00:00.123');
    expect(labelUtcTime(draft.start)).toBe(row.start_at);
    expect(() => labelPayload(draft, row)).toThrow('Chưa có thay đổi');
  });
  it('PATCH only sends changed fields and the current revision', () => {
    expect(labelPayload({ ...labelDraft(original), details: 'New note' }, original))
      .toEqual({ revision: original.revision, details: 'New note' });
    expect(labelPayload({ ...labelDraft(original), occupancy: '' }, original).context)
      .toEqual({ fan_on: false, occupancy: null });
  });
  it('completes with a later end, cancels and never reopens completed/cancelled', () => {
    const draft = labelDraft(original);
    expect(labelPayload({ ...draft, state: 'completed', end: '2026-11-26T08:01' }, original))
      .toEqual({ revision: original.revision, state: 'completed', end_at: '2026-11-26T01:01:00.000Z' });
    expect(labelPayload({ ...draft, state: 'cancelled' }, original).state).toBe('cancelled');
    for (const state of ['completed', 'cancelled']) {
      expect(() => labelPayload(draft, { ...original, state })).toThrow('không được phép');
    }
  });
  it.each([
    { room_id: 'bad id' }, { source_label: 'invented' }, { label_quality: 'bad' },
    { occupancy: '-1' }, { occupancy: '1.5' }, { occupancy: '9007199254740992' }, { fan_on: '1' },
    { start: '2026-02-30T10:00' },
  ])('rejects invalid form fields %j', (change) => {
    expect(() => labelPayload({ ...newDraft(), ...change })).toThrow();
  });
  it.each([
    { state: 'completed', end: '' }, { state: 'active', end: '2026-11-26T09:00' },
    { state: 'completed', end: '2026-11-26T08:00:00.123' }, { state: 'completed', end: '2026-11-26T07:59' },
  ])('rejects invalid state/end combinations %j', (change) => {
    expect(() => labelPayload({ ...labelDraft(original), ...change }, original)).toThrow();
  });
  it('converts VN wall time independently of host timezone', () => {
    expect(labelUtcTime('2026-12-01T00:30')).toBe('2026-11-30T17:30:00.000Z');
    expect(labelLocalTime('2026-11-30T17:30:00Z')).toBe('2026-12-01T00:30:00.000');
  });
});

describe('Label write retries', () => {
  it('retries creation with the same idempotency key and a snapshot of data', async () => {
    const saved = { ...original, revision: 1 };
    const api = { createLabel: vi.fn().mockRejectedValueOnce(new Error('network')).mockResolvedValue(saved) };
    const body = labelPayload(newDraft());
    const key = vi.fn(() => 'one-key');
    const submit = labelOperation(api, null, body, key);
    body.details = 'mutated after review';
    await expect(submit()).rejects.toThrow('network');
    await expect(submit()).resolves.toEqual(saved);
    expect(key).toHaveBeenCalledTimes(1);
    expect(api.createLabel.mock.calls[0]).toEqual(api.createLabel.mock.calls[1]);
    expect(api.createLabel.mock.calls[1][0].details).toBeNull();
    expect(api.createLabel.mock.calls[1][1]).toBe('one-key');
  });
  it('keeps original revision on PATCH retry, surfaces conflict', async () => {
    const conflict = Object.assign(new Error('conflict'), { status: 409 });
    const api = { patchLabel: vi.fn().mockRejectedValueOnce(new Error('network')).mockRejectedValue(conflict) };
    const payload = { revision: original.revision, details: 'new' };
    const submit = labelOperation(api, original, payload);
    await expect(submit()).rejects.toThrow('network');
    await expect(submit()).rejects.toMatchObject({ status: 409 });
    expect(api.patchLabel.mock.calls).toEqual([[original.label_id, payload], [original.label_id, payload]]);
  });
  it.each([{}, { label_id: 'another', revision: 2 }])('rejects an unverified response %j', async (saved) => {
    const submit = labelOperation({ patchLabel: async () => saved }, original, { revision: 1, details: 'new' });
    await expect(submit()).rejects.toThrow('Chưa xác minh');
  });
});
