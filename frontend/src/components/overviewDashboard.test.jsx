import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../api/mock.js';
import { MetricChart, Overview, loadOverview } from './Overview.jsx';
import { MEASUREMENTS } from '../lib/format.js';

const { polling } = vi.hoisted(() => ({ polling: vi.fn() }));
vi.mock('../lib/usePolling.js', () => ({ usePolling: polling }));
const api = createMockApi();
const state = (data, error = null) => ({ data, error, loading: data === null && !error, updatedAt: data ? new Date('2026-11-26T01:00:00Z') : null, refresh: vi.fn() });
function render(snapshots, events = { items: [], truncated: false }, error = null) {
  polling.mockReturnValueOnce(state(snapshots, error)).mockReturnValueOnce(state(events));
  return renderToStaticMarkup(<Overview api={api} homeId="H01" pollMs={5000} backend={{ text: 'Backend: không kiểm tra (dữ liệu mẫu)', tone: 'warn' }} />);
}

describe('Dashboard Overview', () => {
  beforeEach(() => polling.mockReset());
  it('có skeleton, 6 metrics và thông báo fixture rõ ràng', () => {
    const html = render(null, null);
    expect(html).toContain('Đang tải tổng quan');
    expect(html).not.toContain('Không có cảnh báo.');
    expect(html).toContain('Không phải số đo trực tiếp');
    expect(html.match(/class="card metric-card/g)).toHaveLength(6);
    for (const name of ['Tổng số nút đo', 'Đang trực tuyến', 'Ngoại tuyến', 'Sự kiện đang diễn ra', 'Diễn biến số đo', 'Theo dõi thiết bị', 'Trung tâm cảnh báo']) expect(html).toContain(name);
  });
  it('empty và lỗi danh sách node không hiện số 0 giả', () => {
    expect(render([])).toContain('Hộ H01 chưa có nút đo nào');
    expect(render(null, null, { code: 'NETWORK_ERROR' })).toContain('Chưa đủ dữ liệu để đánh giá cảnh báo thiết bị');
  });
  it('thiết bị và event dùng dữ liệu API, có chi tiết và View All', async () => {
    const snapshots = await loadOverview(api, 'H01');
    const events = await api.listEvents();
    const html = render(snapshots, events);
    expect(html).toContain('N01');
    expect(html).toContain('Phòng R01');
    expect(html).toContain('Xem chi tiết');
    expect(html).toContain('Xem tất cả');
    expect(html).toContain('Thông tin · Đã đóng');
    expect(html).toContain('trạng thái sự kiện không đồng nghĩa với đã xử lý');
    expect(html.match(/metric-featured/g)).toHaveLength(2);
    for (const name of ['1 giờ', '6 giờ', '24 giờ', '7 ngày']) expect(html).toContain(name);
  });
});

describe('MetricChart', () => {
  const measurement = MEASUREMENTS[0];
  it('giữ khoảng trống dữ liệu; tooltip hiện giờ và đơn vị', () => {
    const start = Date.parse('2026-11-26T01:00:00Z');
    const points = [10, 20, null, 40, 50].map((v, i) => ({ t: start + i * 60000, v }));
    const html = renderToStaticMarkup(<MetricChart measurement={measurement} points={points} bucket={60} />);
    expect(html.match(/<polyline/g)).toHaveLength(2);
    expect(html).toContain('<title>');
    expect(html).toContain('µg/m³');
    expect(html).not.toContain('NaN');
  });
  it('ít hơn hai mẫu không tạo đường giả', () => {
    expect(renderToStaticMarkup(<MetricChart measurement={measurement} points={[{ t: 0, v: 10 }]} />)).toContain('Chưa đủ hai mẫu');
  });
});
