import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import telemetry from '../../../contracts/fixtures/telemetry.json';
import { ApiError } from '../api/errors.js';
import { NodeCard } from './NodeCard.jsx';

const node = { node_id: 'N01', room_id: 'R01' };
const now = new Date('2026-11-26T01:00:05Z');

function render(status, latest) {
  return renderToStaticMarkup(<NodeCard snapshot={{ node, status, latest }} now={now} />);
}

describe('NodeCard', () => {
  it('hiện đủ 6 số đo khi mọi cảm biến ok', () => {
    const html = render({ ok: true, value: rest.node_status }, { ok: true, value: telemetry.valid });

    expect(html).toContain('Trực tuyến');
    expect(html).toContain('25.000');
    expect(html).toContain('62,1');
    expect(html).not.toContain('tile-note');
  });

  it('cảm biến lỗi thì ô trống hiện "—" và lý do, không hiện 0', () => {
    const html = render({ ok: true, value: rest.node_status }, { ok: true, value: telemetry.sensor_unavailable });

    expect(html.match(/<div class="tile-value">—<\/div>/g)).toHaveLength(6);
    expect(html).not.toMatch(/tile-value">0/);
    expect(html).toContain('Lỗi');
    expect(html).toContain('Đang khởi động');
    expect(html).toContain('Dữ liệu cũ');
  });

  it('nút chưa đồng bộ giờ thì nhắc rõ', () => {
    const html = render({ ok: true, value: rest.node_status }, { ok: true, value: telemetry.unsynced });
    expect(html).toContain('chưa đồng bộ giờ');
  });

  it('nút chưa có bản ghi hiện chữ xám, lỗi khác hiện chữ đỏ', () => {
    const noReading = render(
      { ok: true, value: { ...rest.node_status, online: false, last_seen_at: null } },
      { ok: false, error: new ApiError(404, 'NO_READING', '') },
    );
    expect(noReading).toContain('Chưa từng kết nối');
    expect(noReading).toContain('<p class="muted">Nút chưa có bản ghi nào.</p>');

    const broken = render(
      { ok: false, error: new ApiError(403, 'FORBIDDEN', '') },
      { ok: false, error: new ApiError(500, 'INTERNAL_ERROR', 'lỗi máy chủ') },
    );
    expect(broken).toContain('Chưa rõ');
    expect(broken).toContain('<p class="error">lỗi máy chủ</p>');
  });
});
