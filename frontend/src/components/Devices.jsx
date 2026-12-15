import { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ArrowUpRight, Cpu, RefreshCw } from 'lucide-react';
import { friendlyError } from '../api/errors.js';
import { MEASUREMENTS, SENSORS, formatNumber, formatVnTime, parseUtc } from '../lib/format.js';
import { deviceSeries, deviceState, filterDevices, loadDevice, loadDevices, sensorReport } from '../lib/devices.js';
import { RANGES, buildWindow } from '../lib/history.js';
import { readingNotice, sensorState } from '../lib/nodeHealth.js';
import { usePolling } from '../lib/usePolling.js';
import { TimeChart } from './TimeChart.jsx';
import './devices.css';

function DeviceBadge({ snapshot }) {
  const state = deviceState(snapshot);
  return <span className={`badge ${state.tone}`}>{state.text}</span>;
}

export function SensorHealth({ snapshot }) {
  const report = sensorReport(snapshot);
  return <div className="devices-health">
    <small className="muted">Tình trạng cảm biến · {report.source}</small>
    <div className="sensor-row">{SENSORS.map((sensor) => {
      const state = sensorState(report.flags, sensor.key);
      return <span key={sensor.key}>{sensor.name}: <span className={`badge ${state.tone}`}>{state.text}</span></span>;
    })}</div>
    {!report.flags && <p className="muted small">Backend chưa cung cấp trạng thái cảm biến.</p>}
  </div>;
}

export function DeviceReadings({ snapshot }) {
  const reading = snapshot.latest.ok ? snapshot.latest.value : null;
  return <dl className="devices-readings">{MEASUREMENTS.map((m) => (
    <div key={m.key}>
      <dt>{m.name}</dt>
      <dd>{formatNumber(reading?.[m.key], m.digits)} <small>{m.unit}</small></dd>
    </div>
  ))}</dl>;
}

export function DeviceSummary({ snapshot, now = new Date() }) {
  const { node, status, latest } = snapshot;
  const reading = latest.ok ? latest.value : null;
  const notice = readingNotice(reading, now);
  return <>
    <div className="card-head"><h2><Cpu size={20} aria-hidden="true" /> {node.node_id}</h2><DeviceBadge snapshot={snapshot} /></div>
    <p className="muted">Hộ {node.home_id} · Phòng {node.room_id}</p>
    <p className="muted small">Ghi nhận gần nhất: {status.ok ? status.value.last_seen_at
      ? formatVnTime(status.value.last_seen_at, { seconds: true }) : 'Chưa nhận dữ liệu' : 'Chưa xác minh'}</p>
    {!status.ok && <p className="error">Trạng thái: {friendlyError(status.error)}</p>}
    {!latest.ok && <p className={latest.error?.code === 'NO_READING' ? 'muted' : 'error'}>{friendlyError(latest.error)}</p>}
    <DeviceReadings snapshot={snapshot} />
    <p className="muted small">Thời điểm đo: {formatVnTime(reading?.timestamp, { seconds: true })}</p>
    {notice && <p className="banner warn">{notice}</p>}
    <SensorHealth snapshot={snapshot} />
  </>;
}

function LoadingDevices() {
  return <div className="devices-grid" role="status" aria-label="Đang tải thiết bị">
    {[0, 1, 2].map((i) => <div className="devices-loading" key={i} />)}<span>Đang tải thiết bị…</span>
  </div>;
}

export function DeviceList({ api, homeId, pollMs }) {
  const [connection, setConnection] = useState('all');
  const [room, setRoom] = useState('');
  const task = useCallback((options) => loadDevices(api, homeId, options), [api, homeId]);
  const state = usePolling(task, pollMs);
  const snapshots = state.data?.items ?? [];
  const rooms = [...new Set(snapshots.map((s) => s.node.room_id))].sort();
  const filtered = filterDevices(snapshots, connection, room);
  const unknown = snapshots.filter((s) => deviceState(s).tone === 'unknown').length;
  return <div className="devices-page">
    <div className="toolbar controls">
      <div className="devices-filters" aria-label="Trạng thái kết nối">
        {['all', 'online', 'offline'].map((key) => <button key={key} aria-pressed={connection === key}
          className={connection === key ? 'active' : ''} onClick={() => setConnection(key)}>{key === 'all' ? 'Tất cả' : key === 'online' ? 'Trực tuyến' : 'Ngoại tuyến'}</button>)}
      </div>
      {rooms.length > 0 && <label>Phòng <select value={room} onChange={(e) => setRoom(e.target.value)}>
        <option value="">Tất cả phòng</option>{rooms.map((id) => <option key={id} value={id}>{id}</option>)}
      </select></label>}
      <button onClick={state.refresh}><RefreshCw size={15} aria-hidden="true" /> Làm mới</button>
    </div>
    {state.updatedAt && <p className="muted small">Cập nhật {formatVnTime(state.updatedAt.toISOString(), { seconds: true })} · {pollMs / 1000} giây/lượt</p>}
    {state.loading && <LoadingDevices />}
    {state.error && <p className="error">{friendlyError(state.error)} {state.data && 'Đang hiển thị dữ liệu lần tải trước.'}</p>}
    {state.data?.truncated && <p className="banner warn">Danh sách đã bị giới hạn phân trang; bộ lọc áp dụng trên các nút đo đã tải.</p>}
    {unknown > 0 && <p className="banner warn">{unknown} nút đo chưa xác minh kết nối; xem trong mục Tất cả, không tính là ngoại tuyến.</p>}
    {state.data && filtered.length === 0 && <section className="card devices-empty">
      <Cpu size={32} /><h2>{snapshots.length ? 'Không có thiết bị khớp bộ lọc' : 'Chưa có thiết bị'}</h2>
      <p className="muted">{snapshots.length ? 'Thử chọn Tất cả hoặc một phòng khác.' : `Hộ ${homeId} chưa đăng ký nút đo nào.`}</p>
    </section>}
    <div className="devices-grid">{filtered.map((snapshot) => (
      <a className="card device-link-card" key={snapshot.node.node_id} href={`#devices/${encodeURIComponent(snapshot.node.node_id)}`}
        aria-label={`Xem chi tiết nút đo ${snapshot.node.node_id}`}>
        <DeviceSummary snapshot={snapshot} />
        <span className="devices-view-link">Xem chi tiết <ArrowUpRight size={16} aria-hidden="true" /></span>
      </a>
    ))}</div>
  </div>;
}

export function DeviceHistory({ api, nodeId, latestTimestamp, refreshVersion = 0 }) {
  const [rangeId, setRangeId] = useState('1h');
  const [endMs, setEndMs] = useState(() => Date.now());
  const [reload, setReload] = useState(0);
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const range = RANGES.find((r) => r.id === rangeId);
  const frame = useMemo(() => buildWindow(endMs, range.seconds), [endMs, range]);
  useEffect(() => {
    const controller = new AbortController();
    setState({ data: null, error: null, loading: true });
    api.listReadings({ node_id: nodeId, from: frame.from, to: frame.to }, { signal: controller.signal })
      .then((data) => !controller.signal.aborted && setState({ data, error: null, loading: false, frame }))
      .catch((error) => !controller.signal.aborted && setState({ data: null, error, loading: false }));
    return () => controller.abort();
  }, [api, nodeId, frame, reload, refreshVersion]);
  const data = state.frame === frame ? state.data : null;
  const latest = parseUtc(latestTimestamp);
  return <section className="card device-history">
    <div className="card-head"><h2>Lịch sử số đo · {nodeId}</h2><span className="muted small">Dữ liệu thô từ /readings</span></div>
    <div className="toolbar controls">
      {RANGES.map((r) => <button key={r.id} className={rangeId === r.id ? 'active' : ''} aria-pressed={rangeId === r.id}
        onClick={() => setRangeId(r.id)}>{r.name}</button>)}
      <button disabled={!latest} onClick={() => setEndMs(latest.getTime() + 1000)}>Tới số đo mới nhất</button>
      <button onClick={() => { setEndMs(Date.now()); setReload((v) => v + 1); }}>Tải lại</button>
    </div>
    <p className="muted small">{formatVnTime(frame.from)} → {formatVnTime(frame.to)} · khoảng trống là thiếu dữ liệu</p>
    {state.loading && <p role="status">Đang tải lịch sử số đo…</p>}
    {state.error && <p className="error">{friendlyError(state.error)} <button onClick={() => setReload((v) => v + 1)}>Thử lại</button></p>}
    {data?.truncated && <p className="banner warn">Chỉ hiển thị phần mới nhất do giới hạn phân trang. Hãy chọn khoảng ngắn hơn.</p>}
    {data?.items.length === 0 && <p className="muted">Không có số đo trong khoảng này.</p>}
    {data && data.items.length > 0 && <div className="devices-history-grid">{MEASUREMENTS.map((m) => (
      <TimeChart key={m.key} measurement={m} points={deviceSeries(data.items, m).filter((p) => p.t >= frame.fromMs && p.t < frame.toMs)}
        bands={[]} frame={frame} tickMinutes={range.tickMinutes} />
    ))}</div>}
  </section>;
}

export function DeviceDetail({ api, homeId, pollMs, nodeId }) {
  const task = useCallback((options) => loadDevice(api, homeId, nodeId, options), [api, homeId, nodeId]);
  const state = usePolling(task, pollMs);
  const [historyVersion, setHistoryVersion] = useState(0);
  const snapshot = state.data;
  const reading = snapshot?.latest.ok ? snapshot.latest.value : null;
  return <div className="devices-page">
    <div className="toolbar">
      <a href="#devices" className="devices-back"><ArrowLeft size={16} aria-hidden="true" /> Tất cả thiết bị</a>
      <button onClick={() => { state.refresh(); setHistoryVersion((v) => v + 1); }}><RefreshCw size={15} aria-hidden="true" /> Làm mới</button>
    </div>
    <h2>Chi tiết thiết bị · {nodeId}</h2>
    {state.loading && <LoadingDevices />}
    {state.error && <p className="error">{state.error.message || friendlyError(state.error)} {snapshot && 'Đang hiển thị dữ liệu lần tải trước.'}</p>}
    {snapshot && <>
      <section className="card device-detail-summary">
        <DeviceSummary snapshot={snapshot} />
        <p className="muted small">Backend nhận số đo lúc: {formatVnTime(reading?.received_at, { seconds: true })}</p>
        <p className="muted small">Mẫu SCD40: {formatVnTime(reading?.scd40_sample_at, { seconds: true })}</p>
        <p className="muted small">Gói mất (Backend): {snapshot.status.ok ? snapshot.status.value.missing_packets ?? '—' : '—'}</p>
      </section>
      <DeviceHistory api={api} nodeId={nodeId} latestTimestamp={reading?.timestamp} refreshVersion={historyVersion} />
    </>}
  </div>;
}

export function Devices({ api, homeId, pollMs, nodeId }) {
  return <>
    {api.mode === 'mock' && <p className="banner warn">Dữ liệu mẫu · Không phải thiết bị đang kết nối thực tế.</p>}
    {nodeId ? <DeviceDetail key={nodeId} api={api} homeId={homeId} pollMs={pollMs} nodeId={nodeId} />
      : <DeviceList api={api} homeId={homeId} pollMs={pollMs} />}
  </>;
}
