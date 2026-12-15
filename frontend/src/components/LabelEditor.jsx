import { useEffect, useRef, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import { SOURCE_LABELS, formatVnTime, labelName } from '../lib/format.js';
import { contextText } from '../lib/events.js';
import { CONTEXT_FLAGS, LABEL_QUALITY_TEXT, LABEL_STATES, LABEL_STATE_TEXT, labelDraft, labelOperation, labelPayload } from '../lib/labels.js';

export function LabelEditor({ api, original, homeId, nodes, onClose, onSaved, onError }) {
  const [draft, setDraft] = useState(() => labelDraft(original, homeId));
  const [review, setReview] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const ref = useRef(null);
  const operation = useRef(null);
  const inFlight = useRef(false);
  useEffect(() => { const dialog = ref.current; dialog.showModal(); return () => dialog.close(); }, []);
  const homes = [...new Set([homeId, draft.home_id, ...nodes.map((n) => n.home_id)])];
  const rooms = [...new Set(nodes.filter((n) => n.home_id === draft.home_id).map((n) => n.room_id))];
  function update(key, value) { setDraft((s) => ({ ...s, [key]: value })); }
  async function save() {
    if (inFlight.current || conflict) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      if (!operation.current) operation.current = labelOperation(api, original, review);
      onSaved(await operation.current());
    } catch (failure) {
      const message = failure.code ? friendlyError(failure) : failure.message;
      setError(message);
      onError(message);
      if (failure.status === 409) setConflict(true);
      if ([400, 401, 403, 404].includes(failure.status)) operation.current = null;
    } finally { inFlight.current = false; setBusy(false); }
  }
  return <dialog ref={ref} className="label-editor" aria-label={original ? 'Chỉnh sửa nhãn' : 'Tạo nhãn'}
    onCancel={(event) => { event.preventDefault(); if (!inFlight.current) onClose(); }}>
    <div className="card-head"><h2>{original ? `Sửa ${original.label_id}` : 'Tạo nhãn hoạt động'}</h2><button disabled={busy} onClick={onClose}>Đóng</button></div>
    {error && <p className="error" role="alert">{error}</p>}
    {conflict && <p className="banner warn">Dữ liệu đã thay đổi hoặc thao tác bị xung đột. Đóng modal để tải lại trước khi sửa tiếp.</p>}
    {review ? <section>
      <h3>Xác nhận trước khi lưu</h3>
      <p>{draft.home_id} / {draft.room_id} · {labelName(draft.source_label)} · {LABEL_STATE_TEXT[draft.state] ?? draft.state}</p>
      <p>Bắt đầu: {formatVnTime(review.start_at ?? original?.start_at, { seconds: true })}</p>
      <p>Kết thúc: {formatVnTime(Object.hasOwn(review, 'end_at') ? review.end_at : original?.end_at, { seconds: true })}</p>
      <p>Chất lượng: {draft.label_quality} · Ghi chú: {draft.details || '—'}</p>
      <p>Ngữ cảnh: {contextText(review.context ?? original?.context ?? {})}</p>
      <p className="muted small">{original ? 'Kiểm tra các thay đổi trước khi lưu.' : 'Nhãn mới bắt đầu ở trạng thái đang hoạt động.'} Kiểm tra lại cả ngữ cảnh đã nhập trước khi xác nhận.</p>
      {operation.current && <p className="banner warn">Chưa xác nhận được kết quả lần lưu trước. Thử lại sẽ gửi lại cùng thay đổi.</p>}
      <div className="label-actions"><button disabled={busy || conflict} onClick={save}>{busy ? 'Đang lưu…' : operation.current ? 'Thử lưu lại' : 'Xác nhận lưu'}</button>
        <button disabled={busy || Boolean(operation.current)} onClick={() => { setReview(null); setError(null); }}>Quay lại chỉnh sửa</button></div>
    </section> : <form onSubmit={(event) => {
      event.preventDefault();
      try { setReview(labelPayload(draft, original)); setError(null); } catch (failure) { setError(failure.message); }
    }}>
      <div className="label-form-grid">
        <label>Hộ<select disabled={Boolean(original)} value={draft.home_id} onChange={(e) => { update('home_id', e.target.value); update('room_id', ''); }}>
          {homes.map((id) => <option key={id} value={id}>{id}</option>)}</select></label>
        <label>Phòng<input required disabled={Boolean(original)} list="label-room-options" value={draft.room_id} onChange={(e) => update('room_id', e.target.value)} /></label>
        <datalist id="label-room-options">{rooms.map((id) => <option key={id} value={id} />)}</datalist>
        <label>Nguồn hoạt động<select required value={draft.source_label} onChange={(e) => update('source_label', e.target.value)}>
          <option value="">Chọn nguồn</option>{Object.entries(SOURCE_LABELS).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
        <label>Chất lượng<select value={draft.label_quality} onChange={(e) => update('label_quality', e.target.value)}>{Object.entries(LABEL_QUALITY_TEXT).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
        <label>Bắt đầu (giờ VN)<input required type="datetime-local" step="0.001" value={draft.start} onChange={(e) => update('start', e.target.value)} /></label>
        {original && <><label>Kết thúc (giờ VN)<input type="datetime-local" step="0.001" required={draft.state === 'completed'} value={draft.end} onChange={(e) => update('end', e.target.value)} /></label>
          <label>Trạng thái<select value={draft.state} onChange={(e) => update('state', e.target.value)}>{LABEL_STATES[original.state].map((state) => <option key={state} value={state}>{LABEL_STATE_TEXT[state] ?? state}</option>)}</select></label></>}
        {CONTEXT_FLAGS.map(([key, name]) => <label key={key}>{name}<select value={draft[key]} onChange={(e) => update(key, e.target.value)}>
          <option value="">Chưa ghi nhận</option><option value="true">Có / bật / mở</option><option value="false">Không / tắt / đóng</option></select></label>)}
        <label>Số người<input inputMode="numeric" value={draft.occupancy} onChange={(e) => update('occupancy', e.target.value)} /></label>
      </div>
      <label className="label-notes">Ghi chú<textarea value={draft.details} onChange={(e) => update('details', e.target.value)} /></label>
      <button type="submit">Xem lại trước khi lưu</button>
    </form>}
  </dialog>;
}
