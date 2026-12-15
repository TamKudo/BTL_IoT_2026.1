import { useRef, useState } from 'react';
import { friendlyError } from '../api/errors.js';
import { SOURCE_LABELS } from '../lib/format.js';
import { confirmationOperation, confirmationPayload } from '../lib/confirmation.js';

export function ConfirmationForm({ api, predictionId, onSaved }) {
  const [type, setType] = useState('text');
  const [value, setValue] = useState('');
  const [source, setSource] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const operation = useRef(null);
  const inFlight = useRef(false);
  if (!api) return null;
  if (api.mode !== 'api') return <p className="muted small">Chế độ dữ liệu mẫu chỉ xem. Kết nối Backend thật để gửi phản hồi.</p>;

  async function checkExisting() {
    const result = await api.getPredictionConfirmation(predictionId);
    if (result.confirmation) onSaved(result.confirmation, 'Đã đọc phản hồi được Backend lưu.');
    else setNotice('Backend chưa có phản hồi. Có thể thử gửi lại cùng nội dung và key.');
  }
  async function submit(event) {
    event.preventDefault();
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (!operation.current) operation.current = confirmationOperation(api, predictionId, confirmationPayload(type, value, source));
      onSaved(await operation.current(), 'Đã lưu phản hồi xác nhận.');
    } catch (failure) {
      setError(failure.code ? friendlyError(failure) : failure.message);
      if (failure.status === 409) {
        try { await checkExisting(); } catch { setNotice('Chưa đọc lại được phản hồi sau xung đột. Hãy kiểm tra kết quả.'); }
      } else if ([400, 401, 403, 404].includes(failure.status)) operation.current = null;
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  async function check() {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try { await checkExisting(); } catch (failure) { setError(friendlyError(failure)); }
    finally { inFlight.current = false; setBusy(false); }
  }
  return <form className="confirmation-form" onSubmit={submit}>
    <p className="muted small">Chỉ gửi một lần cho câu hỏi này. Phản hồi được lưu riêng với dự đoán ML và nhãn thực tế.</p>
    <fieldset disabled={busy || Boolean(operation.current)}>
      <legend>Phản hồi của bạn</legend>
      <label>Kiểu trả lời<select value={type} onChange={(e) => { setType(e.target.value); setValue(''); }}>
        <option value="text">Văn bản</option><option value="boolean">Có / Không</option><option value="integer">Số nguyên</option>
      </select></label>
      <label>Câu trả lời{type === 'boolean' ? <select required value={value} onChange={(e) => setValue(e.target.value)}>
        <option value="">Chọn phản hồi</option><option value="true">Có</option><option value="false">Không</option>
      </select> : <input required value={value} inputMode={type === 'integer' ? 'numeric' : 'text'}
        onChange={(e) => setValue(e.target.value)} />}</label>
      <label>Nguồn bạn xác nhận (tùy chọn)<select value={source} onChange={(e) => setSource(e.target.value)}>
        <option value="">Không xác nhận nhãn nguồn</option>
        {Object.entries(SOURCE_LABELS).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select></label>
    </fieldset>
    {operation.current && <p className="muted small">Lần thử lại giữ nguyên nội dung và Idempotency-Key.</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="muted" role="status">{notice}</p>}
    <div className="confirmation-actions"><button disabled={busy} type="submit">{busy ? 'Đang xử lý…' : operation.current ? 'Thử gửi lại' : 'Gửi phản hồi'}</button>
      <button type="button" disabled={busy} onClick={check}>Kiểm tra kết quả</button></div>
  </form>;
}
