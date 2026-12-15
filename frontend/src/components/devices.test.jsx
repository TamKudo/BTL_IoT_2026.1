import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../api/mock.js';
import { ApiError } from '../api/errors.js';
import { loadDevice, loadDevices } from '../lib/devices.js';
import { DeviceDetail, DeviceHistory, DeviceList, DeviceSummary, Devices, SensorHealth } from './Devices.jsx';

const { polling } = vi.hoisted(() => ({ polling: vi.fn() }));
vi.mock('../lib/usePolling.js', () => ({ usePolling: polling }));
const api = createMockApi();
const initial = { data: null, loading: true, error: null, updatedAt: null, refresh: vi.fn() };

describe('Devices UI', () => {
  beforeEach(() => polling.mockReturnValue(initial));
  it('loading, empty và lỗi có nội dung riêng', () => {
    const props = { api, homeId: 'H01', pollMs: 5000 };
    expect(renderToStaticMarkup(<DeviceList {...props} />)).toContain('Đang tải thiết bị');
    polling.mockReturnValue({ ...initial, loading: false, data: { items: [] } });
    expect(renderToStaticMarkup(<DeviceList {...props} />)).toContain('chưa đăng ký nút đo nào');
    polling.mockReturnValue({ ...initial, loading: false, error: new ApiError(0, 'NETWORK_ERROR', 'Network error') });
    expect(renderToStaticMarkup(<DeviceList {...props} />)).toContain('Không kết nối được');
  });
  it('card có metadata, bộ lọc và link chi tiết theo ID thực', async () => {
    polling.mockReturnValue({ ...initial, loading: false, data: await loadDevices(api, 'H01') });
    const html = renderToStaticMarkup(<Devices api={api} homeId="H01" pollMs={5000} />);
    for (const text of ['Hộ H01', 'Phòng R01', 'Ghi nhận gần nhất', 'Tình trạng cảm biến', 'SDS011', 'SGP40', 'SCD40', 'Tất cả', 'Trực tuyến', 'Ngoại tuyến']) expect(html).toContain(text);
    expect(html).toContain('href="#devices/N01"');
    expect(html).toContain('Không phải thiết bị đang kết nối thực tế');
  });
  it('giữ 0 khác null, sensor không có dữ liệu không báo ok', async () => {
    const snapshot = await loadDevice(api, 'H01', 'N01');
    snapshot.latest.value.pm25 = 0;
    snapshot.latest.value.pm10 = null;
    snapshot.latest.value.sensor_flags = null;
    snapshot.status.value.sensor_flags = null;
    const html = renderToStaticMarkup(<DeviceSummary snapshot={snapshot} />);
    expect(html).toContain('<dd>0 <small>µg/m³</small></dd>');
    expect(html).toContain('<dd>— <small>µg/m³</small></dd>');
    const sensorHtml = renderToStaticMarkup(<SensorHealth snapshot={snapshot} />);
    expect(sensorHtml).toContain('Backend chưa cung cấp trạng thái cảm biến');
    expect(sensorHtml).not.toContain('badge ok');
  });
  it('detail hiện giờ nhận, giờ đo, mẫu SCD40 và lịch sử đúng node', async () => {
    polling.mockReturnValue({ ...initial, loading: false, data: await loadDevice(api, 'H01', 'N01') });
    const html = renderToStaticMarkup(<DeviceDetail api={api} homeId="H01" nodeId="N01" pollMs={5000} />);
    for (const text of ['Chi tiết thiết bị · N01', 'Backend nhận số đo', 'Thời điểm đo', 'Mẫu SCD40', 'Lịch sử số đo · N01', '15 phút', '1 giờ', '6 giờ']) expect(html).toContain(text);
    expect(html).toContain('href="#devices"');
  });
  it('node không tìm thấy không có thông tin/biểu đồ của node khác', () => {
    polling.mockReturnValue({ ...initial, loading: false, error: { code: 'NOT_FOUND', message: 'Không tìm thấy node' } });
    const html = renderToStaticMarkup(<DeviceDetail api={api} homeId="H01" nodeId="missing" pollMs={5000} />);
    expect(html).toContain('Không tìm thấy node');
    expect(html).not.toContain('Lịch sử số đo');
  });
  it('lịch sử loading và nút đi đến mẫu mới nhất an toàn khi chưa có timestamp', () => {
    const html = renderToStaticMarkup(<DeviceHistory api={api} nodeId="dynamic" latestTimestamp={null} />);
    expect(html).toContain('Đang tải lịch sử số đo');
    expect(html).toContain('<button disabled="">Tới số đo mới nhất');
  });
});
