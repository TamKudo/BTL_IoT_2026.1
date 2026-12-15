import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { MEASUREMENTS } from '../lib/format.js';
import { buildWindow } from '../lib/history.js';
import { TimeChart } from './TimeChart.jsx';

const T0 = Date.parse('2026-11-26T01:00:00.000Z');
const at = (s) => T0 + s * 1000;
const pm25 = MEASUREMENTS.find((m) => m.key === 'pm25');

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

  it('25.000 mẫu dùng một polyline, không tạo một DOM node cho từng mẫu', () => {
    const points = Array.from({ length: 25000 }, (_, index) => ({ t: at(index), v: index % 100 }));
    const html = renderToStaticMarkup(<TimeChart measurement={pm25} points={points} bands={[]}
      frame={buildWindow(at(25000), 25000)} tickMinutes={60} />);
    expect(html.match(/<polyline/g)).toHaveLength(1);
    expect(html).not.toContain('<circle');
    expect(html).toContain('stroke="var(--primary)"');
  });
});
