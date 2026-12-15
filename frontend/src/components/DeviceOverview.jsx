import { useCallback, useEffect } from 'react';
import { friendlyError } from '../api/errors.js';
import { alertTitle, buildAlerts, openEventFilters } from '../lib/alerts.js';
import { formatVnTime } from '../lib/format.js';
import { usePolling } from '../lib/usePolling.js';
import { AlertPanel } from './AlertPanel.jsx';
import { NodeCard } from './NodeCard.jsx';

// Đọc trạng thái và số đo mới nhất của mọi nút; lỗi từng nút không làm hỏng cả màn hình.
export async function loadOverview(api, homeId, options) {
  const nodes = await api.listNodes(homeId, options);
  options?.signal?.throwIfAborted();
  const settle = (promise) => promise.then((value) => ({ ok: true, value })).catch((error) => ({ ok: false, error }));
  return Promise.all(
    nodes.items.map(async (node) => {
      const [status, latest, recent] = await Promise.all([
        settle(api.getNodeStatus(node.node_id, options)),
        settle(api.getLatest(node.node_id, options)),
        settle(api.getRecentReadings(node.node_id, options)),
      ]);
      return { node, status, latest, recent };
    }),
  );
}

// Sự kiện chưa đóng cho cảnh báo A1; poll riêng để lỗi ở đây không chặn số đo.
export async function loadOpenEvents(api, homeId, nowMs = Date.now(), options) {
  const page = await api.listEvents(openEventFilters(homeId, nowMs), options);
  return page.items.filter((e) => e.end_at === null);
}

const BASE_TITLE = typeof document === 'undefined' ? '' : document.title;

export function Overview({ api, homeId, pollMs }) {
  const task = useCallback((options) => loadOverview(api, homeId, options), [api, homeId]);
  const { data, error, updatedAt, loading, refresh } = usePolling(task, pollMs);
  const eventsTask = useCallback((options) => loadOpenEvents(api, homeId, Date.now(), options), [api, homeId]);
  const events = usePolling(eventsTask, pollMs);
  const now = new Date();
  const alerts = buildAlerts({ snapshots: data ?? [], events: events.data ?? [], now });
  const titleText = alertTitle(alerts, BASE_TITLE);

  // Số cảnh báo hiện trên tiêu đề tab trình duyệt, để thấy được khi đang mở cửa sổ khác.
  useEffect(() => {
    document.title = titleText;
    return () => {
      document.title = BASE_TITLE;
    };
  }, [titleText]);
  const updatedText = updatedAt ? formatVnTime(updatedAt.toISOString(), { seconds: true, date: false }) : null;
  const statusText = updatedText ? `Cập nhật lúc ${updatedText}` : loading ? 'Đang tải…' : 'Chưa lấy được dữ liệu';

  return (
    <>
      <div className="toolbar">
        <span className="muted">
          {statusText} · tự làm mới mỗi {Math.round(pollMs / 1000)} giây
        </span>
        <button
          onClick={() => {
            refresh();
            events.refresh();
          }}
        >
          Làm mới
        </button>
      </div>

      {data && <AlertPanel alerts={alerts} eventsError={events.error} />}

      {error && data && (
        <p className="banner warn">
          Không cập nhật được: {friendlyError(error)} Đang hiển thị số liệu lúc {updatedText}.
        </p>
      )}
      {error && !data && <p className="error">{friendlyError(error)}</p>}
      {!loading && data?.length === 0 && <p>Hộ {homeId} chưa có nút đo nào.</p>}
      {data?.map((snapshot) => (
        <NodeCard key={snapshot.node.node_id} snapshot={snapshot} now={now} />
      ))}
    </>
  );
}
