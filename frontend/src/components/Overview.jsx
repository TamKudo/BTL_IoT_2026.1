import { useCallback, useEffect, useState } from 'react';
import { Activity, ArrowUpRight, Cloud, Cpu, Droplets, Flame, RefreshCw, Thermometer, Wind } from 'lucide-react';
import { friendlyError } from '../api/errors.js';
import { alertTitle, buildAlerts, openEventFilters } from '../lib/alerts.js';
import { MEASUREMENTS, SENSORS, formatNumber, formatVnTime, formatAgo, labelName } from '../lib/format.js';
import { aggregatePoints, metricState, recentValues, systemCounts, TREND_MEASUREMENTS, TREND_RANGES } from '../lib/overview.js';
import { connectionState, sensorState } from '../lib/nodeHealth.js';
import { splitSegments, valueExtent } from '../lib/history.js';
import { usePolling } from '../lib/usePolling.js';
import { AlertPanel } from './AlertPanel.jsx';
import { loadOverview } from './DeviceOverview.jsx';
import './overview.css';

export { loadOverview, loadOpenEvents } from './DeviceOverview.jsx';

const BASE_TITLE = typeof document === 'undefined' ? '' : document.title;

const METRIC_ICONS = [Cloud, Wind, Flame, Activity, Thermometer, Droplets];

export function MetricChart({ points, measurement, mini = false, bucket = 1 }) {
  const valid = points.filter((p) => p.v !== null && Number.isFinite(p.v));
  if (valid.length < 2) return <p className="muted small">Chưa đủ hai mẫu để vẽ {measurement.name}.</p>;
  const [lo, hi] = valueExtent(valid);
  const first = points[0].t;
  const span = Math.max(1, points.at(-1).t - first);
  const x = (p) => 40 + (p.t - first) / span * 700;
  const y = (p) => 95 - (p.v - lo) / (hi - lo) * 78;
  return <svg className={mini ? 'metric-spark' : 'overview-chart'} viewBox="0 0 760 128" role="img" aria-label={`Xu hướng ${measurement.name}`}>
    {!mini && <><text x="0" y="20">{formatNumber(hi, measurement.digits)}</text><text x="0" y="98">{formatNumber(lo, measurement.digits)}</text></>}
    {splitSegments(points, bucket * 1.5).map((segment) => <polyline key={segment[0].t} fill="none" stroke="currentColor" strokeWidth="2.5"
      points={segment.map((p) => `${x(p)},${y(p)}`).join(' ')} />)}
    {!mini && valid.filter((_, index) => index % Math.max(1, Math.ceil(valid.length / 180)) === 0).map((p) => (
      <circle key={p.t} cx={x(p)} cy={y(p)} r="3" fill="currentColor">
        <title>{`${formatVnTime(new Date(p.t).toISOString(), { seconds: true })}: ${formatNumber(p.v, measurement.digits)} ${measurement.unit}`}</title>
      </circle>
    ))}
    {!mini && [points[0], points[Math.floor(points.length / 2)], points.at(-1)].map((p, index) => (
      <text key={index} x={x(p)} y="124" textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'}>
        {formatVnTime(new Date(p.t).toISOString(), { date: span > 864e5 })}
      </text>
    ))}
  </svg>;
}

export function Overview({ api, homeId, pollMs, backend, onRefreshBackend }) {
  const task = useCallback((options) => loadOverview(api, homeId, options), [api, homeId]);
  const { data, error, updatedAt, loading, refresh } = usePolling(task, pollMs);
  const eventsTask = useCallback((options) => api.listEvents(openEventFilters(homeId, Date.now()), options), [api, homeId]);
  const events = usePolling(eventsTask, pollMs);
  const [nodeId, setNodeId] = useState('');
  const [rangeId, setRangeId] = useState(0);
  const [historyVersion, setHistoryVersion] = useState(0);
  const [history, setHistory] = useState({ loading: false, data: null, error: null });
  const snapshots = data ?? [];
  const selected = snapshots.find((s) => s.node.node_id === nodeId) ?? snapshots[0];
  const selectedId = selected?.node.node_id;
  const range = TREND_RANGES[rangeId];
  useEffect(() => {
    if (!selectedId || api.mode === 'mock') return;
    const controller = new AbortController();
    const to = new Date();
    setHistory({ loading: true, data: null, error: null });
    api.getReadingAggregates({ node_id: selectedId, from: new Date(to - range.hours * 36e5).toISOString(),
      to: to.toISOString(), bucket_s: range.bucket }, { signal: controller.signal })
      .then((result) => !controller.signal.aborted && setHistory({ loading: false, data: result, error: null, scope: `${selectedId}:${range.hours}` }))
      .catch((error) => !controller.signal.aborted && setHistory({ loading: false, data: null, error }));
    return () => controller.abort();
  }, [api, selectedId, range, historyVersion]);
  const now = new Date();
  const recentEvents = events.data?.items ?? [];
  const alerts = buildAlerts({ snapshots, events: recentEvents, now });
  const counts = systemCounts(snapshots, recentEvents);
  const titleText = alertTitle(alerts, BASE_TITLE);

  // Số cảnh báo hiện trên tiêu đề tab trình duyệt, để thấy được khi đang mở cửa sổ khác.
  useEffect(() => {
    document.title = titleText;
    return () => {
      document.title = BASE_TITLE;
    };
  }, [titleText]);
  const updatedText = updatedAt ? formatVnTime(updatedAt.toISOString(), { seconds: true, date: false }) : null;
  const statusText = updatedText ? `Cập nhật lúc ${updatedText}` : loading ? 'Đang tải…' : 'Chưa lấy được dữ liệu';
  const stats = [
    ['Tổng số nút đo', data ? counts.total : '—'], ['Đang trực tuyến', data ? counts.online : '—'],
    ['Ngoại tuyến', data ? counts.offline : '—'],
    ['Sự kiện đang diễn ra', events.data ? `${counts.active}${events.data.truncated ? '+' : ''}` : '—'],
  ];
  function refreshDashboard() {
    refresh();
    events.refresh();
    setHistoryVersion((v) => v + 1);
    onRefreshBackend?.();
  }

  return (
    <div className="overview-dashboard">
      <header className="overview-heading">
        <div>
          <p className="eyebrow">{api.mode === 'mock' ? 'XEM DỮ LIỆU MẪU' : 'ĐANG GIÁM SÁT'} · {homeId}</p><h1>Tổng quan</h1>
          <p className="muted">Không khí trong nhà, thiết bị và sự kiện trong một góc nhìn.</p>
        </div>
        <div className="overview-update">
          <span className={`badge ${backend?.tone ?? 'unknown'}`}>{backend?.text ?? 'Backend: chưa kiểm tra'}</span>
          <small className="muted">{statusText} · {Math.round(pollMs / 1000)} giây/lượt</small>
          <button onClick={refreshDashboard}><RefreshCw size={15} /> Làm mới</button>
        </div>
      </header>
      {api.mode === 'mock' && <p className="banner warn">Dữ liệu mẫu · Không phải số đo trực tiếp. Biểu đồ lịch sử gộp mẫu cần Backend thật.</p>}
      {error && data && (
        <p className="banner warn">
          Không cập nhật được: {friendlyError(error)} Đang hiển thị số liệu lúc {updatedText}.
        </p>
      )}
      {error && !data && <p className="error">{friendlyError(error)}</p>}
      {loading && <div className="overview-skeleton" role="status" aria-label="Đang tải tổng quan">
        {[0, 1, 2, 3].map((i) => <div key={i} className="skeleton" />)}<span>Đang tải tổng quan…</span>
      </div>}
      <section className="system-grid" aria-label="Tổng quan hệ thống">
        {stats.map(([name, value]) => <article className="card system-stat" key={name}>
          <span className="stat-icon"><Cpu size={19} /></span>
          <div><p className="muted">{name}</p><strong>{value}</strong></div>
        </article>)}
      </section>
      {counts.unknown > 0 && <p className="banner warn">Chưa đọc được trạng thái của {counts.unknown} nút đo; không tính là ngoại tuyến.</p>}
      {!loading && data?.length === 0 && <section className="card overview-empty"><Wind size={32} /><h2>Chưa có thiết bị</h2><p>Hộ {homeId} chưa có nút đo nào. Đăng ký thiết bị và kết nối MQTT để bắt đầu.</p></section>}
      <section aria-labelledby="air-metrics-heading">
        <div className="section-heading"><div><h2 id="air-metrics-heading">Chỉ số chất lượng không khí</h2><p className="muted">Số đo của từng nút · không lấy trung bình giữa các phòng</p></div>
          <label>Thiết bị <select value={selectedId ?? ''} disabled={!selected} onChange={(e) => setNodeId(e.target.value)}>
            {snapshots.map((s) => <option key={s.node.node_id} value={s.node.node_id}>{s.node.node_id} · {s.node.room_id}</option>)}
          </select></label>
        </div>
        <div className="metrics-bento">{MEASUREMENTS.map((m, index) => {
          const Icon = METRIC_ICONS[index];
          const state = metricState(selected, m, now);
          const value = selected?.latest.ok ? selected.latest.value[m.key] : null;
          const values = recentValues(selected, m);
          return <article key={m.key} className={`card metric-card tone-${state.tone} ${['pm25', 'co2'].includes(m.key) ? 'metric-featured' : ''}`}>
            <div className="card-head"><span className="metric-label">{m.key === 'voc_raw' ? 'VOC thô' : m.name}</span><Icon size={22} /></div>
            <p className="metric-number">{formatNumber(value, m.digits)} <span>{value !== null && value !== undefined ? m.unit : ''}</span></p>
            <span className={`badge ${state.tone}`}>{state.text}</span>
            <MetricChart mini measurement={m} points={values.map((v, i) => ({ t: i * 1000, v }))} />
            <small className="muted">{m.sensor.toUpperCase()} · {m.key === 'voc_raw' ? 'Giá trị ticks thô, không phải ppb' : 'Mẫu gần nhất'} · {selected?.latest.ok ? formatVnTime(selected.latest.value.timestamp, { seconds: true, date: false }) : '—'}</small>
          </article>;
        })}</div>
      </section>
      <section className="card sensor-history" aria-labelledby="sensor-trends-heading">
        <div className="section-heading"><div><h2 id="sensor-trends-heading">Diễn biến số đo</h2><p className="muted">{selectedId ?? 'Chưa chọn nút đo'} · trung bình mỗi {range.bucket / 60} phút · khoảng trống là thiếu dữ liệu</p></div>
          <div className="range-buttons" aria-label="Khoảng lịch sử">{TREND_RANGES.map((r, i) => (
            <button key={r.hours} aria-pressed={rangeId === i} className={rangeId === i ? 'active' : ''} onClick={() => setRangeId(i)}>{r.name}</button>
          ))}</div>
        </div>
        {history.loading && <div className="skeleton chart-skeleton" role="status">Đang tải lịch sử…</div>}
        {history.error && <p className="error">{friendlyError(history.error)} <button onClick={() => setHistoryVersion((v) => v + 1)}>Thử lại</button></p>}
        {api.mode === 'mock' ? <p className="muted">Kết nối Backend để xem lịch sử thực tế.</p>
          : !selected ? <p className="muted">Chọn thiết bị sau khi danh sách node tải xong.</p>
          : history.data && history.scope === `${selectedId}:${range.hours}` && <div className="history-charts">
            {TREND_MEASUREMENTS.map((m) => <figure key={m.key}>
              <figcaption>{m.name} <span className="muted">{m.unit}</span></figcaption>
              <MetricChart points={aggregatePoints(history.data, m.key)} measurement={m} bucket={range.bucket} />
            </figure>)}
          </div>}
      </section>
      <section aria-labelledby="device-monitoring-heading">
        <div className="section-heading"><div><h2 id="device-monitoring-heading">Theo dõi thiết bị</h2><p className="muted">Kết nối và chất lượng dữ liệu của từng nút đo</p></div><a href="#devices">Tất cả thiết bị <ArrowUpRight size={15} /></a></div>
        <div className="device-grid">{snapshots.map((s) => {
          const state = connectionState(s.status.ok ? s.status.value : null);
          return <article className="card device-monitor" key={s.node.node_id}>
            <div className="card-head"><h3><Cpu size={18} /> {s.node.node_id}</h3><span className={`badge ${state.tone}`}>{state.text}</span></div><p className="muted">Phòng {s.node.room_id} · Ghi nhận gần nhất: {s.status.ok ? formatAgo(s.status.value.last_seen_at, now) : 'Chưa rõ'}</p>
            {!s.latest.ok && <p className="warn-text">{friendlyError(s.latest.error)}</p>}
            <dl className="device-readings">{MEASUREMENTS.map((m) => <div key={m.key}><dt>{m.name}</dt><dd>{formatNumber(s.latest.ok ? s.latest.value[m.key] : null, m.digits)} <small>{m.unit}</small></dd></div>)}</dl>
            <div className="sensor-row">{SENSORS.map((sensor) => {
              const flag = sensorState(s.latest.ok ? s.latest.value.sensor_flags : s.status.value?.sensor_flags, sensor.key);
              return <span key={sensor.key}>{sensor.name} <span className={`badge ${flag.tone}`}>{flag.text}</span></span>;
            })}</div>
            <a className="devices-view-link" href={`#devices/${encodeURIComponent(s.node.node_id)}`}>Xem chi tiết <ArrowUpRight size={15} /></a>
          </article>;
        })}</div>
      </section>
      <section className="card overview-alerts" aria-labelledby="alert-center-heading">
        <div className="section-heading"><div><h2 id="alert-center-heading">Trung tâm cảnh báo</h2><p className="muted">Sự kiện trong 1 giờ gần nhất · trạng thái sự kiện không đồng nghĩa với đã xử lý</p></div><a href="#events">Xem tất cả <ArrowUpRight size={15} /></a></div>
        {events.error && <p className="error">Không đọc được sự kiện: {friendlyError(events.error)}</p>}
        {events.data?.truncated && <p className="banner warn">Danh sách sự kiện đã bị giới hạn; số sự kiện đang diễn ra là mức tối thiểu.</p>}
        {events.loading && <p role="status">Đang tải sự kiện…</p>}
        {recentEvents.slice(0, 5).map((event) => <article className="event-notice" key={event.event_id}>
          <Activity size={18} />
          <div>
            <a href="#events">{event.node_id} · {labelName(event.latest_prediction?.source_label)}</a>
            <p className="muted">{formatVnTime(event.start_at)} · {event.room_id}</p>
          </div>
          <span className={`badge ${event.end_at === null ? 'warn' : 'unknown'}`}>
            {event.end_at === null ? 'Chú ý · Đang diễn ra' : 'Thông tin · Đã đóng'}
          </span>
        </article>)}
        {data && <AlertPanel alerts={alerts} eventsError={events.error} />}
        {!data && !loading && <p className="muted">Chưa đủ dữ liệu để đánh giá cảnh báo thiết bị.</p>}
      </section>
    </div>
  );
}
