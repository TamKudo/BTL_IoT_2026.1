import { useEffect, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import { formatDuration, formatNumber, formatVnTime, labelName, vnWeekStart } from '../lib/format.js';
import {
  coverageText,
  formatIntegral,
  formatShare,
  recommendationState,
  reportFilters,
  shiftWeek,
  sourceRows,
  summarize,
  weekLabel,
} from '../lib/report.js';
import { useNodes } from './History.jsx';
import './analytics.css';

// Trả { report } khi có, { missing: true } khi tuần chưa có báo cáo (404 NO_REPORT).
export async function loadWeeklyReport(api, filters, options) {
  try {
    return { report: await api.getWeeklyReport(filters, options), missing: false };
  } catch (error) {
    if (error?.code === 'NO_REPORT') return { report: null, missing: true };
    throw error;
  }
}

export function SourceChart({ report, metric }) {
  const max = Math.max(1, ...report.by_source.map((row) => row[metric]));
  const format = (row) => metric === 'duration_s' ? formatDuration(row[metric])
    : metric === 'event_count' ? formatNumber(row[metric]) : formatIntegral(row[metric]);
  return <div className="source-chart" role="img" aria-label="Thống kê nguồn từ Backend">
    {report.by_source.map((row) => <div key={row.source_label} className="source-chart-row">
      <span>{labelName(row.source_label)}</span><div className="analytics-bar"><span style={{ width: `${row[metric] / max * 100}%` }} /></div><strong>{format(row)}</strong>
    </div>)}
  </div>;
}

export function RoomReports({ api, homeId, weekStart, rooms, refreshVersion }) {
  const [enabled, setEnabled] = useState(false);
  const [state, setState] = useState({ items: [], loading: false });
  const roomKey = JSON.stringify(rooms);
  const scope = `${homeId}|${weekStart}`;
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    setState({ items: [], loading: true, scope });
    (async () => {
      const items = [];
      for (const room of rooms) {
        try {
          const result = await loadWeeklyReport(api, { home_id: homeId, week_start: weekStart, room_id: room }, { signal: controller.signal });
          items.push({ room, ...result });
        } catch (error) { items.push({ room, error }); }
        if (controller.signal.aborted) return;
      }
      setState({ items, loading: false, scope });
    })();
    return () => controller.abort();
  }, [api, homeId, weekStart, roomKey, enabled, refreshVersion]);
  return <section className="card room-reports"><div className="card-head"><h2>Thống kê theo phòng</h2>
    <button disabled={enabled} onClick={() => setEnabled(true)}>Tải báo cáo các phòng</button></div>
    <p className="muted small">Đọc báo cáo riêng của Backend; không cộng các phòng thành báo cáo cả hộ.</p>
    {rooms.length === 0 && <p>Chưa có phòng trong danh mục node.</p>}
    {state.loading && <p role="status">Đang tải thống kê phòng…</p>}
    {state.scope === scope && state.items.map((item) => <article key={item.room} className="room-stat">
      <h3>{item.room}</h3>
      {item.error ? <p className="error">{friendlyError(item.error)}</p> : item.missing ? <p className="muted">Chưa có báo cáo phòng.</p>
        : <p>{formatNumber(item.report.total_event_count)} sự kiện · Độ phủ {coverageText(item.report.coverage_ratio)} · PM2.5 tích lũy {formatIntegral(item.report.total_pm25_integral_ug_min_m3)}</p>}
    </article>)}
  </section>;
}

function Tile({ name, value, note }) {
  return (
    <div className="tile">
      <div className="tile-name">{name}</div>
      <div className="tile-value">{value}</div>
      {note && <div className="tile-note">{note}</div>}
    </div>
  );
}

export function ReportView({ report }) {
  const [metric, setMetric] = useState('event_count');
  const total = summarize(report);
  const recs = recommendationState(report);
  return (
    <section className="card analytics-report">
      <div className="card-head">
        <h2>
          {report.room_id ? `Phòng ${report.room_id}` : 'Cả nhà'} · tuần {weekLabel(report.week_start)}
        </h2>
        <span className="muted">Tạo lúc {formatVnTime(report.generated_at, { date: true })}</span>
      </div>
      <div className="tiles">
        <Tile name="Độ phủ dữ liệu" value={coverageText(report.coverage_ratio)} note="giây có PM2.5 / giây dự kiến" />
        <Tile name="Số sự kiện" value={formatNumber(total.eventCount)} />
        <Tile name="Thời gian có sự kiện" value={formatDuration(total.durationS)} />
        <Tile name="PM2.5 tích lũy" value={formatIntegral(total.pm25Total)} note="µg·phút/m³ · không phải PM2.5 trung bình" />
        <Tile name="Chưa xác định nguồn" value={formatDuration(report.unclassified_duration_s)} />
      </div>
      {report.coverage_ratio !== null && <meter className="coverage-meter" min="0" max="1" value={report.coverage_ratio} aria-label="Độ phủ dữ liệu" />}
      {total.eventCount === null && <p className="banner warn">Backend chưa gửi totals. Cần cập nhật Backend; Frontend không tự cộng lại số liệu.</p>}
      <div className="card-head analytics-chart-title"><h3>Phân bố theo nguồn</h3><select aria-label="Chỉ số biểu đồ" value={metric} onChange={(e) => setMetric(e.target.value)}>
        <option value="event_count">Số sự kiện</option><option value="duration_s">Thời lượng</option><option value="pm25_integral_ug_min_m3">PM2.5 tích lũy</option></select></div>
      <SourceChart report={report} metric={metric} />

      <h3>Khuyến nghị</h3>
      {recs.kind === 'list' ? (
        <ul className="recommendations">
          {recs.items.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      ) : (
        <p className="muted">{recs.text}</p>
      )}

      <h3>Theo nguồn</h3>
      {report.by_source.length === 0 ? (
        <p className="muted">Tuần này không có sự kiện nào.</p>
      ) : (
        <table className="sources" tabIndex={0} aria-label="Thống kê nguồn phát thải">
          <thead>
            <tr>
              <th>Nguồn</th>
              <th>Số sự kiện</th>
              <th>Thời lượng</th>
              <th>PM2.5 tích lũy</th>
              <th>Tỷ trọng PM2.5</th>
            </tr>
          </thead>
          <tbody>
            {sourceRows(report).map((r) => (
              <tr key={r.source_label}>
                <td>{labelName(r.source_label)}</td>
                <td>{r.event_count}</td>
                <td>{formatDuration(r.duration_s)}</td>
                <td>{formatIntegral(r.pm25_integral_ug_min_m3)}</td>
                <td>
                  <span className="share-bar">
                    <span style={{ width: r.share === null ? 0 : `${r.share * 100}%` }} />
                  </span>
                  {formatShare(r.share)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="muted small">
        PM2.5 tích lũy cộng nồng độ PM2.5 theo từng giây trong các sự kiện, là chỉ số môi trường tham khảo, không phải liều
        phơi nhiễm của một người. Khoảng có nhiều nguồn cùng lúc được gộp vào “Nhiều nguồn đồng thời” để không đếm hai lần.
      </p>
    </section>
  );
}

export function WeeklyReport({ api, homeId, defaultWeek, defaultRoom = '' }) {
  const nodes = useNodes(api, homeId);
  const [weekStart, setWeekStart] = useState(() => defaultWeek ?? vnWeekStart());
  const [roomId, setRoomId] = useState(defaultRoom);
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const rooms = [...new Set(nodes.items.map((n) => n.room_id))].sort();
  const isCurrentWeek = weekStart >= vnWeekStart();
  const scope = JSON.stringify([homeId, weekStart, roomId]);
  const data = state.scope === scope ? state.data : null;

  useEffect(() => {
    const timer = setInterval(() => setReloadKey((key) => key + 1), 15000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState({ loading: true, data: null, error: null, scope });
    loadWeeklyReport(api, reportFilters({ homeId, weekStart, roomId }), { signal: controller.signal })
      .then((data) => !controller.signal.aborted && setState({ loading: false, data, error: null, scope }))
      .catch((error) => !controller.signal.aborted && setState({ loading: false, data: null, error, scope }));
    return () => {
      controller.abort();
    };
  }, [api, homeId, weekStart, roomId, reloadKey]);

  return (
    <div className="analytics-page">
      {api.mode === 'mock' && <p className="banner warn">Dữ liệu mẫu · Báo cáo không phải dữ liệu thu trực tiếp.</p>}
      <div className="toolbar controls">
        <button onClick={() => setWeekStart(shiftWeek(weekStart, -1))}>◀ Tuần trước</button>
        <strong>{weekLabel(weekStart)}</strong>
        <label>Chọn tuần<input type="date" value={weekStart} onChange={(e) => {
          if (e.target.value) setWeekStart(vnWeekStart(new Date(`${e.target.value}T00:00:00Z`)));
        }} /></label>
        <button disabled={isCurrentWeek} onClick={() => setWeekStart(shiftWeek(weekStart, 1))}>
          Tuần sau ▶
        </button>
        <label>
          Phạm vi{' '}
          <select value={roomId} onChange={(e) => setRoomId(e.target.value)}>
            <option value="">Cả nhà</option>
            {rooms.map((r) => (
              <option key={r} value={r}>
                Phòng {r}
              </option>
            ))}
          </select>
        </label>
        <button onClick={() => setReloadKey((k) => k + 1)}>Tải lại</button>
        {state.loading && <span className="muted">Đang tải…</span>}
      </div>
      {state.error && <p className="error">{friendlyError(state.error)}</p>}
      {nodes.error && <p className="error">Danh mục phòng: {friendlyError(nodes.error)}</p>}
      {isCurrentWeek && <p className="muted">Tuần đang diễn ra · Số liệu tạm tính, tự tải lại mỗi 15 giây.</p>}
      {data?.missing && (
        <p className="muted">
          Chưa có báo cáo cho tuần {weekLabel(weekStart)}
          {roomId ? ` (phòng ${roomId})` : ''}. Báo cáo chưa được tạo; hãy thử tải lại sau.
        </p>
      )}
      {data?.report && <ReportView report={data.report} />}
      <RoomReports api={api} homeId={homeId} weekStart={weekStart} rooms={rooms} refreshVersion={reloadKey} />
    </div>
  );
}
