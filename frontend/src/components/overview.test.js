import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import { loadOverview } from './Overview.jsx';

describe('loadOverview', () => {
  it('ghép trạng thái và số đo cho từng nút', async () => {
    const snapshots = await loadOverview(createMockApi(), 'H01');

    expect(snapshots).toHaveLength(1);
    expect(snapshots[0].node.node_id).toBe('N01');
    expect(snapshots[0].status.ok).toBe(true);
    expect(snapshots[0].latest.value).toHaveProperty('pm25');
  });

  it('nút chưa có bản ghi chỉ lỗi ở nút đó', async () => {
    const api = {
      ...createMockApi(),
      listNodes: async () => ({ items: [{ node_id: 'N01', room_id: 'R01' }, { node_id: 'N03', room_id: 'R02' }] }),
      getLatest: async (id) => {
        if (id === 'N03') throw new ApiError(404, 'NO_READING', 'Chưa có');
        return { timestamp: null };
      },
      getNodeStatus: async () => ({ online: false, last_seen_at: null }),
    };

    const [n1, n3] = await loadOverview(api, 'H01');

    expect(n1.latest.ok).toBe(true);
    expect(n3.latest.ok).toBe(false);
    expect(n3.latest.error.code).toBe('NO_READING');
    expect(n3.status.ok).toBe(true);
  });

  it('không lấy được danh sách nút thì báo lỗi cho cả lượt', async () => {
    const api = {
      ...createMockApi(),
      listNodes: async () => {
        throw new ApiError(0, 'NETWORK_ERROR', 'mất mạng');
      },
    };

    await expect(loadOverview(api, 'H01')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
  });
});
