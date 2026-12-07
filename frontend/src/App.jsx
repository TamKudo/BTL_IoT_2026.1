import { useMemo, useState } from 'react';
import { createApi } from './api/client.js';
import { MOCK_REPORT_SCOPE } from './api/mock.js';
import { Events } from './components/Events.jsx';
import { History } from './components/History.jsx';
import { Overview } from './components/Overview.jsx';
import { WeeklyReport } from './components/WeeklyReport.jsx';
import { config } from './config.js';

const TABS = [
  { id: 'overview', name: 'Tổng quan' },
  { id: 'history', name: 'Lịch sử' },
  { id: 'events', name: 'Sự kiện' },
  { id: 'report', name: 'Báo cáo tuần' },
];

export default function App() {
  const api = useMemo(() => createApi(config), []);
  const [tab, setTab] = useState('overview');
  const mock = api.mode === 'mock';

  return (
    <div className="app">
      <header>
        <h1>Giám sát nguồn phát thải trong nhà</h1>
        <span className={mock ? 'badge warn' : 'badge ok'}>
          {mock ? 'Dữ liệu mẫu (fixture)' : `Backend ${config.baseUrl}`}
        </span>
      </header>
      <nav>
        {TABS.map((t) => (
          <button key={t.id} className={t.id === tab ? 'active' : ''} onClick={() => setTab(t.id)}>
            {t.name}
          </button>
        ))}
      </nav>
      <main>
        {tab === 'overview' ? (
          <Overview api={api} homeId={config.homeId} pollMs={config.pollMs} />
        ) : tab === 'history' ? (
          <History api={api} homeId={config.homeId} />
        ) : tab === 'events' ? (
          // Fixture có sự kiện cũ, nên chế độ mẫu mở sẵn khoảng "Tất cả".
          <Events api={api} homeId={config.homeId} defaultRange={mock ? 'all' : '7d'} />
        ) : (
          <WeeklyReport
            api={api}
            homeId={config.homeId}
            defaultWeek={mock ? MOCK_REPORT_SCOPE.weekStart : undefined}
            defaultRoom={mock ? MOCK_REPORT_SCOPE.roomId : ''}
          />
        )}
      </main>
      <footer className="muted">Số liệu chỉ để tham khảo, không dùng làm cảnh báo sức khỏe.</footer>
    </div>
  );
}
