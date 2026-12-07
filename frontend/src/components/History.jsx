import { useEffect, useMemo, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import { MEASUREMENTS, formatDuration, formatVnTime, labelName, parseUtc } from '../lib/format.js';
import {
  RANGES,
  buildBands,
  buildWindow,
  missingSeconds,
  msToVnLocal,
  toSeries,
  vnLocalToMs,
} from '../lib/history.js';
import { BAND_STYLE, TimeChart } from './TimeChart.jsx';

// Đọc số đo, nhãn và sự kiện của một nút trong khung; nhãn và sự kiện lọc theo phòng của nút.
export async function loadHistory(api, { node, homeId, frame }) {
  const range = { from: frame.from, to: frame.to };
  const scope = { home_id: homeId, room_id: node.room_id, ...range };
  const [readings, labels, events] = await Promise.all([
    api.listReadings({ node_id: node.node_id, ...range }),
    api.listLabels(scope),
    api.listEvents(scope),
  ]);
  return {
    readings: readings.items,
    truncated: readings.truncated,
    labels: labels.items,
    events: events.items.filter((e) => e.node_id === node.node_id),
  };
}

export function useNodes(api, homeId) {
  const [nodes, setNodes] = useState({ items: [], error: null });
  useEffect(() => {
    let alive = true;
    api
      .listNodes(homeId)
      .then((r) => alive && setNodes({ items: r.items, error: null }))
      .catch((error) => alive && setNodes({ items: [], error }));
    return () => {
      alive = false;
    };
  }, [api, homeId]);
  return nodes;
}

function IntervalTable({ labels, events }) {
  const rows = [
    ...labels.map((l) => ({ kind: 'label', id: l.label_id, source: l.source_label, start: l.start_at, end: l.end_at })),
    ...events.map((e) => ({
      kind: 'event',
      id: e.event_id,
      source: e.latest_prediction?.source_label ?? null,
      start: e.start_at,
      end: e.end_at,
    })),
  ].sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  if (rows.length === 0) return <p className="muted">Không có nhãn hay sự kiện nào trong khoảng này.</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>Loại</th>
          <th>Mã</th>
          <th>Nguồn</th>
          <th>Bắt đầu</th>
          <th>Kết thúc</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${r.kind}-${r.id}`}>
            <td>
              <span className="swatch" style={{ background: BAND_STYLE[r.kind].fill }} /> {BAND_STYLE[r.kind].name}
            </td>
            <td>{r.id}</td>
            <td>{labelName(r.source)}</td>
            <td>{formatVnTime(r.start, { seconds: true })}</td>
            <td>{r.end === null ? 'đang diễn ra' : formatVnTime(r.end, { seconds: true })}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function History({ api, homeId }) {
  const nodes = useNodes(api, homeId);
  const [nodeId, setNodeId] = useState(null);
  const [rangeId, setRangeId] = useState('1h');
  const [endMs, setEndMs] = useState(() => Date.now());
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ loading: false, error: null, data: null });

  const node = nodes.items.find((n) => n.node_id === nodeId) ?? nodes.items[0] ?? null;
  const range = RANGES.find((r) => r.id === rangeId);
  const frame = useMemo(() => buildWindow(endMs, range.seconds), [endMs, range]);

  useEffect(() => {
    if (!node) return undefined;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    loadHistory(api, { node, homeId, frame })
      .then((data) => alive && setState({ loading: false, error: null, data }))
      .catch((error) => alive && setState({ loading: false, error, data: null }));
    return () => {
      alive = false;
    };
  }, [api, homeId, node, frame, reloadKey]);

  async function jumpToLatest() {
    try {
      const latest = await api.getLatest(node.node_id);
      setEndMs(parseUtc(latest.timestamp).getTime() + 1000);
    } catch (error) {
      setState((s) => ({ ...s, error }));
    }
  }

  if (nodes.error) return <p className="error">{friendlyError(nodes.error)}</p>;
  if (!node) return <p className="muted">Đang tải danh sách nút…</p>;

  const { data } = state;
  const bands = data ? buildBands(data.labels, data.events, frame.fromMs, frame.toMs) : [];
  const packets = data ? toSeries(data.readings, 'timestamp').map((p) => ({ ...p, v: 1 })) : [];

  return (
    <>
      <div className="toolbar controls">
        <label>
          Nút{' '}
          <select value={node.node_id} onChange={(e) => setNodeId(e.target.value)}>
            {nodes.items.map((n) => (
              <option key={n.node_id} value={n.node_id}>
                {n.node_id} · {n.room_id}
              </option>
            ))}
          </select>
        </label>
        <span>
          {RANGES.map((r) => (
            <button key={r.id} className={r.id === rangeId ? 'active' : ''} onClick={() => setRangeId(r.id)}>
              {r.name}
            </button>
          ))}
        </span>
        <label>
          Kết thúc lúc{' '}
          <input
            type="datetime-local"
            value={msToVnLocal(endMs)}
            onChange={(e) => {
              const ms = vnLocalToMs(e.target.value);
              if (ms !== null) setEndMs(ms);
            }}
          />
        </label>
        <button onClick={() => setEndMs(Date.now())}>Bây giờ</button>
        <button onClick={jumpToLatest}>Tới số đo mới nhất</button>
        <button onClick={() => setReloadKey((k) => k + 1)}>Tải lại</button>
      </div>

      <p className="muted">
        {formatVnTime(frame.from)} → {formatVnTime(frame.to)}
        {data &&
          ` · ${data.readings.length} bản ghi · mất dữ liệu: ${formatDuration(
            missingSeconds(packets, frame.fromMs, frame.toMs),
          )}`}
        {state.loading && ' · đang tải…'}
      </p>
      {state.error && <p className="error">{friendlyError(state.error)}</p>}
      {data?.truncated && (
        <p className="banner warn">Khoảng này có quá nhiều bản ghi, biểu đồ chỉ hiện phần mới nhất. Hãy chọn khung ngắn hơn.</p>
      )}

      <p className="legend">
        {Object.entries(BAND_STYLE).map(([kind, s]) => (
          <span key={kind}>
            <span className="swatch" style={{ background: s.fill }} /> {s.name} (dải {s.row === 0 ? 'trên' : 'dưới'} ở mép biểu đồ)
          </span>
        ))}
        <span className="muted">Đoạn trống trên đường là lúc mất dữ liệu.</span>
      </p>

      {data &&
        MEASUREMENTS.map((m) => (
          <TimeChart
            key={m.key}
            measurement={m}
            points={toSeries(data.readings, m.key)}
            bands={bands}
            frame={frame}
            tickMinutes={range.tickMinutes}
          />
        ))}
      {data && <IntervalTable labels={data.labels} events={data.events} />}
    </>
  );
}
