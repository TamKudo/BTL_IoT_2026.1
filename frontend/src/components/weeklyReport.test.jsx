import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import { vnWeekStart } from '../lib/format.js';
import { ReportView, RoomReports, SourceChart, WeeklyReport, loadWeeklyReport } from './WeeklyReport.jsx';

describe('loadWeeklyReport', () => {
  it('đọc báo cáo phòng R01 trong fixture', async () => {
    const data = await loadWeeklyReport(createMockApi(), { home_id: 'H01', week_start: '2026-11-23', room_id: 'R01' });
    expect(data.missing).toBe(false);
    expect(data.report.week_end).toBe('2026-11-30');
  });

  it('NO_REPORT là tuần chưa có báo cáo, không phải lỗi', async () => {
    const data = await loadWeeklyReport(createMockApi(), { home_id: 'H01', week_start: '2026-11-30' });
    expect(data).toEqual({ report: null, missing: true });
  });

  it('lỗi khác thì ném ra để hiện thông báo', async () => {
    const api = { getWeeklyReport: async () => Promise.reject(new ApiError(0, 'NETWORK_ERROR', 'x')) };
    await expect(loadWeeklyReport(api, {})).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
  });

  it('fixture không trả báo cáo hộ khác', async () => {
    expect(await loadWeeklyReport(createMockApi(), { home_id: 'other', week_start: '2026-11-23', room_id: 'R01' }))
      .toEqual({ report: null, missing: true });
  });
});

describe('ReportView', () => {
  it('hiện ô tổng hợp, bảng nguồn và lý do chưa có khuyến nghị (fixture)', () => {
    const html = renderToStaticMarkup(<ReportView report={rest.weekly_report} />);
    expect(html).toContain('Phòng R01 · tuần 23/11 – 29/11/2026');
    expect(html).toContain('80%');
    expect(html).toContain('Không xác định');
    expect(html).toContain('54,0 µg·phút/m³');
    expect(html).toContain('width:100%');
    expect(html).toContain('Chưa có khuyến nghị cho tuần này.');
  });

  it('báo cáo cả hộ có khuyến nghị và không có sự kiện', () => {
    const html = renderToStaticMarkup(
      <ReportView report={{ ...rest.weekly_report, room_id: null, by_source: [], unclassified_duration_s: 0, recommendations: ['Mở cửa sổ khi nấu.'] }} />,
    );
    expect(html).toContain('Cả nhà · tuần');
    expect(html).toContain('<li>Mở cửa sổ khi nấu.</li>');
    expect(html).toContain('Tuần này không có sự kiện nào.');
  });
});

describe('WeeklyReport', () => {
  it('mặc định mở tuần hiện tại và ghi rõ số liệu tạm tính', () => {
    const html = renderToStaticMarkup(<WeeklyReport api={createMockApi()} homeId="H01" />);
    expect(html).toContain(`value="${vnWeekStart()}"`);
    expect(html).toContain('Tuần đang diễn ra');
    expect(html).toContain('Số liệu tạm tính, tự tải lại mỗi 15 giây.');
  });
  it('không giả lập PM2.5 trung bình hoặc tự suy ra totals thiếu', () => {
    const html = renderToStaticMarkup(<ReportView report={{ ...rest.weekly_report, total_event_count: undefined }} />);
    expect(html).toContain('Backend chưa gửi totals');
    expect(html).toContain('không phải PM2.5 trung bình');
  });
  it('chart hiển thị đúng metric được chọn từ từng dòng Backend', () => {
    const html = renderToStaticMarkup(<SourceChart report={rest.weekly_report} metric="pm25_integral_ug_min_m3" />);
    expect(html).toContain('54,0 µg·phút/m³');
    expect(html).toContain('width:100%');
  });
  it('thống kê phòng chờ người dùng tải, không request khi chưa bật', () => {
    const html = renderToStaticMarkup(<RoomReports api={{}} homeId="H01" weekStart="2026-11-23" rooms={['R01']} refreshVersion={0} />);
    expect(html).toContain('Tải báo cáo các phòng');
    expect(html).not.toContain('Đang tải thống kê phòng');
  });
  it('render lần đầu có điều hướng tuần và chọn phạm vi', () => {
    const html = renderToStaticMarkup(<WeeklyReport api={createMockApi()} homeId="H01" defaultWeek="2026-11-23" defaultRoom="R01" />);
    expect(html).toContain('23/11 – 29/11/2026');
    expect(html).toContain('Cả nhà');
    expect(html).toContain('Đang tải…');
  });
});
