import { useEffect, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import { formatDuration, formatVnTime, labelName, vnWeekStart } from '../lib/format.js';
import {
  coverageText,
  formatIntegral,
  formatShare,
  lastFinishedWeek,
  recommendationState,
  reportFilters,
  shiftWeek,
  sourceRows,
  summarize,
  weekLabel,
} from '../lib/report.js';
import { useNodes } from './History.jsx';

// Trả { report } khi có, { missing: true } khi tuần chưa có báo cáo (404 NO_REPORT).
export async function loadWeeklyReport(api, filters) {
  try {
    return { report: await api.getWeeklyReport(filters), missing: false };
  } catch (error) {
    if (error?.code === 'NO_REPORT') return { report: null, missing: true };
    throw error;
  }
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
  const total = summarize(report);
  const recs = recommendationState(report);
  return (
    <section className="card">
      <div className="card-head">
        <h2>
          {report.room_id ? `Phòng ${report.room_id}` : 'Cả nhà'} · tuần {weekLabel(report.week_start)}
        </h2>
        <span className="muted">Tạo lúc {formatVnTime(report.generated_at, { date: true })}</span>
      </div>
      <div className="tiles">
        <Tile name="Độ phủ dữ liệu" value={coverageText(report.coverage_ratio)} note="giây có PM2.5 / giây dự kiến" />
        <Tile name="Số sự kiện" value={total.eventCount} />
        <Tile name="Thời gian có sự kiện" value={formatDuration(total.durationS)} />
        <Tile name="Chưa xác định nguồn" value={formatDuration(report.unclassified_duration_s)} />
      </div>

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
        <table className="sources">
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
  const [weekStart, setWeekStart] = useState(() => defaultWeek ?? lastFinishedWeek());
  const [roomId, setRoomId] = useState(defaultRoom);
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const rooms = [...new Set(nodes.items.map((n) => n.room_id))].sort();
  const isCurrentWeek = weekStart >= vnWeekStart();

  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    loadWeeklyReport(api, reportFilters({ homeId, weekStart, roomId }))
      .then((data) => alive && setState({ loading: false, data, error: null }))
      .catch((error) => alive && setState({ loading: false, data: null, error }));
    return () => {
      alive = false;
    };
  }, [api, homeId, weekStart, roomId, reloadKey]);

  return (
    <>
      <div className="toolbar controls">
        <button onClick={() => setWeekStart(shiftWeek(weekStart, -1))}>◀ Tuần trước</button>
        <strong>{weekLabel(weekStart)}</strong>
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
      {state.data?.missing && (
        <p className="muted">
          Chưa có báo cáo cho tuần {weekLabel(weekStart)}
          {roomId ? ` (phòng ${roomId})` : ''}. Báo cáo được tạo sau khi tuần kết thúc.
          {isCurrentWeek && ' Tuần này chưa kết thúc.'}
        </p>
      )}
      {state.data?.report && <ReportView report={state.data.report} />}
    </>
  );
}
