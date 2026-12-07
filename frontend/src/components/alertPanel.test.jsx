import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import { AlertPanel } from './AlertPanel.jsx';
import { Overview, loadOpenEvents } from './Overview.jsx';

describe('AlertPanel', () => {
  it('không có cảnh báo', () => {
    const html = renderToStaticMarkup(<AlertPanel alerts={[]} />);
    expect(html).toContain('Không có cảnh báo.');
    expect(html).toContain('PM2.5 35,5 / 55,5 µg/m³, CO₂ 1.000 / 1.500 ppm');
    expect(html).toContain('không phải cảnh báo y tế');
  });

  it('hiện từng cảnh báo theo mức màu và loại', () => {
    const html = renderToStaticMarkup(
      <AlertPanel
        alerts={[
          { level: 'danger', kind: 'device', title: 'Nút N01 mất kết nối', detail: 'Lần cuối thấy 2 phút trước.' },
          { level: 'warn', kind: 'event', title: 'Đang có sự kiện', detail: '' },
        ]}
        eventsError={new Error('x')}
      />,
    );
    expect(html).toContain('class="alert danger"');
    expect(html).toContain('Thiết bị');
    expect(html).toContain('<strong>Nút N01 mất kết nối</strong>');
    expect(html).toContain('class="alert warn"');
    expect(html).toContain('có thể thiếu cảnh báo sự kiện');
  });
});

describe('loadOpenEvents', () => {
  it('chỉ giữ sự kiện chưa đóng và gửi khoảng 1 giờ', async () => {
    const calls = [];
    const api = {
      listEvents: async (f) => {
        calls.push(f);
        return { items: [{ event_id: 'E1', end_at: null }, { event_id: 'E2', end_at: '2026-11-26T01:00:00Z' }] };
      },
    };
    const events = await loadOpenEvents(api, 'H01', Date.parse('2026-11-26T02:00:00.000Z'));
    expect(events.map((e) => e.event_id)).toEqual(['E1']);
    expect(calls[0]).toEqual({ home_id: 'H01', from: '2026-11-26T01:00:00.000Z', to: '2026-11-26T02:00:00.000Z' });
  });

  it('fixture không có sự kiện đang mở', async () => {
    expect(await loadOpenEvents(createMockApi(), 'H01')).toEqual([]);
  });

  it('lỗi thì ném ra để poller giữ dữ liệu cũ', async () => {
    const api = { listEvents: async () => Promise.reject(new ApiError(0, 'NETWORK_ERROR', 'x')) };
    await expect(loadOpenEvents(api, 'H01')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
  });
});

describe('Overview', () => {
  it('render lần đầu chưa có dữ liệu thì chưa hiện khung cảnh báo', () => {
    const html = renderToStaticMarkup(<Overview api={createMockApi()} homeId="H01" pollMs={5000} />);
    expect(html).toContain('Đang tải…');
    expect(html).not.toContain('Không có cảnh báo');
  });
});
