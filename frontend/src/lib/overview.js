import { THRESHOLDS } from './alerts.js';
import { MEASUREMENTS, secondsSince, sensorFlagText } from './format.js';
import { STALE_READING_S } from './nodeHealth.js';

export const TREND_RANGES = [
  { name: '1 hour', hours: 1, bucket: 60 },
  { name: '6 hours', hours: 6, bucket: 60 },
  { name: '24 hours', hours: 24, bucket: 300 },
  { name: '7 days', hours: 168, bucket: 3600 },
];

export function systemCounts(snapshots, events) {
  return {
    total: snapshots.length,
    online: snapshots.filter((s) => s.status.ok && s.status.value.online).length,
    offline: snapshots.filter((s) => s.status.ok && !s.status.value.online).length,
    unknown: snapshots.filter((s) => !s.status.ok).length,
    active: events.filter((e) => e.end_at === null).length,
  };
}

export function metricState(snapshot, measurement, now) {
  const reading = snapshot?.latest.ok ? snapshot.latest.value : null;
  const value = reading?.[measurement.key];
  const flag = reading?.sensor_flags?.[measurement.sensor];
  if (flag && flag !== 'ok') return { tone: flag === 'error' ? 'off' : 'warn', text: sensorFlagText(flag) };
  if (value === null || value === undefined || !Number.isFinite(value)) return { tone: 'unknown', text: 'Chưa có số đo' };
  const age = secondsSince(measurement.sensor === 'scd40' ? reading.scd40_sample_at : reading.timestamp, now);
  if (age === null || age > STALE_READING_S || !snapshot?.status.ok || !snapshot.status.value.online) {
    return { tone: 'unknown', text: 'Dữ liệu cũ / chưa xác minh' };
  }
  if (flag !== 'ok') return { tone: 'unknown', text: 'Chưa rõ chất lượng mẫu' };
  const threshold = THRESHOLDS.find((t) => t.key === measurement.key);
  if (!threshold) return { tone: 'unknown', text: 'Chưa có ngưỡng đánh giá' };
  if (value >= threshold.danger) return { tone: 'off', text: 'Rất cao' };
  if (value >= threshold.warn) return { tone: 'warn', text: 'Cao' };
  return { tone: 'ok', text: 'Dưới mức nhắc nhở' };
}

// Chỉ vẽ giá trị đo thực, giữ null làm khoảng ngắt và loại mẫu SCD40 phát lặp.
export function recentValues(snapshot, measurement) {
  const rows = snapshot?.recent.ok ? snapshot.recent.value.items : [];
  const seen = new Set();
  let previous = null;
  return [...rows].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)).flatMap((row) => {
    if (measurement.sensor === 'scd40') {
      if (!row.scd40_sample_at || seen.has(row.scd40_sample_at)) return [];
      seen.add(row.scd40_sample_at);
    }
    const timestamp = Date.parse(row.timestamp);
    const gap = previous !== null && timestamp - previous > (measurement.sensor === 'scd40' ? 15000 : 5000);
    previous = timestamp;
    const value = row.sensor_flags?.[measurement.sensor] === 'ok' ? row[measurement.key] ?? null : null;
    return gap ? [null, value] : [value];
  });
}

export function aggregatePoints(data, key) {
  return (data?.items ?? []).map((row) => ({ t: Date.parse(row.timestamp), v: row.values[key] }));
}

export const TREND_MEASUREMENTS = MEASUREMENTS.filter((m) => m.key !== 'voc_raw');
