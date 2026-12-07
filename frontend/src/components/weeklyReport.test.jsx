import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import rest from '../../../contracts/fixtures/rest_api.json';
import { ApiError } from '../api/errors.js';
import { createMockApi } from '../api/mock.js';
import { ReportView, WeeklyReport, loadWeeklyReport } from './WeeklyReport.jsx';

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
  it('render lần đầu có điều hướng tuần và chọn phạm vi', () => {
    const html = renderToStaticMarkup(<WeeklyReport api={createMockApi()} homeId="H01" defaultWeek="2026-11-23" defaultRoom="R01" />);
    expect(html).toContain('23/11 – 29/11/2026');
    expect(html).toContain('Cả nhà');
    expect(html).toContain('Đang tải…');
  });
});
