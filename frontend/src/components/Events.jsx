import { useCallback, useEffect, useRef, useState } from 'react';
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
  questionAnswerStates,
  questionPredictionIds,
  windowText,
} from '../lib/events.js';
import { SOURCE_LABELS, decisionText, formatConfidence, formatDuration, formatVnTime, labelName } from '../lib/format.js';
import { usePolling } from '../lib/usePolling.js';
import { useNodes } from './History.jsx';
import { ConfirmationForm } from './ConfirmationForm.jsx';
import './events.css';

const EVENTS_POLL_MS = 15000;

// Đọc chi tiết sự kiện, nhãn thật gắn với nó và câu trả lời cho từng câu hỏi LLM.
// Lỗi khi đọc nhãn hay câu trả lời chỉ đánh dấu riêng phần đó, không làm hỏng cả màn hình.
export async function loadEventDetail(api, { event, homeId, nowMs = Date.now(), signal }) {
  const detail = await api.getEvent(event.event_id, { signal });
  const labelIds = new Set(detail.label_ids);
  const labelsTask =
    labelIds.size === 0
      ? Promise.resolve({ items: [] })
      : api.listLabels({
          home_id: detail.home_id ?? homeId,
          room_id: detail.room_id,
          from: detail.start_at,
          to: detail.end_at ?? new Date(nowMs).toISOString(),
        }, { signal });
  const questionIds = questionPredictionIds(detail.predictions);
  const [labels, ...answers] = await Promise.allSettled([
    labelsTask,
    ...questionIds.map((id) => api.getPredictionConfirmation(id, { signal })),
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
    labelsIncomplete: labels.status === 'fulfilled' && (labels.value.truncated || labels.value.items.filter((l) => labelIds.has(l.label_id)).length < labelIds.size),
    confirmations,
  };
}

function DecisionBadge({ status }) {
  const cls = status === 'accepted' ? 'ok' : status === 'mixed' ? 'unknown' : 'warn';
  return <span className={`badge ${cls}`}>{decisionText(status)}</span>;
}

export function EventList({ events, selectedId, onSelect, nowMs }) {
  const hasSeverity = events.some((event) => event.severity !== undefined);
  if (events.length === 0) return <p className="muted">Không có sự kiện nào khớp bộ lọc. Thử chọn khoảng “Tất cả”.</p>;
  return (
    <table className="events" tabIndex={0} aria-label="Danh sách sự kiện">
      <thead>
        <tr>
          <th>Mã sự kiện</th><th>Loại sự kiện</th>
          <th>Bắt đầu</th>
          <th>Thời lượng</th>
          <th>Phòng · nút</th>
          <th>Nguồn dự đoán</th>
          <th title="RF: điểm predict_proba của lớp dẫn đầu, chưa hiệu chỉnh thành xác suất đúng ngoài thực tế">Điểm mô hình</th>
          <th>Quyết định</th>
          <th>Nhãn thực tế</th>
          {hasSeverity && <th>Mức độ nghiêm trọng</th>}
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
              <td><button className="event-id-link" aria-haspopup="dialog" onClick={(click) => { click.stopPropagation(); onSelect(e.event_id); }}>{e.event_id}</button></td>
              <td>{e.event_type ?? '—'}</td>
              <td>{formatVnTime(e.start_at, { seconds: true, date: true })}</td>
              <td>
                {formatDuration(eventDurationS(e, nowMs))}
                {e.end_at === null && <span className="badge warn">đang diễn ra</span>}
              </td>
              <td>
                {e.room_id} · {e.node_id}
              </td>
              <td>{p ? <>{labelName(p.source_label)}<small className="muted"> · {methodText(p.method)}</small></> : 'chưa có'}</td>
              <td>{p ? formatConfidence(p.confidence) : '—'}</td>
              <td>{p ? <DecisionBadge status={p.decision_status} /> : '—'}</td>
              <td>{e.label_ids.length ? `${e.label_ids.length} nhãn` : '—'}</td>
              {hasSeverity && <td>{e.severity ?? '—'}</td>}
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

function LlmReview({ review, answer, api, onSaved, onReload }) {
  return (
    <div className="llm-review">
      <p>
        <strong>LLM xem lại:</strong> {labelName(review.source_label)} <DecisionBadge status={review.decision_status} />{' '}
        <span className="muted">({review.model_version})</span>
      </p>
      {review.explanation && <p>{review.explanation}</p>}
      <p className="muted small">{review.prediction_id} · {formatVnTime(review.as_of, { seconds: true })} · lượt đánh giá cho {review.review_of_prediction_id ?? 'bản gốc không có trong danh sách'}</p>
      {review.follow_up_question && (
        <p>
          <strong>Câu hỏi gửi chủ nhà:</strong> {review.follow_up_question}
          <br />
          {answer?.error ? (
            <span className="error">{friendlyError(answer.error)}</span>
          ) : answer?.confirmation ? (
            <>
              {answer.repeatedFrom && <span className="muted">Câu hỏi trùng, đã trả lời tại {windowText(answer.repeatedFrom.window_s).toLowerCase()} ({answer.repeatedFrom.prediction_id}). </span>}
              <strong>Trả lời:</strong> {answerText(answer.confirmation.answer)}
              {answer.confirmation.confirmed_source_label &&
                ` · xác nhận nguồn: ${labelName(answer.confirmation.confirmed_source_label)}`}
              {answer.confirmation.context_patch && ` · ngữ cảnh: ${contextText(answer.confirmation.context_patch)}`}
              <span className="muted"> · lúc {formatVnTime(answer.confirmation.answered_at, { seconds: true })}</span>
            </>
          ) : (
            <span className="muted">{answer?.repeatedAt
              ? `Câu hỏi trùng, trả lời tại ${windowText(answer.repeatedAt.window_s).toLowerCase()} (${answer.repeatedAt.prediction_id}).`
              : 'Chủ nhà chưa trả lời.'}</span>
          )}
        </p>
      )}
      {answer?.notice && <p role="status" className="banner warn">{answer.notice}</p>}
      {answer?.error && onReload && <button onClick={onReload}>Tải lại phản hồi</button>}
      {review.follow_up_question?.trim() && answer?.error === null && !answer.confirmation && !answer.repeatedAt && (
        <ConfirmationForm api={api} predictionId={review.prediction_id} onSaved={(record, notice) => onSaved(review.prediction_id, record, notice)} />
      )}
      <details><summary>Bộ đặc trưng của lượt LLM</summary><FeatureTable features={review.features} /></details>
    </div>
  );
}

export function EventDetail({ data, nowMs, api, onReload }) {
  const { detail, labels, labelsError, labelsIncomplete } = data;
  const [saved, setSaved] = useState({});
  const confirmations = questionAnswerStates(detail.predictions, { ...data.confirmations, ...saved });
  const predictions = [...detail.predictions].sort((a, b) => Date.parse(a.as_of) - Date.parse(b.as_of));
  const truth = labelsError || labelsIncomplete ? { state: 'none', text: 'Chưa đủ nhãn thực tế để đối chiếu' }
    : compareWithTruth(finalMlPrediction(predictions), labels);
  const onSaved = (id, record, notice) => setSaved((s) => ({ ...s, [id]: { confirmation: record, error: null, notice } }));
  return (
    <section className="card event-detail">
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
      <p>Hộ {detail.home_id} · Loại sự kiện: {detail.event_type ?? '—'} · Trạng thái: {detail.status === 'ongoing' ? 'Đang diễn ra' : detail.status === 'closed' ? 'Đã đóng' : '—'}</p>
      <p className="muted">Nhãn nguồn do ML dự đoán: {labelName(finalMlPrediction(predictions)?.source_label)} · <a href={`#devices/${encodeURIComponent(detail.node_id)}`}>Xem thiết bị</a></p>

      <h3>Nhãn thực tế do người dùng ghi nhận</h3>
      {labelsIncomplete && <p className="banner warn">Chưa tải đủ nhãn gắn với sự kiện. Không dùng danh sách thiếu để kết luận khớp/lệch.</p>}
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

      <h3>Diễn tiến dự đoán · mô hình ML và đánh giá LLM</h3>
      {groupPredictions(predictions).map(({ prediction: p, reviews }) => (
        <div key={p.prediction_id} className="prediction">
          <p>
            <strong>{windowText(p.window_s)}</strong> · {methodText(p.method)} ({p.model_version}) ·{' '}
            {labelName(p.source_label)} · tin cậy {formatConfidence(p.confidence)} <DecisionBadge status={p.decision_status} />
          </p>
          <p className="muted small">{p.prediction_id} · {formatVnTime(p.as_of, { seconds: true })}</p>
          {p.method !== 'llm' && p.explanation && <p>{p.explanation}</p>}
          {p.method !== 'llm' && <details><summary>Bộ đặc trưng tại mốc dự đoán</summary><FeatureTable features={p.features} /></details>}
          {p.method === 'llm' && <LlmReview review={p} answer={confirmations[p.prediction_id]} api={api} onSaved={onSaved} onReload={onReload} />}
          {reviews.map((r) => (
            <LlmReview key={r.prediction_id} review={r} answer={confirmations[r.prediction_id]} api={api} onSaved={onSaved} onReload={onReload} />
          ))}
        </div>
      ))}
      {detail.predictions.length === 0 && <p className="muted">Chưa có dự đoán nào.</p>}

      <h3>Thông tin cảm biến · Đặc trưng tại thời điểm sự kiện</h3>
      <p className="muted small">{detail.features ? `Bộ đặc trưng phiên bản 1 · thời điểm ${formatVnTime(detail.features.as_of, { seconds: true })}` : 'Chưa có dữ liệu đặc trưng'} · API sự kiện không cung cấp cờ trạng thái cảm biến hoặc số đo thô theo sự kiện.</p>
      <FeatureTable features={detail.features} />
    </section>
  );
}

function useEventDetail(api, homeId, event, refreshToken) {
  const [state, setState] = useState({ data: null, error: null, loading: false });
  // Đổi khi sự kiện có dự đoán mới hoặc vừa đóng, để chi tiết tự đọc lại.
  const version = event ? `${event.event_id}|${event.end_at}|${event.latest_prediction?.prediction_id}` : null;
  useEffect(() => {
    if (!event) return undefined;
    const controller = new AbortController();
    setState((s) => ({ data: s.data?.detail.event_id === event.event_id ? s.data : null, loading: true, error: null }));
    loadEventDetail(api, { event, homeId, signal: controller.signal })
      .then((data) => !controller.signal.aborted && setState({ data, error: null, loading: false }))
      .catch((error) => !controller.signal.aborted && setState((s) => ({ ...s, error, loading: false })));
    return () => {
      controller.abort();
    };
  }, [api, homeId, version, refreshToken]);
  return state;
}

function EventDrawer({ eventId, state, api, onClose, onReload }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog className="event-drawer" ref={ref} aria-label={`Chi tiết sự kiện ${eventId}`}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <div className="card-head"><strong>Chi tiết sự kiện</strong><button onClick={onClose} autoFocus>Đóng chi tiết</button></div>
    {state.loading && <p role="status">Đang tải chi tiết…</p>}
    {state.error && <p className="error">{friendlyError(state.error)} <button onClick={onReload}>Thử lại</button></p>}
    {state.data?.detail.event_id === eventId && <EventDetail key={eventId} data={state.data} nowMs={Date.now()} api={api} onReload={onReload} />}
  </dialog>;
}

export function Events({ api, homeId, defaultRange = '7d' }) {
  const nodes = useNodes(api, undefined);
  const [scopeHome, setScopeHome] = useState(homeId);
  const [rangeId, setRangeId] = useState(defaultRange);
  const [roomId, setRoomId] = useState('');
  const [sourceLabel, setSourceLabel] = useState('');
  const [selectedId, setSelectedId] = useState(null);

  // Khoảng thời gian tính lại mỗi lần poll để cửa sổ trượt theo giờ hiện tại.
  const scope = JSON.stringify([scopeHome, roomId, sourceLabel, rangeId]);
  const task = useCallback(
    (options) => api.listEvents(eventFilters({ homeId: scopeHome, roomId, sourceLabel, rangeId, nowMs: Date.now() }), options)
      .then((page) => ({ ...page, scope })),
    [api, scopeHome, roomId, sourceLabel, rangeId, scope],
  );
  const list = usePolling(task, EVENTS_POLL_MS);
  const events = list.data?.scope === scope ? list.data.items : [];
  const selected = events.find((e) => e.event_id === selectedId) ?? null;
  const detail = useEventDetail(api, scopeHome, selected, list.updatedAt?.getTime());
  const nowMs = Date.now();
  const homes = [...new Set([homeId, ...nodes.items.map((n) => n.home_id)])];
  const rooms = [...new Set(nodes.items.filter((n) => n.home_id === scopeHome).map((n) => n.room_id))].sort();

  return (
    <div className="events-page">
      {api.mode === 'mock' && <p className="banner warn">Dữ liệu mẫu · Không phải sự kiện trực tiếp.</p>}
      <section className="card events-filter">
      <h2>Sự kiện và dự đoán AI</h2>
      <div className="toolbar controls">
        <label>Hộ <select value={scopeHome} onChange={(e) => { setScopeHome(e.target.value); setRoomId(''); setSelectedId(null); }}>
          {homes.map((id) => <option key={id} value={id}>{id}</option>)}</select></label>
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
      {nodes.error && <p className="error">Không tải được danh mục phòng: {friendlyError(nodes.error)}</p>}
      <p className="muted small">Backend hiện chưa cung cấp mức độ nghiêm trọng hoặc loại sự kiện. Nhãn nguồn và trạng thái dự đoán lấy từ từng phương pháp ML/LLM.</p>
      </section>
      {list.error && <p className="error">{friendlyError(list.error)}</p>}
      {list.loading && <div className="card events-loading" role="status">Đang tải sự kiện…</div>}
      {list.data?.truncated && <p className="banner warn">Danh sách đã bị giới hạn phân trang. Hãy thu hẹp bộ lọc.</p>}
      {list.data && <section className="card events-list"><p className="muted small">Cuộn ngang để xem đầy đủ các cột.</p><EventList events={events} selectedId={selectedId} onSelect={setSelectedId} nowMs={nowMs} /></section>}

      {selected && <EventDrawer key={selected.event_id} eventId={selected.event_id} state={detail} api={api}
        onClose={() => setSelectedId(null)} onReload={list.refresh} />}
      {!selected && events.length > 0 && <p className="muted">Bấm vào một dòng để xem chi tiết dự đoán và câu hỏi LLM.</p>}
    </div>
  );
}
