import { formatNumber, formatVnTime, parseUtc } from '../lib/format.js';

export function distinctScdSamples(readings) {
  const seen = new Set();
  return (readings ?? []).filter((row) => {
    if (!row.scd40_sample_at || seen.has(row.scd40_sample_at)) return false;
    seen.add(row.scd40_sample_at);
    return true;
  });
}

function Trend({ label, unit, values, color, digits }) {
  const valid = values.filter((value) => typeof value === 'number' && Number.isFinite(value)).reverse();
  const latest = valid.at(-1);
  const previous = valid.at(-2);
  const delta = latest !== undefined && previous !== undefined ? latest - previous : null;
  const min = Math.min(...valid);
  const range = Math.max(1, Math.max(...valid) - min);
  const points = valid.map((value, i) => `${5 + (90 * i) / (valid.length - 1)},${85 - (70 * (value - min)) / range}`).join(' ');

  return (
    <div className="trend-card">
      <div className="trend-title"><strong>{label}</strong><span>{delta === null ? 'Chờ mẫu tiếp theo' : `${delta > 0 ? '+' : ''}${formatNumber(delta, digits)} ${unit}`}</span></div>
      {valid.length > 1 ? (
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`Xu hướng ${label}`}>
          <polyline points={points} fill="none" stroke={color} strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
        </svg>
      ) : <p className="muted">Chưa đủ hai mẫu mới để vẽ.</p>}
    </div>
  );
}

export function SensorTrends({ recent, latest, now }) {
  const readings = recent?.ok ? recent.value.items : [];
  const samples = distinctScdSamples(readings);
  const sampleAt = latest?.scd40_sample_at;
  const parsed = parseUtc(sampleAt);
  const age = parsed ? Math.max(0, Math.floor((now.getTime() - parsed.getTime()) / 1000)) : null;
  return (
    <section className="sensor-trends" aria-label="Xu hướng SCD40">
      <div className="trend-title"><strong>Theo dõi CO₂ và độ ẩm</strong><span>{age === null ? 'Chưa có mẫu' : age <= 15 ? `Mẫu mới · ${age} giây` : `Mẫu cũ · ${age} giây`}</span></div>
      <p className="muted">SCD40 tạo mẫu mới khoảng 5 giây/lần. Thời điểm mẫu: {formatVnTime(sampleAt, { seconds: true })}.</p>
      {recent?.ok === false && <p className="warn-text">Chưa tải được lịch sử gần đây; số đo mới nhất vẫn hiển thị phía trên.</p>}
      <div className="trend-grid">
        <Trend label="CO₂" unit="ppm" digits={0} color="#17896e" values={samples.map((row) => row.co2)} />
        <Trend label="Độ ẩm" unit="%RH" digits={1} color="#4b89c8" values={samples.map((row) => row.humidity)} />
      </div>
    </section>
  );
}
