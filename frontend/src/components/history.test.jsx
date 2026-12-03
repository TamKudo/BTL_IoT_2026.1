import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { createMockApi } from '../api/mock.js';
import { MEASUREMENTS } from '../lib/format.js';
import { buildWindow } from '../lib/history.js';
import { loadHistory } from './History.jsx';
import { TimeChart } from './TimeChart.jsx';

const T0 = Date.parse('2026-11-26T01:00:00.000Z');
const at = (s) => T0 + s * 1000;
const pm25 = MEASUREMENTS.find((m) => m.key === 'pm25');

describe('loadHistory', () => {
  it('đọc số đo, nhãn và sự kiện trong khung từ API giả lập', async () => {
    const frame = buildWindow(at(300), 600);
    const data = await loadHistory(createMockApi(), { node: { node_id: 'N01', room_id: 'R01' }, homeId: 'H01', frame });

    expect(data.readings.map((r) => r.seq)).toEqual([120]);
    expect(data.labels.map((l) => l.label_id)).toEqual(['L001']);
    expect(data.events.map((e) => e.event_id)).toEqual(['E001']);
    expect(data.truncated).toBe(false);
  });

  it('khung không giao với dữ liệu thì trả rỗng', async () => {
    const frame = buildWindow(at(-3600), 600);
    const data = await loadHistory(createMockApi(), { node: { node_id: 'N01', room_id: 'R01' }, homeId: 'H01', frame });
    expect([data.readings, data.labels, data.events].map((x) => x.length)).toEqual([0, 0, 0]);
  });

  it('gửi đúng bộ lọc và bỏ sự kiện của nút khác cùng phòng', async () => {
    const calls = {};
    const api = {
      listReadings: async (f) => ((calls.readings = f), { items: [], truncated: true }),
      listLabels: async (f) => ((calls.labels = f), { items: [] }),
      listEvents: async (f) => ((calls.events = f), { items: [{ event_id: 'E1', node_id: 'N01' }, { event_id: 'E2', node_id: 'N02' }] }),
    };
    const frame = buildWindow(at(3600), 3600);

    const data = await loadHistory(api, { node: { node_id: 'N01', room_id: 'R01' }, homeId: 'H01', frame });

    expect(calls.readings).toEqual({ node_id: 'N01', from: frame.from, to: frame.to });
    expect(calls.labels).toEqual({ home_id: 'H01', room_id: 'R01', from: frame.from, to: frame.to });
    expect(calls.events).toEqual(calls.labels);
    expect(data.events.map((e) => e.event_id)).toEqual(['E1']);
    expect(data.truncated).toBe(true);
  });
});

describe('TimeChart', () => {
  const frame = buildWindow(at(60), 60);
  const render = (points, bands = []) =>
    renderToStaticMarkup(<TimeChart measurement={pm25} points={points} bands={bands} frame={frame} tickMinutes={1} />);

  it('mất dữ liệu thì vẽ nhiều đoạn, không nối liền', () => {
    const points = [0, 1, 2, 20, 21, 40].map((s) => ({ t: at(s), v: s }));
    const html = render(points);

    expect(html.match(/<polyline/g)).toHaveLength(2);
    expect(html.match(/<circle/g)).toHaveLength(1);
  });

  it('tô một vùng cho mỗi nhãn và sự kiện, có chú thích tên nguồn', () => {
    const bands = [
      { kind: 'label', id: 'L1', span: [at(5), at(15)], sourceLabel: 'frying' },
      { kind: 'event', id: 'E1', span: [at(8), at(30)], sourceLabel: null },
    ];
    const html = render([{ t: at(1), v: 3 }], bands);

    expect(html).toContain('<title>Nhãn L1: Chiên xào</title>');
    expect(html).toContain('<title>Sự kiện E1: —</title>');
  });

  it('không có số đo hợp lệ thì báo rõ, không vẽ đường', () => {
    const html = render([{ t: at(1), v: null }]);
    expect(html).toContain('Không có dữ liệu trong khoảng này');
    expect(html).not.toContain('<polyline');
  });
});
