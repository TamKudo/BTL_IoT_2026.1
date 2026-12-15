import { useMemo, useState } from 'react';
import { formatNumber, formatVnTime, labelName } from '../lib/format.js';
import { nearestPoint, splitSegments, timeTicks, toIso, valueExtent } from '../lib/history.js';

const W = 760;
const H = 128;
const PAD = { left: 64, right: 12, top: 10, bottom: 24 };
const PLOT_W = W - PAD.left - PAD.right;
const PLOT_H = H - PAD.top - PAD.bottom;

// Mỗi loại vùng có một dải màu đậm riêng ở mép trên (row) để vẫn phân biệt được khi chồng nhau.
export const BAND_STYLE = {
  label: { fill: '#2da44e', name: 'Nhãn', row: 0 },
  event: { fill: '#bf8700', name: 'Sự kiện', row: 1 },
};
const STRIP_H = 5;

// Biểu đồ một kênh đo theo thời gian: đoạn liền, ngắt khi mất dữ liệu, tô vùng nhãn và sự kiện.
export function TimeChart({ measurement, points, bands, frame, tickMinutes, dateTicks = false }) {
  const [hover, setHover] = useState(null);
  const { fromMs, toMs } = frame;
  const valid = useMemo(() => points.filter((p) => p.v !== null), [points]);
  const extent = useMemo(() => valueExtent(valid), [valid]);
  const segments = useMemo(() => splitSegments(points), [points]);

  const x = (t) => PAD.left + ((t - fromMs) / (toMs - fromMs)) * PLOT_W;
  const y = (v) => PAD.top + (1 - (v - extent[0]) / (extent[1] - extent[0])) * PLOT_H;
  const lines = useMemo(() => extent ? segments.map((seg) =>
    seg.length === 1 ? <circle key={seg[0].t} cx={x(seg[0].t)} cy={y(seg[0].v)} r="2.5" fill="var(--primary)" />
      : <polyline key={seg[0].t} points={seg.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ')}
        fill="none" stroke="var(--primary)" strokeWidth="1.5" />,
  ) : null, [segments, extent, fromMs, toMs]);

  function onMove(evt) {
    const rect = evt.currentTarget.getBoundingClientRect();
    const t = fromMs + (((evt.clientX - rect.left) / rect.width) * W - PAD.left) / PLOT_W * (toMs - fromMs);
    setHover(t < fromMs || t > toMs ? null : nearestPoint(valid, t));
  }

  return (
    <figure className="chart">
      <figcaption>
        <span>
          {measurement.name} ({measurement.unit})
        </span>
        {hover && (
          <span className="muted">
            {formatVnTime(toIso(hover.t), { seconds: true, date: false })} ·{' '}
            {formatNumber(hover.v, measurement.digits)} {measurement.unit}
          </span>
        )}
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Biểu đồ ${measurement.name}`}
        onMouseMove={extent ? onMove : undefined}
        onMouseLeave={() => setHover(null)}
      >
        {bands.map((b) => {
          const style = BAND_STYLE[b.kind];
          const bx = x(b.span[0]);
          const bw = Math.max(1, x(b.span[1]) - bx);
          return (
            <g key={`${b.kind}-${b.id}`}>
              <title>{`${style.name} ${b.id}: ${labelName(b.sourceLabel)}`}</title>
              <rect x={bx} y={PAD.top} width={bw} height={PLOT_H} fill={style.fill} fillOpacity="0.07" />
              <rect x={bx} y={PAD.top + style.row * (STRIP_H + 1)} width={bw} height={STRIP_H} fill={style.fill} />
            </g>
          );
        })}
        <rect x={PAD.left} y={PAD.top} width={PLOT_W} height={PLOT_H} fill="none" stroke="#d0d7de" />
        {timeTicks(fromMs, toMs, tickMinutes).map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={PAD.top} y2={PAD.top + PLOT_H} stroke="#eaeef2" />
            <text x={x(t)} y={H - 6} textAnchor={dateTicks && x(t) > W - 100 ? 'end' : dateTicks && x(t) < 100 ? 'start' : 'middle'} className="axis">
              {formatVnTime(toIso(t), { date: dateTicks })}
            </text>
          </g>
        ))}
        {extent ? (
          <>
            <text x={PAD.left - 6} y={PAD.top + 10} textAnchor="end" className="axis">
              {formatNumber(extent[1], measurement.digits)}
            </text>
            <text x={PAD.left - 6} y={PAD.top + PLOT_H} textAnchor="end" className="axis">
              {formatNumber(extent[0], measurement.digits)}
            </text>
            {lines}
            {hover && <circle cx={x(hover.t)} cy={y(hover.v)} r="3.5" fill="#1f6feb" stroke="#fff" />}
          </>
        ) : (
          <text x={PAD.left + PLOT_W / 2} y={PAD.top + PLOT_H / 2} textAnchor="middle" className="axis">
            Không có dữ liệu trong khoảng này
          </text>
        )}
      </svg>
    </figure>
  );
}
