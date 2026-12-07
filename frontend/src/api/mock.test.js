import { describe, expect, it } from 'vitest';
import { createMockApi } from './mock.js';

describe('createMockApi', () => {
  const api = createMockApi();

  it('trả cùng dạng dữ liệu với API thật', async () => {
    const nodes = await api.listNodes('H01');
    expect(nodes.items[0].node_id).toBe('N01');
    expect(nodes.truncated).toBe(false);

    const status = await api.getNodeStatus('N01');
    expect(status.sensor_flags).toEqual({ sds011: 'ok', sgp40: 'ok', scd40: 'ok' });

    const latest = await api.getLatest('N01');
    expect(latest).toHaveProperty('pm25');
    expect(latest).not.toHaveProperty('pm1');
  });

  it('lọc readings theo khoảng [from, to)', async () => {
    const inside = await api.listReadings({ from: '2026-11-26T00:00:00Z', to: '2026-11-26T02:00:00Z' });
    const atTo = await api.listReadings({ to: '2026-11-26T01:00:00Z' });
    expect(inside.items).toHaveLength(1);
    expect(atTo.items).toHaveLength(0);
  });

  it('trả lỗi giống backend cho dữ liệu không có', async () => {
    await expect(api.getNodeStatus('N99')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' });
    await expect(api.getEvent('E999')).rejects.toMatchObject({ code: 'NOT_FOUND' });
    await expect(api.getWeeklyReport({ week_start: '2026-11-30', room_id: 'R01' })).rejects.toMatchObject({ code: 'NO_REPORT' });
    // Fixture chỉ có báo cáo phòng R01, không có báo cáo cả hộ.
    await expect(api.getWeeklyReport({ week_start: '2026-11-23' })).rejects.toMatchObject({ code: 'NO_REPORT' });
  });

  it('có chi tiết sự kiện kèm dự đoán ML và LLM', async () => {
    const event = await api.getEvent('E001');
    const methods = event.predictions.map((p) => p.method);
    expect(methods).toContain('llm');
    expect(methods.some((m) => m !== 'llm')).toBe(true);
  });

  it('mỗi lần gọi trả bản sao, sửa không ảnh hưởng lần sau', async () => {
    const first = await api.getWeeklyReport({ week_start: '2026-11-23', room_id: 'R01' });
    first.recommendations.push('sửa thử');
    const second = await api.getWeeklyReport({ week_start: '2026-11-23', room_id: 'R01' });
    expect(second.recommendations).toEqual([]);
  });
});
