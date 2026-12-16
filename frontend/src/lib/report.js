// Logic thuần cho tab Báo cáo tuần (D5), theo mục 2.4 của docs/Data_API_Contract.md.
import { EMPTY, addDays, formatNumber, vnWeekStart } from './format.js';

// Dưới mức này backend không sinh khuyến nghị (MIN_COVERAGE_FOR_RECOMMENDATIONS).
export const MIN_COVERAGE_FOR_RECOMMENDATIONS = 0.7;

// Báo cáo MVP tính cho tuần đã kết thúc, nên mặc định mở tuần trước.
export function lastFinishedWeek(now = new Date()) {
  return addDays(vnWeekStart(now), -7);
}

export function shiftWeek(weekStart, weeks) {
  return addDays(weekStart, 7 * weeks);
}

function dayMonth(ymd) {
  const [, m, d] = ymd.split('-');
  return `${d}/${m}`;
}

// "23/11 – 29/11/2026": week_end trong contract là thứ Hai kế tiếp (loại trừ), nên hiển thị lùi 1 ngày.
export function weekLabel(weekStart) {
  const last = addDays(weekStart, 6);
  return `${dayMonth(weekStart)} – ${dayMonth(last)}/${last.slice(0, 4)}`;
}

// room_id rỗng là báo cáo cả hộ: không gửi tham số room_id.
export function reportFilters({ homeId, weekStart, roomId }) {
  const filters = { home_id: homeId, week_start: weekStart };
  if (roomId) filters.room_id = roomId;
  return filters;
}

export function summarize(report) {
  // Contract v1 chỉ có by_source. Backend đã phân bổ phần chồng lấn vào mixed;
  // cộng các dòng trong cùng báo cáo không đếm đôi thời lượng/PM2.5 đó.
  const total = report.by_source.reduce((sum, row) => ({
    eventCount: sum.eventCount + row.event_count,
    durationS: sum.durationS + row.duration_s,
    pm25Total: sum.pm25Total + row.pm25_integral_ug_min_m3,
  }), { eventCount: 0, durationS: 0, pm25Total: 0 });
  return {
    eventCount: report.total_event_count ?? total.eventCount,
    durationS: report.total_duration_s ?? total.durationS,
    pm25Total: report.total_pm25_integral_ug_min_m3 ?? total.pm25Total,
  };
}

// Giữ thứ tự backend trả (giảm dần theo PM2.5 tích lũy) và thêm tỷ trọng cho thanh ngang.
export function sourceRows(report) {
  const { pm25Total } = summarize(report);
  return report.by_source.map((r) => ({
    ...r,
    share: pm25Total > 0 ? r.pm25_integral_ug_min_m3 / pm25Total : null,
  }));
}

export function formatIntegral(value) {
  const text = formatNumber(value, 1);
  return text === EMPTY ? text : `${text} µg·phút/m³`;
}

export function formatShare(share) {
  return share === null ? EMPTY : `${Math.round(share * 100)}%`;
}

// Vì sao có hoặc không có khuyến nghị, để người xem không tưởng là lỗi.
export function recommendationState(report) {
  if (report.recommendations.length > 0) return { kind: 'list', items: report.recommendations };
  if (report.coverage_ratio !== null && report.coverage_ratio < MIN_COVERAGE_FOR_RECOMMENDATIONS) {
    return {
      kind: 'note',
      text: `Dữ liệu chỉ phủ ${Math.round(report.coverage_ratio * 100)}% thời gian dự kiến (cần từ 70%), nên chưa đưa khuyến nghị.`,
    };
  }
  return { kind: 'note', text: 'Chưa có khuyến nghị cho tuần này.' };
}

export function coverageText(ratio) {
  return ratio === null ? 'Chưa có lịch thu' : `${Math.round(ratio * 100)}%`;
}
