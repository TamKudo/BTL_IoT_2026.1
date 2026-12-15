import { useEffect, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import { contextText } from '../lib/events.js';
import { formatVnTime, labelName } from '../lib/format.js';
import { LABEL_QUALITY_TEXT, LABEL_STATE_TEXT, labelUtcTime } from '../lib/labels.js';
import { useNodes } from './History.jsx';
import { LabelEditor } from './LabelEditor.jsx';
import './labels.css';

export function Labels({ api, homeId }) {
  const nodes = useNodes(api, undefined);
  const [draft, setDraft] = useState({ home_id: homeId, room_id: '', from: '', to: '' });
  const [filters, setFilters] = useState({ home_id: homeId, limit: 50 });
  const [cursors, setCursors] = useState([null]);
  const [index, setIndex] = useState(0);
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ data: null, loading: true, error: null });
  const [editor, setEditor] = useState(null);
  const [toast, setToast] = useState(null);
  const cursor = cursors[index];
  const key = JSON.stringify([filters, cursor, revision]);
  useEffect(() => {
    const controller = new AbortController();
    setState({ data: null, loading: true, error: null });
    api.getLabelsPage({ ...filters, cursor }, { signal: controller.signal })
      .then((data) => !controller.signal.aborted && setState({ data, loading: false, error: null, key }))
      .catch((error) => !controller.signal.aborted && setState({ data: null, loading: false, error }));
    return () => controller.abort();
  }, [api, key]);
  const data = state.key === key ? state.data : null;
  const homes = [...new Set([homeId, ...nodes.items.map((n) => n.home_id)])];
  const rooms = [...new Set(nodes.items.filter((n) => n.home_id === draft.home_id).map((n) => n.room_id))];
  function reload() { setCursors([null]); setIndex(0); setRevision((v) => v + 1); }
  function apply(event) {
    event.preventDefault();
    try {
      const next = { home_id: draft.home_id, limit: 50 };
      if (draft.room_id) next.room_id = draft.room_id;
      if (draft.from) next.from = labelUtcTime(draft.from);
      if (draft.to) next.to = labelUtcTime(draft.to);
      if (next.from && next.to && next.from >= next.to) throw new Error('Mốc bắt đầu phải trước mốc kết thúc.');
      setFilters(next); reload(); setToast(null);
    } catch (error) { setToast({ kind: 'error', text: error.message }); }
  }
  return <div className="labels-page">
    <div className="toolbar"><p className="muted">Nhãn hoạt động · tách riêng khỏi ML/LLM</p><button disabled={api.mode !== 'api'} onClick={() => setEditor({ original: null })}>Tạo nhãn</button></div>
    {api.mode !== 'api' && <p className="banner warn">Dữ liệu mẫu chỉ để xem. Kết nối Backend thật để tạo hoặc sửa nhãn.</p>}
    <form className="card toolbar controls" onSubmit={apply}>
      <label>Hộ <select value={draft.home_id} onChange={(e) => setDraft((s) => ({ ...s, home_id: e.target.value, room_id: '' }))}>
        {homes.map((id) => <option key={id} value={id}>{id}</option>)}</select></label>
      <label>Phòng <select value={draft.room_id} onChange={(e) => setDraft((s) => ({ ...s, room_id: e.target.value }))}>
        <option value="">Tất cả</option>{rooms.map((id) => <option key={id} value={id}>{id}</option>)}</select></label>
      <label>Từ (VN)<input type="datetime-local" value={draft.from} onChange={(e) => setDraft((s) => ({ ...s, from: e.target.value }))} /></label>
      <label>Đến (VN)<input type="datetime-local" value={draft.to} onChange={(e) => setDraft((s) => ({ ...s, to: e.target.value }))} /></label>
      <button type="submit">Áp dụng bộ lọc</button><button type="button" onClick={reload}>Làm mới</button>
    </form>
    <p className="muted small">Lọc theo hộ, phòng và khoảng thời gian. Nhãn đã hủy không nằm trong danh sách.</p>
    {nodes.error && <p className="error">Danh mục phòng: {friendlyError(nodes.error)}</p>}
    {state.loading && <p className="card" role="status">Đang tải nhãn…</p>}
    {state.error && <p className="error">{friendlyError(state.error)} <button onClick={reload}>Thử lại</button></p>}
    {data?.items.length === 0 && <section className="card"><h2>Chưa có nhãn hoạt động</h2><p className="muted">Thử đổi bộ lọc hoặc tạo nhãn mới.</p></section>}
    {data && data.items.length > 0 && <section className="card labels-table"><p className="muted small">Cuộn ngang để xem đầy đủ các cột.</p><table tabIndex={0} aria-label="Danh sách nhãn hoạt động"><thead><tr>
      <th>Mã nhãn / Nguồn</th><th>Hộ / Phòng</th><th>Bắt đầu / Kết thúc (giờ VN)</th><th>Trạng thái / Chất lượng</th><th>Thông tin</th><th>Thao tác</th>
    </tr></thead><tbody>{data.items.map((label) => <tr key={label.label_id}>
      <td><strong>{labelName(label.source_label)}</strong><small>{label.label_id}</small></td>
      <td>{label.home_id} / {label.room_id}</td><td>{formatVnTime(label.start_at, { seconds: true })}<small>{formatVnTime(label.end_at, { seconds: true })}</small></td>
      <td>{LABEL_STATE_TEXT[label.state] ?? label.state}<small>{LABEL_QUALITY_TEXT[label.label_quality] ?? label.label_quality} · phiên bản {label.revision}</small></td>
      <td><details><summary>Ngữ cảnh / ghi chú</summary><p>{contextText(label.context)}</p><p>{label.details ?? '—'}</p></details></td>
      <td><button disabled={api.mode !== 'api' || label.state === 'cancelled'} onClick={() => setEditor({ original: label })}>Chỉnh sửa</button></td>
    </tr>)}</tbody></table></section>}
    <nav aria-label="Phân trang nhãn" className="label-actions">
      <button disabled={index === 0 || state.loading} onClick={() => setIndex((v) => v - 1)}>Trang trước</button><span>Trang {index + 1}</span>
      <button disabled={!data?.next_cursor || state.loading} onClick={() => { setCursors((s) => [...s.slice(0, index + 1), data.next_cursor]); setIndex((v) => v + 1); }}>Trang tiếp</button>
    </nav>
    {toast && <div className={`label-toast ${toast.kind}`} role={toast.kind === 'error' ? 'alert' : 'status'}>{toast.text}<button onClick={() => setToast(null)}>Đóng thông báo</button></div>}
    {editor && <LabelEditor api={api} original={editor.original} homeId={filters.home_id} nodes={nodes.items}
      onClose={() => { setEditor(null); reload(); }} onError={(text) => setToast({ kind: 'error', text })}
      onSaved={(label) => { setEditor(null); reload(); setToast({ kind: 'success', text: `Đã lưu ${label.label_id} · phiên bản ${label.revision}` }); }} />}
  </div>;
}
