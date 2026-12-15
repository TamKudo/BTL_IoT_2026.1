import { MEASUREMENTS } from './format.js';
import { msToVnLocal, vnLocalToMs } from './history.js';

export function defaultHistoryDraft(homeId, now = Date.now()) {
  return { home_id: homeId, room_id: '', node_id: '', from: msToVnLocal(now - 36e5),
    to: msToVnLocal(now), limit: 100, measurements: MEASUREMENTS.map((m) => m.key) };
}

export function historyQuery(draft) {
  const from = vnLocalToMs(draft.from);
  const to = vnLocalToMs(draft.to);
  if (from === null || to === null || !Number.isFinite(from) || !Number.isFinite(to)
    || msToVnLocal(from) !== draft.from || msToVnLocal(to) !== draft.to || from >= to) {
    throw new Error('Chọn thời gian Việt Nam hợp lệ, mốc bắt đầu phải trước mốc kết thúc.');
  }
  if (![25, 50, 100, 250, 500].includes(draft.limit)) throw new Error('Chọn số bản ghi mỗi trang hợp lệ.');
  if (!draft.measurements.some((key) => MEASUREMENTS.some((m) => m.key === key))) {
    throw new Error('Chọn ít nhất một thông số.');
  }
  const query = { home_id: draft.home_id, from: new Date(from).toISOString(), to: new Date(to).toISOString(), limit: draft.limit };
  if (draft.room_id) query.room_id = draft.room_id;
  if (draft.node_id) query.node_id = draft.node_id;
  return query;
}

export function readingPageFrame(readings, query) {
  const times = readings.map((r) => Date.parse(r.timestamp)).filter(Number.isFinite);
  const fromMs = times.length ? Math.min(...times) : Date.parse(query.from);
  const toMs = times.length ? Math.max(fromMs + 1, Math.min(Date.parse(query.to), Math.max(...times) + 1000)) : Date.parse(query.to);
  return { fromMs, toMs, from: new Date(fromMs).toISOString(), to: new Date(toMs).toISOString() };
}

export function labelPageFilters(readings, query) {
  const frame = readingPageFrame(readings, query);
  const filters = { home_id: query.home_id, from: frame.from, to: frame.to, limit: 100 };
  if (query.room_id) filters.room_id = query.room_id;
  return filters;
}

export function readingLabels(reading, labels) {
  const timestamp = Date.parse(reading.timestamp);
  return labels.filter((label) => label.state !== 'cancelled' && label.home_id === reading.home_id
    && label.room_id === reading.room_id && Date.parse(label.start_at) <= timestamp
    && (label.end_at === null || timestamp < Date.parse(label.end_at)));
}

export function groupHistoryReadings(readings) {
  const groups = new Map();
  for (const row of readings) {
    const key = JSON.stringify([row.home_id, row.room_id, row.node_id]);
    if (!groups.has(key)) groups.set(key, { key, home: row.home_id, room: row.room_id, node: row.node_id, readings: [] });
    groups.get(key).readings.push(row);
  }
  return [...groups.values()];
}

export function nextHistoryPage(page, nextCursor) {
  if (!nextCursor) return page;
  return { ...page, cursors: [...page.cursors.slice(0, page.index + 1), nextCursor], index: page.index + 1 };
}
