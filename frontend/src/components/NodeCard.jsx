import { friendlyError } from '../api/errors.js';
import { EMPTY, MEASUREMENTS, SENSORS, formatAgo, formatNumber, formatVnTime } from '../lib/format.js';
import { connectionState, missingReason, readingNotice, sensorState } from '../lib/nodeHealth.js';
import { SensorTrends } from './SensorTrends.jsx';

function Badge({ state }) {
  return <span className={`badge ${state.tone}`}>{state.text}</span>;
}

function MeasurementTile({ measurement, reading, flags }) {
  const value = reading ? reading[measurement.key] : null;
  const reason = value === null || value === undefined ? missingReason(flags, measurement.sensor) : null;
  return (
    <div className="tile">
      <div className="tile-name">{measurement.name}</div>
      <div className="tile-value">
        {formatNumber(value, measurement.digits)}
        {value !== null && value !== undefined && <span className="tile-unit"> {measurement.unit}</span>}
      </div>
      {reason && <div className="tile-note">{reason}</div>}
    </div>
  );
}

// Thẻ một nút: kết nối, cờ cảm biến và số đo mới nhất. `now` truyền vào để dễ test và đồng bộ.
export function NodeCard({ snapshot, now }) {
  const { node, status, latest } = snapshot;
  const st = status.ok ? status.value : null;
  const reading = latest.ok ? latest.value : null;
  const flags = reading?.sensor_flags ?? st?.sensor_flags ?? null;
  const notice = readingNotice(reading, now);

  return (
    <section className="card">
      <div className="card-head">
        <h2>
          Nút đo {node.node_id} · phòng {node.room_id}
        </h2>
        <Badge state={connectionState(st)} />
      </div>

      {st ? (
        <p className="muted">
          Lần cuối nhận: {formatAgo(st.last_seen_at, now)}
          {st.last_seen_at && ` (${formatVnTime(st.last_seen_at, { seconds: true })})`} · Gói mất trong lần khởi động
          này: {st.missing_packets ?? EMPTY}
        </p>
      ) : (
        <p className="error">Không đọc được trạng thái kết nối: {friendlyError(status.error)}</p>
      )}

      <div className="sensor-row">
        {SENSORS.map((s) => (
          <span key={s.key}>
            {s.name}: <Badge state={sensorState(flags, s.key)} />
          </span>
        ))}
      </div>

      {reading ? (
        <>
          <div className="tiles">
            {MEASUREMENTS.map((m) => (
              <MeasurementTile key={m.key} measurement={m} reading={reading} flags={flags} />
            ))}
          </div>
          <p className="muted">Thời điểm đo: {formatVnTime(reading.timestamp, { seconds: true })}</p>
          <SensorTrends recent={snapshot.recent} latest={reading} now={now} />
          {notice && <p className="warn-text">{notice}</p>}
        </>
      ) : (
        // Nút đo mới chưa gửi gì là trạng thái bình thường, không tô đỏ như lỗi.
        <p className={latest.error?.code === 'NO_READING' ? 'muted' : 'error'}>{friendlyError(latest.error)}</p>
      )}
    </section>
  );
}
