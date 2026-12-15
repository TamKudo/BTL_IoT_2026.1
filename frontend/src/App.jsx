import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, Bell, ChevronLeft, FileChartColumn, History as HistoryIcon, LayoutDashboard,
  Menu, Monitor, Moon, RefreshCw, Settings, Sun, Tags, Wind, X } from 'lucide-react';
import { createApi } from './api/client.js';
import { MOCK_REPORT_SCOPE } from './api/mock.js';
import { Events } from './components/Events.jsx';
import { History } from './components/History.jsx';
import { Overview } from './components/Overview.jsx';
import { Devices } from './components/Devices.jsx';
import { WeeklyReport } from './components/WeeklyReport.jsx';
import { Labels } from './components/Labels.jsx';
import { config } from './config.js';
import { formatVnTime } from './lib/format.js';
import { usePolling } from './lib/usePolling.js';
import { nodeIdFromHash } from './lib/devices.js';

export const PAGES = [
  { id: 'overview', name: 'Tổng quan', icon: LayoutDashboard, description: 'Chất lượng không khí và cảnh báo trong nhà.' },
  { id: 'devices', name: 'Thiết bị', icon: Monitor, description: 'Kết nối, cảm biến và số đo của từng thiết bị.' },
  { id: 'history', name: 'Lịch sử', icon: HistoryIcon, description: 'Theo dõi diễn biến số đo theo thời gian.' },
  { id: 'events', name: 'Sự kiện', icon: Activity, description: 'Sự kiện phát thải, dự đoán và xác nhận.' },
  { id: 'report', name: 'Báo cáo tuần', icon: FileChartColumn, description: 'Thống kê theo nguồn và độ phủ dữ liệu.' },
  { id: 'labels', name: 'Nhãn hoạt động', icon: Tags, description: 'Các phiên hoạt động do người dùng ghi nhận.' },
  { id: 'settings', name: 'Cài đặt', icon: Settings, description: 'Giao diện và thông tin kết nối của ứng dụng.' },
];

export function pageFromHash(hash) {
  if (nodeIdFromHash(hash)) return 'devices';
  const id = hash.replace(/^#\/?/, '');
  return PAGES.some((p) => p.id === id) ? id : 'overview';
}

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  try { localStorage.setItem('iaq-theme', theme); } catch { /* Storage có thể bị chặn. */ }
}

export { Labels } from './components/Labels.jsx';

export default function App() {
  const [revision, setRevision] = useState(0);
  // Đổi client khi refresh để effect tải lại mà vẫn giữ bộ lọc của trang.
  const api = useMemo(() => createApi(config), [revision]);
  const [tab, setTab] = useState(() => pageFromHash(window.location.hash));
  const [deviceId, setDeviceId] = useState(() => nodeIdFromHash(window.location.hash));
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [notifications, setNotifications] = useState(false);
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || 'light');
  const mock = api.mode === 'mock';
  const page = PAGES.find((p) => p.id === tab);
  const checkHealth = useCallback(async ({ signal }) => {
    if (mock) return null;
    const result = await api.health({ signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]) });
    if (result?.ok !== true) throw new Error('Backend chưa sẵn sàng');
    return result;
  }, [api, mock]);
  const health = usePolling(checkHealth, 15000);
  const connected = !mock && !health.loading && !health.error && health.data?.ok === true;
  const backendText = mock ? 'Backend: không kiểm tra (dữ liệu mẫu)' : health.loading ? 'Backend: đang kiểm tra…'
    : connected ? 'Backend: đã kết nối' : 'Backend: mất kết nối';

  useEffect(() => {
    const onHash = () => {
      setTab(pageFromHash(window.location.hash));
      setDeviceId(nodeIdFromHash(window.location.hash));
      setMobileOpen(false);
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(() => {
    const onEscape = (event) => {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]')) {
        setMobileOpen(false);
        setNotifications(false);
        if (mobileOpen) document.getElementById('navigation-toggle')?.focus();
      }
    };
    window.addEventListener('keydown', onEscape);
    return () => window.removeEventListener('keydown', onEscape);
  }, [mobileOpen]);
  useEffect(() => {
    if (!mobileOpen) return;
    const sidebar = document.getElementById('application-sidebar');
    const media = window.matchMedia('(max-width: 760px)');
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    sidebar.querySelector('[aria-current="page"]')?.focus();
    const onResize = () => { if (!media.matches) setMobileOpen(false); };
    const onTab = (event) => {
      if (event.key !== 'Tab') return;
      const items = [...sidebar.querySelectorAll('a, button')].filter((item) => item.getClientRects().length);
      const first = items[0];
      const last = items.at(-1);
      if ((event.shiftKey && document.activeElement === first) || (!event.shiftKey && document.activeElement === last)) {
        event.preventDefault();
        (event.shiftKey ? last : first)?.focus();
      }
    };
    media.addEventListener('change', onResize);
    sidebar.addEventListener('keydown', onTab);
    return () => {
      document.body.style.overflow = previousOverflow;
      media.removeEventListener('change', onResize);
      sidebar.removeEventListener('keydown', onTab);
      if (media.matches) document.getElementById('navigation-toggle')?.focus();
    };
  }, [mobileOpen]);

  function navigate(id) {
    window.location.hash = id;
    setTab(id);
    setDeviceId(null);
    setMobileOpen(false);
    setNotifications(false);
  }
  function toggleTheme() {
    const next = theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    setTheme(next);
  }

  return (
    <div className={`app-shell ${collapsed ? 'is-collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}>
      <a className="skip-link" href="#main-content" onClick={(event) => {
        event.preventDefault();
        document.getElementById('main-content')?.focus();
      }}>Bỏ qua điều hướng</a>
      {mobileOpen && <button className="sidebar-backdrop" aria-label="Đóng menu" onClick={() => setMobileOpen(false)} />}
      <aside className="sidebar" id="application-sidebar" aria-label="Thanh điều hướng">
        <button className="icon-button mobile-menu drawer-close" aria-label="Đóng menu điều hướng" onClick={() => {
          setMobileOpen(false); document.getElementById('navigation-toggle')?.focus();
        }}><X size={20} /></button>
        <a className="brand" href="#overview" title="Giám sát chất lượng không khí trong nhà" onClick={() => navigate('overview')}>
          <span className="brand-mark"><Wind aria-hidden="true" /></span>
          <span className="sidebar-label"><strong>Chất lượng không khí</strong><small>trong nhà</small></span>
        </a>
        <span className="nav-caption sidebar-label">ĐIỀU HƯỚNG</span>
        <nav className="sidebar-nav" aria-label="Điều hướng chính">
          {PAGES.map(({ id, name, icon: Icon }) => (
            <a key={id} href={`#${id}`} className={`nav-item ${id === tab ? 'active' : ''}`}
              aria-current={id === tab ? 'page' : undefined} aria-label={name} title={name} onClick={() => navigate(id)}>
              <Icon size={20} aria-hidden="true" /><span className="sidebar-label">{name}</span>
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="badge unknown sidebar-label">{mock ? 'Dữ liệu mẫu' : `Hộ ${config.homeId}`}</span>
          <button className="collapse-toggle" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed}
            aria-controls="application-sidebar" aria-label={collapsed ? 'Mở rộng thanh điều hướng' : 'Thu gọn thanh điều hướng'}>
            <ChevronLeft size={18} aria-hidden="true" /><span className="sidebar-label">Thu gọn</span>
          </button>
        </div>
      </aside>
      <div className="app-workspace" inert={mobileOpen}>
        <header className="app-header">
          <div className="header-location">
            <button id="navigation-toggle" className="icon-button mobile-menu" aria-label={mobileOpen ? 'Đóng menu' : 'Mở menu'}
              aria-controls="application-sidebar" aria-expanded={mobileOpen} onClick={() => setMobileOpen(!mobileOpen)}>
              {mobileOpen ? <X size={20} /> : <Menu size={20} />}
            </button>
            <span className="breadcrumb">Không gian làm việc <span aria-hidden="true">/</span> <strong>{page.name}</strong>
              {deviceId && <span className="device-route-id"> / {deviceId}</span>}
            </span>
          </div>
          <div className="header-actions">
            <div className="connection-info" aria-live="polite">
              <span className={`badge ${mock ? 'warn' : connected ? 'ok' : health.loading ? 'unknown' : 'off'}`}>{backendText}</span>
              <small className="muted" title="Thời điểm kiểm tra Backend thành công gần nhất, không phải giờ đo của nút đo">
                Backend cập nhật lần cuối: {mock ? '—' : health.updatedAt ? formatVnTime(health.updatedAt.toISOString(), { seconds: true, date: false }) : '—'}
              </small>
            </div>
            <button className="icon-button" title="Làm mới trang và kiểm tra Backend" aria-label="Làm mới trang và kiểm tra Backend"
              onClick={() => setRevision((value) => value + 1)}><RefreshCw size={19} /></button>
            <div className="notification-control">
              <button className="icon-button" title="Thông báo" aria-label="Thông báo" aria-expanded={notifications}
                aria-controls="notification-panel" onClick={() => setNotifications(!notifications)}><Bell size={19} /></button>
              {notifications && <section id="notification-panel" className="notification-panel" aria-label="Thông báo">
                <h2>Thông báo & cảnh báo</h2><p>Cảnh báo cảm biến và sự kiện được cập nhật tại trang Tổng quan.</p>
                <button onClick={() => navigate('overview')}>Mở trang Tổng quan</button>
              </section>}
            </div>
            <button className="icon-button" title={theme === 'dark' ? 'Bật giao diện sáng' : 'Bật giao diện tối'}
              aria-label={theme === 'dark' ? 'Bật giao diện sáng' : 'Bật giao diện tối'} aria-pressed={theme === 'dark'} onClick={toggleTheme}>
              {theme === 'dark' ? <Sun size={19} /> : <Moon size={19} />}
            </button>
          </div>
        </header>
        <main id="main-content" className="main-content" tabIndex={-1}>
          {tab !== 'overview' && <div className="page-heading"><p className="eyebrow">GIÁM SÁT CHẤT LƯỢNG KHÔNG KHÍ TRONG NHÀ</p><h1>{page.name}</h1><p className="muted">{page.description}</p></div>}
          <div className="page-content">
            {tab === 'overview' && <Overview api={api} homeId={config.homeId} pollMs={config.pollMs}
              backend={{ text: backendText, tone: mock ? 'warn' : connected ? 'ok' : health.loading ? 'unknown' : 'off' }} onRefreshBackend={health.refresh} />}
            {tab === 'devices' && <Devices api={api} homeId={config.homeId} pollMs={config.pollMs} nodeId={deviceId} />}
            {tab === 'history' && <History api={api} homeId={config.homeId} />}
            {tab === 'events' && <Events api={api} homeId={config.homeId} defaultRange={mock ? 'all' : '7d'} />}
            {tab === 'report' && <WeeklyReport api={api} homeId={config.homeId}
              defaultWeek={mock ? MOCK_REPORT_SCOPE.weekStart : undefined} defaultRoom={mock ? MOCK_REPORT_SCOPE.roomId : ''} />}
            {tab === 'labels' && <Labels api={api} homeId={config.homeId} />}
            {tab === 'settings' && <section className="card">
              <h2>Cấu hình ứng dụng</h2>
              <p>Giao diện: <button onClick={toggleTheme}>{theme === 'dark' ? 'Tối' : 'Sáng'} · Chuyển đổi</button></p>
              <p>Chế độ dữ liệu: {mock ? 'Dữ liệu mẫu' : 'API Backend'}</p>
              <p>Backend: {config.baseUrl}</p><p>Hộ: {config.homeId} · Chu kỳ cập nhật tổng quan: {config.pollMs / 1000} giây</p>
              <p className="muted">Thông tin kết nối chỉ để xem. Thay đổi cấu hình triển khai theo hướng dẫn chạy ứng dụng.</p>
            </section>}
          </div>
          <footer className="muted">Số liệu chỉ để tham khảo, không dùng làm cảnh báo sức khỏe.</footer>
        </main>
      </div>
    </div>
  );
}
