import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { Labels } from './Labels.jsx';
import { LabelEditor } from './LabelEditor.jsx';

describe('Label management rendering', () => {
  it('fixture is visibly read only and does not offer fake writes', () => {
    const html = renderToStaticMarkup(<Labels api={{ mode: 'mock' }} homeId="H01" />);
    expect(html).toContain('<button disabled="">Tạo nhãn</button>');
    expect(html).toContain('Dữ liệu mẫu');
    expect(html).toContain('Đang tải nhãn');
    expect(html).toContain('Phân trang nhãn');
  });
  it('real API enables create, filters only server-supported fields', () => {
    const html = renderToStaticMarkup(<Labels api={{ mode: 'api' }} homeId="H01" />);
    expect(html).toContain('<button>Tạo nhãn</button>');
    for (const text of ['Hộ', 'Phòng', 'Từ (VN)', 'Đến (VN)', 'Áp dụng bộ lọc']) expect(html).toContain(text);
    expect(html).not.toContain('type="search"');
  });
  it('create requires a review step and has no state/end input', () => {
    const html = renderToStaticMarkup(<LabelEditor api={{}} homeId="H01" nodes={[]} />);
    expect(html).toContain('Xem lại trước khi lưu');
    expect(html).toContain('Bắt đầu (giờ VN)');
    expect(html).toContain('Số người');
    expect(html).not.toContain('Kết thúc (giờ VN)');
    expect(html).not.toContain('Xác nhận lưu');
  });
  it('completed label cannot be reopened and Home/Room cannot be edited', () => {
    const html = renderToStaticMarkup(<LabelEditor api={{}} homeId="H01" nodes={[]} original={rest.label_patch_response} />);
    expect(html).toContain('Kết thúc (giờ VN)');
    expect(html).toContain('value="completed"');
    expect(html).not.toContain('value="active"');
    expect(html).toContain('<select disabled="">');
  });
});
