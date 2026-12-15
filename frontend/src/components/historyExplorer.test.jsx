import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { createMockApi } from '../api/mock.js';
import { HistoryExplorer, HistoryResults } from './HistoryExplorer.jsx';

const api = createMockApi();
const query = { home_id: 'home', from: '2026-11-26T01:00:00.000Z', to: '2026-11-26T02:00:00.000Z', limit: 100 };
const reading = { home_id: 'home', room_id: 'room', node_id: 'node', boot_id: 'boot', seq: 1,
  timestamp: '2026-11-26T01:00:10.000Z', pm25: 0, co2: null, sensor_flags: { sds011: 'ok', scd40: 'error' } };

describe('History Explorer', () => {
  it('bộ lọc hợp lệ, Apply/Reset và loading; fixture có thông báo riêng', () => {
    const html = renderToStaticMarkup(<HistoryExplorer api={api} homeId="home" />);
    for (const text of ['Hộ', 'Phòng', 'Nút đo', 'giờ Việt Nam', 'Áp dụng bộ lọc', 'Đặt lại bộ lọc', 'PM2.5', 'PM10', 'VOC thô', 'CO₂', 'Nhiệt độ', 'Độ ẩm']) expect(html).toContain(text);
    expect(html).toContain('Không phải dữ liệu đo trực tiếp');
    expect(html).toContain('Đang tải trang số đo');
    expect(html).toContain('aria-label="Phân trang số đo"');
    expect(html).not.toContain('Số đo cảm biến');
  });
  it('biểu đồ và bảng chỉ dùng thông số chọn, null khác 0, thời gian Việt Nam', () => {
    const html = renderToStaticMarkup(<HistoryResults api={api} query={query} readings={[reading]} measurements={['pm25', 'co2']} />);
    expect(html).toContain('cùng 1 bản ghi của trang hiện tại');
    expect(html).toContain('26/11/2026 08:00:10');
    expect(html).toContain('<td>0</td>');
    expect(html).toContain('<td>—</td>');
    expect(html).toContain('Chưa xác minh nhãn');
    expect(html).toContain('Biểu đồ PM2.5');
    expect(html).toContain('Biểu đồ CO₂');
    expect(html).not.toContain('Biểu đồ PM10');
    expect(html).toContain('href="#devices/node"');
  });
  it('không nối số đo của nhiều node thành một đường', () => {
    const html = renderToStaticMarkup(<HistoryResults api={api} query={query}
      readings={[reading, { ...reading, node_id: 'second', seq: 2 }]} measurements={['pm25']} />);
    expect(html.match(/aria-label="Biểu đồ PM2.5"/g)).toHaveLength(2);
    expect(html).toContain('second · room');
  });
  it('trang rỗng không tạo bảng hoặc biểu đồ giả', () => {
    const html = renderToStaticMarkup(<HistoryResults api={api} query={query} readings={[]} measurements={['pm25']} />);
    expect(html).toContain('Không có số đo');
    expect(html).not.toContain('<table');
    expect(html).not.toContain('<svg');
  });
});
