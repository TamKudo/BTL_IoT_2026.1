import { useCallback, useEffect, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import {
  EVENT_RANGES,
  FEATURES,
  answerText,
  compareWithTruth,
  contextText,
  eventDurationS,
  eventFilters,
  finalMlPrediction,
  formatFeature,
  groupPredictions,
  methodText,
  questionPredictionIds,
  windowText,
} from '../lib/events.js';
import { SOURCE_LABELS, decisionText, formatConfidence, formatDuration, formatVnTime, labelName } from '../lib/format.js';
import { usePolling } from '../lib/usePolling.js';
import { useNodes } from './History.jsx';

const EVENTS_POLL_MS = 15000;

// Đọc chi tiết sự kiện, nhãn thật gắn với nó và câu trả lời cho từng câu hỏi LLM.
// Lỗi khi đọc nhãn hay câu trả lời chỉ đánh dấu riêng phần đó, không làm hỏng cả màn hình.
export async function loadEventDetail(api, { event, homeId, nowMs = Date.now() }) {
  const detail = await api.getEvent(event.event_id);
  const labelIds = new Set(detail.label_ids);
  const labelsTask =
    labelIds.size === 0
      ? Promise.resolve({ items: [] })
      : api.listLabels({
          home_id: homeId,
          room_id: detail.room_id,
          from: detail.start_at,
          to: detail.end_at ?? new Date(nowMs).toISOString(),
        });
  const questionIds = questionPredictionIds(detail.predictions);
  const [labels, ...answers] = await Promise.allSettled([
    labelsTask,
    ...questionIds.map((id) => api.getPredictionConfirmation(id)),
  ]);
  const confirmations = Object.fromEntries(
    questionIds.map((id, i) => [
      id,
      answers[i].status === 'fulfilled'
        ? { confirmation: answers[i].value.confirmation, error: null }
        : { confirmation: null, error: answers[i].reason },
    ]),
  );
  return {
    detail,
    labels: labels.status === 'fulfilled' ? labels.value.items.filter((l) => labelIds.has(l.label_id)) : [],
    labelsError: labels.status === 'rejected' ? labels.reason : null,
    confirmations,
  };
}

function DecisionBadge({ status }) {
  const cls = status === 'accepted' ? 'ok' : status === 'mixed' ? 'unknown' : 'warn';
  return <span className={`badge ${cls}`}>{decisionText(status)}</span>;
}

export function EventList({ events, selectedId, onSelect, nowMs }) {
  if (events.length === 0) return <p className="muted">Không có sự kiện nào khớp bộ lọc. Thử chọn khoảng “Tất cả”.</p>;
  return (
    <table className="events">
      <thead>
        <tr>
          <th>Bắt đầu</th>
          <th>Thời lượng</th>
          <th>Phòng · nút</th>
          <th>Nguồn dự đoán</th>
          <th>Độ tin cậy</th>
          <th>Quyết định</th>
          <th>Nhãn thật</th>
        </tr>
      </thead>
      <tbody>
        {events.map((e) => {
          const p = e.latest_prediction;
          return (
            <tr
              key={e.event_id}
              className={e.event_id === selectedId ? 'selected' : ''}
              onClick={() => onSelect(e.event_id)}
            >
              <td>{formatVnTime(e.start_at, { seconds: true, date: true })}</td>
              <td>
                {formatDuration(eventDurationS(e, nowMs))}
                {e.end_at === null && <span className="badge warn">đang diễn ra</span>}
              </td>
              <td>
                {e.room_id} · {e.node_id}
              </td>
              <td>{p ? labelName(p.source_label) : 'chưa có'}</td>
              <td>{p ? formatConfidence(p.confidence) : '—'}</td>
              <td>{p ? <DecisionBadge status={p.decision_status} /> : '—'}</td>
              <td>{e.label_ids.length ? `${e.label_ids.length} nhãn` : '—'}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function FeatureTable({ features }) {
  return (
    <table className="features">
      <tbody>
        {FEATURES.map((f) => (
          <tr key={f.key}>
            <th>{f.name}</th>
            <td>{formatFeature(f, features?.values?.[f.key] ?? null)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function LlmReview({ review, answer }) {
  return (
    <div className="llm-review">
      <p>
        <strong>LLM xem lại:</strong> {labelName(review.source_label)} <DecisionBadge status={review.decision_status} />{' '}
        <span className="muted">({review.model_version})</span>
      </p>
      {review.explanation && <p>{review.explanation}</p>}
      {review.follow_up_question && (
        <p>
          <strong>Câu hỏi gửi chủ nhà:</strong> {review.follow_up_question}
          <br />
          {answer?.error ? (
            <span className="error">{friendlyError(answer.error)}</span>
          ) : answer?.confirmation ? (
            <>
              <strong>Trả lời:</strong> {answerText(answer.confirmation.answer)}
              {answer.confirmation.confirmed_source_label &&
                ` · xác nhận nguồn: ${labelName(answer.confirmation.confirmed_source_label)}`}
              {answer.confirmation.context_patch && ` · ngữ cảnh: ${contextText(answer.confirmation.context_patch)}`}
              <span className="muted"> · lúc {formatVnTime(answer.confirmation.answered_at, { seconds: true })}</span>
            </>
          ) : (
            <span className="muted">Chủ nhà chưa trả lời.</span>
          )}
        </p>
      )}
    </div>
  );
}

export function EventDetail({ data, nowMs }) {
  const { detail, labels, labelsError, confirmations } = data;
  const truth = compareWithTruth(finalMlPrediction(detail.predictions), labels);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Sự kiện {detail.event_id}</h2>
        <span className={`badge ${truth.state === 'match' ? 'ok' : truth.state === 'mismatch' ? 'off' : 'unknown'}`}>
          {truth.text}
        </span>
      </div>
      <p className="muted">
        {detail.room_id} · {detail.node_id} · bắt đầu {formatVnTime(detail.start_at, { seconds: true, date: true })} ·
        phát hiện {formatVnTime(detail.detected_at, { seconds: true })} ·{' '}
        {detail.end_at === null ? 'đang diễn ra' : `kết thúc ${formatVnTime(detail.end_at, { seconds: true })}`} · dài{' '}
        {formatDuration(eventDurationS(detail, nowMs))}
      </p>

      <h3>Nhãn thật (chủ nhà ghi)</h3>
      {labelsError ? (
        <p className="error">{friendlyError(labelsError)}</p>
      ) : labels.length === 0 ? (
        <p className="muted">Chưa có nhãn nào gắn với sự kiện này.</p>
      ) : (
        <ul>
          {labels.map((l) => (
            <li key={l.label_id}>
              {labelName(l.source_label)} ({l.label_id}) · {contextText(l.context)}
            </li>
          ))}
        </ul>
      )}

      <h3>Các lần dự đoán</h3>
      {groupPredictions(detail.predictions).map(({ prediction: p, reviews }) => (
        <div key={p.prediction_id} className="prediction">
          <p>
            <strong>{windowText(p.window_s)}</strong> · {methodText(p.method)} ({p.model_version}) ·{' '}
            {labelName(p.source_label)} · tin cậy {formatConfidence(p.confidence)} <DecisionBadge status={p.decision_status} />
          </p>
          {p.method === 'llm' && <LlmReview review={p} answer={confirmations[p.prediction_id]} />}
          {reviews.map((r) => (
            <LlmReview key={r.prediction_id} review={r} answer={confirmations[r.prediction_id]} />
          ))}
        </div>
      ))}
      {detail.predictions.length === 0 && <p className="muted">Chưa có dự đoán nào.</p>}

      <h3>Đặc trưng lúc chốt sự kiện</h3>
      <FeatureTable features={detail.features} />
    </section>
  );
}

function useEventDetail(api, homeId, event) {
  const [state, setState] = useState({ data: null, error: null, loading: false });
  // Đổi khi sự kiện có dự đoán mới hoặc vừa đóng, để chi tiết tự đọc lại.
  const version = event ? `${event.event_id}|${event.end_at}|${event.latest_prediction?.prediction_id}` : null;
  useEffect(() => {
    if (!event) return undefined;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    loadEventDetail(api, { event, homeId })
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }));
    return () => {
      alive = false;
    };
  }, [api, homeId, version]);
  return state;
}

export function Events({ api, homeId, defaultRange = '7d' }) {
  const nodes = useNodes(api, homeId);
  const [rangeId, setRangeId] = useState(defaultRange);
  const [roomId, setRoomId] = useState('');
  const [sourceLabel, setSourceLabel] = useState('');
  const [selectedId, setSelectedId] = useState(null);

  // Khoảng thời gian tính lại mỗi lần poll để cửa sổ trượt theo giờ hiện tại.
  const task = useCallback(
    () => api.listEvents(eventFilters({ homeId, roomId, sourceLabel, rangeId, nowMs: Date.now() })),
    [api, homeId, roomId, sourceLabel, rangeId],
  );
  const list = usePolling(task, EVENTS_POLL_MS);
  const events = list.data?.items ?? [];
  const selected = events.find((e) => e.event_id === selectedId) ?? null;
  const detail = useEventDetail(api, homeId, selected);
  const nowMs = Date.now();
  const rooms = [...new Set(nodes.items.map((n) => n.room_id))].sort();

  return (
    <>
      <div className="toolbar controls">
        <span>
          {EVENT_RANGES.map((r) => (
            <button key={r.id} className={r.id === rangeId ? 'active' : ''} onClick={() => setRangeId(r.id)}>
              {r.name}
            </button>
          ))}
        </span>
        <label>
          Phòng{' '}
          <select value={roomId} onChange={(e) => setRoomId(e.target.value)}>
            <option value="">Tất cả</option>
            {rooms.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </label>
        <label>
          Nguồn{' '}
          <select value={sourceLabel} onChange={(e) => setSourceLabel(e.target.value)}>
            <option value="">Tất cả</option>
            {Object.entries(SOURCE_LABELS).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <button onClick={list.refresh}>Tải lại</button>
        <span className="muted">
          {list.loading ? 'Đang tải…' : `${events.length} sự kiện${list.data?.truncated ? ' (đã cắt bớt)' : ''}`}
        </span>
      </div>
      {list.error && <p className="error">{friendlyError(list.error)}</p>}
      {list.data && <EventList events={events} selectedId={selectedId} onSelect={setSelectedId} nowMs={nowMs} />}

      {selected && detail.loading && !detail.data && <p className="muted">Đang tải chi tiết…</p>}
      {selected && detail.error && <p className="error">{friendlyError(detail.error)}</p>}
      {selected && detail.data && <EventDetail data={detail.data} nowMs={nowMs} />}
      {!selected && events.length > 0 && <p className="muted">Bấm vào một dòng để xem chi tiết dự đoán và câu hỏi LLM.</p>}
    </>
  );
}
