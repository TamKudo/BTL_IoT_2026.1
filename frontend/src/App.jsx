import { useEffect, useMemo, useState } from 'react';
import { createApi } from './api/client.js';
import { friendlyError } from './api/errors.js';
import { config } from './config.js';
import { EMPTY, MEASUREMENTS, formatMeasurement, formatVnTime, sensorFlagText } from './lib/format.js';

// D1 chỉ có tab kiểm tra kết nối; các tab còn lại làm ở D2–D5.
const TABS = [
  { id: 'check', name: 'Kiểm tra kết nối' },
  { id: 'overview', name: 'Tổng quan', stage: 'D2' },
  { id: 'history', name: 'Lịch sử', stage: 'D3' },
  { id: 'events', name: 'Sự kiện', stage: 'D4' },
  { id: 'report', name: 'Báo cáo tuần', stage: 'D5' },
];

async function loadNodeSnapshot(api, node) {
  const [status, latest] = await Promise.allSettled([
    api.getNodeStatus(node.node_id),
    api.getLatest(node.node_id),
  ]);
  return { node, status, latest };
}

function NodeCard({ snapshot }) {
  const { node, status, latest } = snapshot;
  const st = status.status === 'fulfilled' ? status.value : null;
  const reading = latest.status === 'fulfilled' ? latest.value : null;
  const flags = st?.sensor_flags;

  return (
    <section className="card">
      <h2>
        Nút {node.node_id} · phòng {node.room_id}
      </h2>
      {st ? (
        <p>
          <span className={st.online ? 'badge ok' : 'badge off'}>{st.online ? 'Online' : 'Offline'}</span>{' '}
          Lần cuối nhận: {formatVnTime(st.last_seen_at, { seconds: true })} · Gói mất: {st.missing_packets ?? EMPTY}
        </p>
      ) : (
        <p className="error">{friendlyError(status.reason)}</p>
      )}
      {flags && (
        <p className="muted">
          SDS011: {sensorFlagText(flags.sds011)} · SGP41: {sensorFlagText(flags.sgp41)} · SCD40:{' '}
          {sensorFlagText(flags.scd40)}
        </p>
      )}
      {reading ? (
        <>
          <table>
            <tbody>
              {MEASUREMENTS.map((m) => (
                <tr key={m.key}>
                  <th>{m.name}</th>
                  <td>{formatMeasurement(reading[m.key], m.unit, m.digits)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">Thời điểm đo: {formatVnTime(reading.timestamp, { seconds: true })}</p>
        </>
      ) : (
        <p className="error">{friendlyError(latest.reason)}</p>
      )}
    </section>
  );
}

function ConnectionCheck({ api, homeId }) {
  const [state, setState] = useState({ loading: true });

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        await api.health();
        const nodes = await api.listNodes(homeId);
        const snapshots = await Promise.all(nodes.items.map((n) => loadNodeSnapshot(api, n)));
        if (alive) setState({ loading: false, snapshots });
      } catch (error) {
        if (alive) setState({ loading: false, error });
      }
    })();
    return () => {
      alive = false;
    };
  }, [api, homeId]);

  if (state.loading) return <p>Đang tải…</p>;
  if (state.error) return <p className="error">{friendlyError(state.error)}</p>;
  if (state.snapshots.length === 0) return <p>Hộ {homeId} chưa có nút nào.</p>;
  return state.snapshots.map((s) => <NodeCard key={s.node.node_id} snapshot={s} />);
}

export default function App() {
  const api = useMemo(() => createApi(config), []);
  const [tab, setTab] = useState('check');
  const current = TABS.find((t) => t.id === tab);

  return (
    <div className="app">
      <header>
        <h1>Giám sát nguồn phát thải trong nhà</h1>
        <span className={api.mode === 'mock' ? 'badge warn' : 'badge ok'}>
          {api.mode === 'mock' ? 'Dữ liệu mẫu (fixture)' : `Backend ${config.baseUrl}`}
        </span>
      </header>
      <nav>
        {TABS.map((t) => (
          <button key={t.id} className={t.id === tab ? 'active' : ''} onClick={() => setTab(t.id)}>
            {t.name}
          </button>
        ))}
      </nav>
      <main>
        {tab === 'check' ? (
          <ConnectionCheck api={api} homeId={config.homeId} />
        ) : (
          <p className="muted">Màn hình này làm ở chặng {current.stage}.</p>
        )}
      </main>
      <footer className="muted">Số liệu chỉ để tham khảo, không dùng làm cảnh báo sức khỏe.</footer>
    </div>
  );
}
