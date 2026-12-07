import { THRESHOLDS } from '../lib/alerts.js';
import { formatNumber } from '../lib/format.js';

const KIND_TEXT = { event: 'Sự kiện', threshold: 'Vượt mức', device: 'Thiết bị' };

function thresholdNote() {
  return THRESHOLDS.map(
    (t) => `${t.name} ${formatNumber(t.warn, t.key === 'pm25' ? 1 : 0)} / ${formatNumber(t.danger, t.key === 'pm25' ? 1 : 0)} ${t.unit}`,
  ).join(', ');
}

// Khung cảnh báo đầu tab Tổng quan. `eventsError` chỉ báo nhỏ, không che các cảnh báo khác.
export function AlertPanel({ alerts, eventsError = null }) {
  return (
    <section className="alerts" aria-live="polite">
      {alerts.length === 0 ? (
        <p className="alert ok">Không có cảnh báo.</p>
      ) : (
        alerts.map((a, i) => (
          <div key={`${a.kind}-${i}-${a.title}`} className={`alert ${a.level}`}>
            <span className="alert-kind">{KIND_TEXT[a.kind]}</span>
            <strong>{a.title}</strong>
            {a.detail && <span className="alert-detail"> {a.detail}</span>}
          </div>
        ))
      )}
      {eventsError && <p className="muted small">Chưa đọc được danh sách sự kiện nên có thể thiếu cảnh báo sự kiện.</p>}
      <p className="muted small">
        Mức tham khảo (cao / rất cao): {thresholdNote()}. Mốc PM2.5 lấy theo thang AQI của US EPA vốn tính trên trung bình
        24 giờ; ở đây so với số đo tức thời chỉ để nhắc thông gió, không phải cảnh báo y tế.
      </p>
    </section>
  );
}
