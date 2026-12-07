import { useCallback } from 'react';
import { friendlyError } from '../api/errors.js';
import { formatVnTime } from '../lib/format.js';
import { usePolling } from '../lib/usePolling.js';
import { NodeCard } from './NodeCard.jsx';

// Đọc trạng thái và số đo mới nhất của mọi nút; lỗi từng nút không làm hỏng cả màn hình.
export async function loadOverview(api, homeId) {
  const nodes = await api.listNodes(homeId);
  const settle = (promise) => promise.then((value) => ({ ok: true, value })).catch((error) => ({ ok: false, error }));
  return Promise.all(
    nodes.items.map(async (node) => {
      const [status, latest, recent] = await Promise.all([
        settle(api.getNodeStatus(node.node_id)),
        settle(api.getLatest(node.node_id)),
        settle(api.getRecentReadings(node.node_id)),
      ]);
      return { node, status, latest, recent };
    }),
  );
}

export function Overview({ api, homeId, pollMs }) {
  const task = useCallback(() => loadOverview(api, homeId), [api, homeId]);
  const { data, error, updatedAt, loading, refresh } = usePolling(task, pollMs);
  const now = new Date();
  const updatedText = updatedAt ? formatVnTime(updatedAt.toISOString(), { seconds: true, date: false }) : null;
  const statusText = updatedText ? `Cập nhật lúc ${updatedText}` : loading ? 'Đang tải…' : 'Chưa lấy được dữ liệu';

  return (
    <>
      <div className="toolbar">
        <span className="muted">
          {statusText} · tự làm mới mỗi {Math.round(pollMs / 1000)} giây
        </span>
        <button onClick={refresh}>Làm mới</button>
      </div>

      {error && data && (
        <p className="banner warn">
          Không cập nhật được: {friendlyError(error)} Đang hiển thị số liệu lúc {updatedText}.
        </p>
      )}
      {error && !data && <p className="error">{friendlyError(error)}</p>}
      {!loading && data?.length === 0 && <p>Hộ {homeId} chưa có nút nào.</p>}
      {data?.map((snapshot) => (
        <NodeCard key={snapshot.node.node_id} snapshot={snapshot} now={now} />
      ))}
    </>
  );
}
