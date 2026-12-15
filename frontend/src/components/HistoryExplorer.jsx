import { useEffect, useMemo, useState } from 'react';
import { Filter, RotateCcw } from 'lucide-react';
import { friendlyError } from '../api/errors.js';
import { MEASUREMENTS, formatNumber, formatVnTime, labelName } from '../lib/format.js';
import { buildBands } from '../lib/history.js';
import { deviceSeries } from '../lib/devices.js';
import { defaultHistoryDraft, groupHistoryReadings, historyQuery, labelPageFilters, nextHistoryPage, readingLabels, readingPageFrame } from '../lib/historyExplorer.js';
import { TimeChart } from './TimeChart.jsx';
import './historyExplorer.css';

export function HistoryResults({ api, readings, query, measurements }) {
  const [cursor, setCursor] = useState(null);
  const [retry, setRetry] = useState(0);
  const [labels, setLabels] = useState({ items: [], next: null, loading: true, error: null });
  const filters = useMemo(() => labelPageFilters(readings, query), [readings, query]);
  useEffect(() => {
    if (!readings.length) return;
    const controller = new AbortController();
    setLabels((s) => ({ ...s, loading: true, error: null }));
    api.getLabelsPage({ ...filters, cursor }, { signal: controller.signal })
      .then((page) => !controller.signal.aborted && setLabels((s) => ({
        items: [...new Map([...(cursor ? s.items : []), ...page.items].map((l) => [l.label_id, l])).values()],
        next: page.next_cursor, loading: false, error: null,
      })))
      .catch((error) => !controller.signal.aborted && setLabels((s) => ({ ...s, loading: false, error })));
    return () => controller.abort();
  }, [api, readings, filters, cursor, retry]);
  const frame = readingPageFrame(readings, query);
  const fields = MEASUREMENTS.filter((m) => measurements.includes(m.key));
  const groups = groupHistoryReadings(readings);
  const incomplete = labels.loading || labels.error || labels.next;
  if (!readings.length) return <section className="card history-empty"><h2>Không có số đo</h2><p>Thử đổi khoảng thời gian, phòng hoặc nút đo.</p></section>;
  return <>
    <section className="card history-visualization">
      <h2>Lịch sử cảm biến</h2>
      <p className="muted">Biểu đồ và bảng dùng cùng {readings.length} bản ghi của trang hiện tại.</p>
      <p className="muted small">{formatVnTime(frame.from, { seconds: true })} → {formatVnTime(frame.to, { seconds: true })} · tách riêng từng nút đo · đoạn trống là thiếu dữ liệu</p>
      <div className="history-explorer-charts">{groups.flatMap((group) => {
        const scopedLabels = labels.items.filter((l) => l.home_id === group.home && l.room_id === group.room);
        return fields.map((m) => <section key={`${group.key}-${m.key}`}>
          <h3>{group.node} · {group.room}</h3>
          <TimeChart measurement={m} points={deviceSeries(group.readings, m).filter((p) => p.t >= frame.fromMs && p.t < frame.toMs)}
            bands={buildBands(scopedLabels, [], frame.fromMs, frame.toMs)} frame={frame}
            dateTicks={frame.toMs - frame.fromMs >= 864e5}
            tickMinutes={Math.max(1, Math.ceil((frame.toMs - frame.fromMs) / 360000))} />
        </section>);
      })}</div>
    </section>
    <section className="card history-data">
      <h2>Số đo cảm biến</h2>
      <p className="muted small">Giờ Việt Nam · nhãn đối chiếu theo phòng và khoảng thời gian, không phải dự đoán ML.</p>
      {labels.loading && <p role="status">Đang tải nhãn của trang này…</p>}
      {labels.error && <p className="error">Không tải được nhãn: {friendlyError(labels.error)} <button onClick={() => setRetry((v) => v + 1)}>Thử lại nhãn</button></p>}
      {labels.next && <p className="banner warn">Chưa tải đủ nhãn. Các hàng chưa khớp chưa thể kết luận là không có nhãn. <button disabled={labels.loading || Boolean(labels.error)} onClick={() => setCursor(labels.next)}>Tải thêm nhãn</button></p>}
      <div className="history-table-scroll" role="region" aria-label="Bảng số đo" tabIndex={0}>
        <table>
          <thead><tr><th>Thời điểm (giờ VN)</th><th>Nút đo</th><th>Phòng</th>
            {fields.map((m) => <th key={m.key}>{m.name}<small>{m.unit}</small></th>)}<th>Nhãn</th>
          </tr></thead>
          <tbody>{readings.map((row) => {
            const matches = readingLabels(row, labels.items);
            return <tr key={`${row.node_id}-${row.boot_id}-${row.seq}`}>
              <td>{formatVnTime(row.timestamp, { seconds: true })}</td>
              <td><a href={`#devices/${encodeURIComponent(row.node_id)}`}>{row.node_id}</a></td><td>{row.room_id}</td>
              {fields.map((m) => <td key={m.key}>{formatNumber(row[m.key], m.digits)}</td>)}
              <td>{matches.length ? matches.map((l) => labelName(l.source_label)).join(', ') : incomplete ? 'Chưa xác minh nhãn' : '—'}</td>
            </tr>;
          })}</tbody>
        </table>
      </div>
    </section>
  </>;
}

export function HistoryExplorer({ api, homeId }) {
  const initial = useMemo(() => defaultHistoryDraft(homeId), [homeId]);
  const [draft, setDraft] = useState(initial);
  const [shown, setShown] = useState(initial.measurements);
  const [validation, setValidation] = useState(null);
  const [metadata, setMetadata] = useState({ items: [], loading: true, error: null });
  const [metaRetry, setMetaRetry] = useState(0);
  const [page, setPage] = useState(() => ({ filters: historyQuery(initial), cursors: [null], index: 0, revision: 0 }));
  const [result, setResult] = useState({ data: null, loading: true, error: null });
  const cursor = page.cursors[page.index];
  const requestKey = JSON.stringify([page.filters, cursor, page.revision]);
  useEffect(() => {
    const controller = new AbortController();
    setMetadata((s) => ({ ...s, loading: true, error: null }));
    api.listNodes(undefined, { signal: controller.signal }).then((r) => !controller.signal.aborted && setMetadata({ ...r, loading: false, error: null }))
      .catch((error) => !controller.signal.aborted && setMetadata({ items: [], loading: false, error }));
    return () => controller.abort();
  }, [api, metaRetry]);
  useEffect(() => {
    const controller = new AbortController();
    setResult({ data: null, loading: true, error: null });
    api.getReadingsPage({ ...page.filters, cursor }, { signal: controller.signal })
      .then((data) => !controller.signal.aborted && setResult({ data, loading: false, error: null, key: requestKey }))
      .catch((error) => !controller.signal.aborted && setResult({ data: null, loading: false, error }));
    return () => controller.abort();
  }, [api, requestKey]);
  const homes = [...new Set([homeId, ...metadata.items.map((n) => n.home_id)])];
  const scopedNodes = metadata.items.filter((n) => n.home_id === draft.home_id);
  const rooms = [...new Set(scopedNodes.map((n) => n.room_id))].sort();
  const nodeOptions = scopedNodes.filter((n) => !draft.room_id || n.room_id === draft.room_id);
  const data = result.key === requestKey ? result.data : null;
  function apply(event) {
    event.preventDefault();
    try {
      const filters = historyQuery(draft);
      setValidation(null);
      setShown(draft.measurements);
      setPage((s) => ({ filters, cursors: [null], index: 0, revision: s.revision + 1 }));
    } catch (error) { setValidation(error.message); }
  }
  function reset() {
    const next = defaultHistoryDraft(homeId);
    setDraft(next);
    setShown(next.measurements);
    setValidation(null);
    setPage((s) => ({ filters: historyQuery(next), cursors: [null], index: 0, revision: s.revision + 1 }));
  }
  function update(key, value) { setDraft((s) => ({ ...s, [key]: value })); }
  return <div className="history-explorer">
    {api.mode === 'mock' && <p className="banner warn">Dữ liệu mẫu · Không phải dữ liệu đo trực tiếp.</p>}
    <form className="card history-filter" onSubmit={apply}>
      <h2><Filter size={18} aria-hidden="true" /> Lọc lịch sử</h2>
      <div className="history-filter-grid">
        <label>Hộ<select value={draft.home_id} onChange={(e) => setDraft((s) => ({ ...s, home_id: e.target.value, room_id: '', node_id: '' }))}>
          {homes.map((id) => <option key={id} value={id}>{id}</option>)}</select></label>
        <label>Phòng<select value={draft.room_id} onChange={(e) => setDraft((s) => ({ ...s, room_id: e.target.value, node_id: '' }))}>
          <option value="">Tất cả phòng</option>{rooms.map((id) => <option key={id} value={id}>{id}</option>)}</select></label>
        <label>Nút đo<select value={draft.node_id} onChange={(e) => update('node_id', e.target.value)}>
          <option value="">Tất cả nút đo</option>{nodeOptions.map((n) => <option key={n.node_id} value={n.node_id}>{n.node_id} · {n.room_id}</option>)}</select></label>
        <label>Từ (giờ Việt Nam)<input type="datetime-local" required value={draft.from} onChange={(e) => update('from', e.target.value)} /></label>
        <label>Đến (giờ Việt Nam)<input type="datetime-local" required value={draft.to} onChange={(e) => update('to', e.target.value)} /></label>
        <label>Bản ghi / trang<select value={draft.limit} onChange={(e) => update('limit', Number(e.target.value))}>
          {[25, 50, 100, 250, 500].map((limit) => <option key={limit} value={limit}>{limit}</option>)}</select></label>
      </div>
      <fieldset><legend>Thông số cần xem</legend><div className="history-measurements">{MEASUREMENTS.map((m) => (
        <label key={m.key}><input type="checkbox" checked={draft.measurements.includes(m.key)} onChange={(e) =>
          update('measurements', e.target.checked ? [...draft.measurements, m.key] : draft.measurements.filter((key) => key !== m.key))} />{m.name}</label>
      ))}</div></fieldset>
      <p className="muted small">Hộ lấy theo cấu hình và các nút đo mà mã truy cập cho phép. Thông số được chọn để hiển thị, không gửi thành tham số API.</p>
      {metadata.loading && <p className="muted small" role="status">Đang tải danh mục nút đo…</p>}
      {metadata.error && <p className="error">{friendlyError(metadata.error)} <button type="button" onClick={() => setMetaRetry((v) => v + 1)}>Tải lại danh mục</button></p>}
      {metadata.truncated && <p className="banner warn">Danh mục nút đo chưa đầy đủ do giới hạn phân trang.</p>}
      {validation && <p className="error" role="alert">{validation}</p>}
      <div className="history-filter-actions"><button type="submit">Áp dụng bộ lọc</button><button type="button" onClick={reset}><RotateCcw size={15} /> Đặt lại bộ lọc</button></div>
    </form>
    <div className="history-page-info"><span className="muted">Đang áp dụng: {page.filters.home_id} · {formatVnTime(page.filters.from)} → {formatVnTime(page.filters.to)}</span>
      <span className="muted small">{page.filters.room_id || 'Tất cả phòng'} · {page.filters.node_id || 'Tất cả nút đo'}</span>
    </div>
    {result.loading && <div className="card history-empty" role="status">Đang tải trang số đo…</div>}
    {result.error && <p className="error">{friendlyError(result.error)} <button onClick={() => setPage((s) => ({ ...s, revision: s.revision + 1 }))}>Thử lại</button></p>}
    {data && <HistoryResults key={requestKey} api={api} readings={data.items} query={page.filters} measurements={shown} />}
    <nav className="history-pagination" aria-label="Phân trang số đo">
      <button disabled={page.index === 0 || result.loading} onClick={() => setPage((s) => ({ ...s, index: s.index - 1 }))}>Trang trước</button>
      <span>Trang {page.index + 1} · {data ? data.items.length : '—'} bản ghi</span>
      <button disabled={!data?.next_cursor || result.loading} onClick={() => setPage((s) => nextHistoryPage(s, data.next_cursor))}>Trang tiếp</button>
    </nav>
  </div>;
}
