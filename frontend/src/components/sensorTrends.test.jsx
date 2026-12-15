import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { SensorTrends, distinctScdSamples } from './SensorTrends.jsx';

const at = '2026-12-05T10:00:10.000Z';
const rows = [
  { scd40_sample_at: at, co2: 800, humidity: 62 },
  { scd40_sample_at: at, co2: 800, humidity: 62 },
  { scd40_sample_at: '2026-12-05T10:00:05.000Z', co2: 790, humidity: 60 },
];

describe('SensorTrends', () => {
  it('chỉ đếm các mẫu SCD40 có thời điểm khác nhau', () => {
    expect(distinctScdSamples(rows)).toHaveLength(2);
  });

  it('hiện độ tăng và nhãn mẫu mới từ dữ liệu thật', () => {
    const html = renderToStaticMarkup(<SensorTrends
      recent={{ ok: true, value: { items: rows } }} latest={rows[0]}
      now={new Date('2026-12-05T10:00:12.000Z')}
    />);
    expect(html).toContain('Mẫu mới · 2 giây');
    expect(html).toContain('+10 ppm');
    expect(html).toContain('+2,0 %RH');
  });

  it('hiện mẫu cũ khi mất dữ liệu và không bịa số đo', () => {
    const html = renderToStaticMarkup(<SensorTrends
      recent={{ ok: true, value: { items: [] } }} latest={{ scd40_sample_at: at }}
      now={new Date('2026-12-05T10:01:00.000Z')}
    />);
    expect(html).toContain('Mẫu cũ · 50 giây');
    expect(html).toContain('Chưa đủ hai mẫu mới để vẽ');
  });
});
