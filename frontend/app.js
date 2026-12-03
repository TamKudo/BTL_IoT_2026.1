const $ = (id) => document.getElementById(id);
const demoRows = [
  { timestamp: '2026-12-01T15:01:44.755Z', co2: 691, temperature: 25.84, humidity: 79.95 },
  { timestamp: '2026-12-01T15:01:40.754Z', co2: 691, temperature: 25.82, humidity: 79.96 },
  { timestamp: '2026-12-01T15:01:35.755Z', co2: 690, temperature: 25.84, humidity: 79.96 },
];
let currentMode = 'demo';
let polling;
let apiUrl = '';
let apiToken = '';
let refreshing = false;

function number(value, decimals = 0) {
  return value == null ? '—' : new Intl.NumberFormat('vi-VN', { maximumFractionDigits: decimals, minimumFractionDigits: decimals }).format(value);
}
function localTime(value) {
  if (!value) return '—';
  return new Intl.DateTimeFormat('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date(value));
}
function dateTime(value) {
  if (!value) return 'Chưa có dữ liệu';
  return new Intl.DateTimeFormat('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date(value));
}
function co2Label(value) {
  if (value == null) return ['Chưa có số đo CO₂', 'Đang chờ dữ liệu từ SCD40.'];
  if (value >= 1500) return ['CO₂ đang ở mức cao', 'Hãy cân nhắc tăng thông gió trong phòng.'];
  if (value >= 1000) return ['CO₂ đang tăng', 'Theo dõi thêm và mở thông gió khi cần.'];
  return ['Không khí đang được theo dõi', 'Chỉ số CO₂ gần nhất từ cảm biến SCD40.'];
}
function renderChart(rows) {
  const values = [...rows].reverse().filter((row) => row.co2 != null);
  const chart = $('chart');
  if (!values.length) { chart.textContent = 'Chưa có dữ liệu để vẽ biểu đồ'; return; }
  const nums = values.map((row) => row.co2);
  const min = Math.max(0, Math.min(...nums) - 80);
  const max = Math.max(...nums) + 80;
  const points = values.map((row, i) => {
    const x = values.length === 1 ? 50 : 5 + i * 90 / (values.length - 1);
    const y = 90 - (row.co2 - min) / (max - min) * 75;
    return [x, y];
  });
  const line = points.map(([x, y]) => `${x},${y}`).join(' ');
  const area = `5,100 ${line} 95,100`;
  chart.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="area-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#52c5a5" stop-opacity=".32"/><stop offset="1" stop-color="#52c5a5" stop-opacity="0"/></linearGradient></defs><polygon points="${area}" fill="url(#area-fill)"/><polyline points="${line}" fill="none" stroke="#24a789" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>${points.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="1.4" fill="#179f81" stroke="white" stroke-width=".5" vector-effect="non-scaling-stroke"/>`).join('')}</svg>`;
  chart.setAttribute('aria-label', `Biểu đồ CO₂ từ ${Math.min(...nums)} đến ${Math.max(...nums)} ppm`);
}
function renderTrend(id, rows, field, color) {
  const samples = [...rows].reverse().filter((row) => row[field] != null);
  const target = $(id);
  if (samples.length < 2) { target.textContent = 'Đang chờ thêm mẫu'; return; }
  const values = samples.map((row) => row[field]);
  const low = Math.min(...values);
  const span = Math.max(1, Math.max(...values) - low);
  const points = values.map((value, index) => `${5 + index * 90 / (values.length - 1)},${85 - (value - low) * 70 / span}`).join(' ');
  target.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline points="${points}" fill="none" stroke="${color}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>`;
  target.setAttribute('aria-label', `${field === 'co2' ? 'CO₂' : 'Độ ẩm'}: ${number(values[0], 1)} đến ${number(values.at(-1), 1)}`);
}
function renderLiveTest(latest, rows) {
  const samples = rows.filter((row) => row.scd40_sample_at && row.co2 != null && row.humidity != null);
  const distinct = samples.filter((row, index) => index === 0 || row.scd40_sample_at !== samples[index - 1].scd40_sample_at);
  const current = distinct[0];
  const previous = distinct[1];
  const sampleAt = latest?.scd40_sample_at;
  const age = sampleAt ? Math.max(0, Math.floor((Date.now() - Date.parse(sampleAt)) / 1000)) : null;
  $('sample-freshness').textContent = currentMode !== 'live' ? 'Dữ liệu minh họa' : age == null ? 'Chưa có mẫu SCD40' : age <= 15 ? `Mẫu mới · ${age}s trước` : `Mẫu cũ · ${age}s trước`;
  $('sample-freshness').classList.toggle('stale', currentMode === 'live' && (age == null || age > 15));
  $('sample-time').textContent = `Mẫu SCD40: ${dateTime(sampleAt)}`;
  $('received-time').textContent = `Backend nhận: ${dateTime(latest?.received_at)}`;
  $('sample-count').textContent = `${distinct.length} mẫu SCD40 khác thời điểm`;
  $('co2-change').textContent = current && previous ? `${current.co2 - previous.co2 > 0 ? '+' : ''}${number(current.co2 - previous.co2)} ppm` : '—';
  $('humidity-change').textContent = current && previous ? `${current.humidity - previous.humidity > 0 ? '+' : ''}${number(current.humidity - previous.humidity, 1)} %` : '—';
  renderTrend('co2-trend', distinct, 'co2', '#16a085');
  renderTrend('humidity-trend', distinct, 'humidity', '#4f99dc');
}
function render(data) {
  const { latest, status, rows } = data;
  $('co2-value').textContent = number(latest?.co2);
  $('orb-value').textContent = number(latest?.co2);
  $('temp-value').textContent = number(latest?.temperature, 1);
  $('humid-value').textContent = number(latest?.humidity, 1);
  $('pm25-value').textContent = number(latest?.pm25, 1);
  $('pm10-value').textContent = number(latest?.pm10, 1);
  const dustState = status?.sensor_flags?.pms5003 ?? latest?.sensor_flags?.pms5003;
  const dustCaption = currentMode === 'demo' ? 'Không có mẫu SDS011 trong dữ liệu minh họa'
    : dustState === 'ok' ? `Mẫu lúc ${localTime(latest?.timestamp)}`
      : dustState ? `Cảm biến: ${dustState}` : 'Đang chờ số đo SDS011';
  $('pm25-caption').textContent = dustCaption;
  $('pm10-caption').textContent = dustCaption;
  $('pm25-state').textContent = dustState === 'ok' ? 'SDS011 · OK' : 'SDS011';
  $('pm10-state').textContent = dustState === 'ok' ? 'SDS011 · OK' : 'SDS011';
  const [title, description] = co2Label(latest?.co2);
  $('air-title').textContent = title;
  $('air-description').textContent = description;
  $('last-updated').textContent = currentMode === 'demo' ? 'Dữ liệu minh họa từ lần chạy thử' : `Mẫu cuối: ${dateTime(latest?.timestamp)}`;
  $('co2-caption').textContent = latest?.co2 == null ? 'Chưa có mẫu hợp lệ' : `Mẫu lúc ${localTime(latest?.scd40_sample_at || latest?.timestamp)}`;
  $('room-value').textContent = latest?.room_id || status?.room_id || 'R01';
  $('missing-value').textContent = status?.missing_packets == null ? '—' : number(status.missing_packets);
  $('chart-range').textContent = `${rows.length} mẫu gần nhất`;
  renderChart(rows);
  renderLiveTest(latest, rows);
  const body = $('readings-body');
  body.replaceChildren();
  for (const row of rows.slice(0, 5)) {
    const tr = document.createElement('tr');
    for (const value of [localTime(row.timestamp), `${number(row.co2)} ppm`, `${number(row.pm25, 1)} µg/m³`, `${number(row.pm10, 1)} µg/m³`, `${number(row.temperature, 1)} °C`, `${number(row.humidity, 1)} %`]) {
      const td = document.createElement('td'); td.textContent = value; tr.append(td);
    }
    body.append(tr);
  }
  if (!rows.length) { const tr = document.createElement('tr'); const td = document.createElement('td'); td.colSpan = 6; td.textContent = 'Chưa có mẫu đo.'; tr.append(td); body.append(tr); }
  const live = currentMode === 'live';
  $('mode-badge').textContent = live ? '● Kết nối backend' : '● Dữ liệu minh họa';
  $('mode-badge').classList.toggle('live', live);
  $('connection-dot').className = `status-dot ${live ? (status?.online ? '' : 'offline') : 'demo'}`;
  $('connection-title').textContent = live ? (status?.online ? 'Node đang trực tuyến' : 'Node chưa trực tuyến') : 'Chế độ xem thử';
  $('connection-detail').textContent = live ? (status?.online ? `Cập nhật lúc ${localTime(status.last_seen_at)}` : 'Đang xem mẫu cuối đã lưu trong backend.') : 'Kết nối backend để xem dữ liệu thật.';
  $('side-state').textContent = live ? (status?.online ? 'Đang kết nối' : 'Ngoại tuyến') : 'Đang xem dữ liệu mẫu';
}
function demo() {
  currentMode = 'demo'; clearInterval(polling); $('form-message').textContent = '';
  render({ latest: demoRows[0], status: null, rows: demoRows });
}
async function get(path) {
  let response;
  try {
    response = await fetch(`${apiUrl}${path}`, { headers: { Authorization: `Bearer ${apiToken}` }, cache: 'no-store' });
  } catch {
    throw new Error(`Không gọi được backend tại ${apiUrl}. Kiểm tra server đang chạy và mở đúng địa chỉ frontend.`);
  }
  const body = await response.json();
  if (!response.ok) throw new Error(body?.error?.message || `HTTP ${response.status}`);
  return body;
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
  const [latest, status, history] = await Promise.all([
    get('/api/v1/nodes/N01/latest'), get('/api/v1/nodes/N01/status'),
    get('/api/v1/readings?node_id=N01&limit=60'),
  ]);
  render({ latest, status, rows: history.items || [] });
  $('form-message').textContent = '';
  } finally { refreshing = false; }
}
$('connect-form').addEventListener('submit', async (event) => {
  event.preventDefault(); clearInterval(polling);
  apiUrl = $('api-url').value.trim().replace(/\/+$/, '');
  apiToken = $('api-token').value.trim();
  $('connect-button').disabled = true;
  $('form-message').textContent = 'Đang kết nối…';
  try {
    currentMode = 'live';
    await refresh();
    polling = setInterval(() => refresh().catch((error) => { $('form-message').textContent = `Không thể cập nhật: ${error.message}`; }), 2000);
  } catch (error) {
    $('form-message').textContent = `Kết nối thất bại: ${error.message}`;
    $('mode-badge').textContent = '● Chưa kết nối backend';
  } finally { $('connect-button').disabled = false; }
});
$('demo-button').addEventListener('click', demo);
$('api-token').value = 'dev-home-h01'; // Public development token from .env.example; replace for real deployments.
$('clock').textContent = new Intl.DateTimeFormat('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(new Date());
apiUrl = $('api-url').value.trim().replace(/\/+$/, '');
apiToken = $('api-token').value.trim();
currentMode = 'live';
render({ latest: null, status: { online: false }, rows: [] });
refresh().then(() => {
  polling = setInterval(() => refresh().catch((error) => { $('form-message').textContent = `Không thể cập nhật: ${error.message}`; }), 2000);
}).catch((error) => {
  $('mode-badge').textContent = '● Chưa kết nối backend';
  $('form-message').textContent = `Chưa kết nối: ${error.message}`;
});
