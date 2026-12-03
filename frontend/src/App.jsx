import { useMemo, useState } from 'react';
import { createApi } from './api/client.js';
import { History } from './components/History.jsx';
import { Overview } from './components/Overview.jsx';
import { config } from './config.js';

// D2 xong tab Tổng quan, D3 xong tab Lịch sử; các tab còn lại làm ở D4–D5.
const TABS = [
  { id: 'overview', name: 'Tổng quan' },
  { id: 'history', name: 'Lịch sử' },
  { id: 'events', name: 'Sự kiện', stage: 'D4' },
  { id: 'report', name: 'Báo cáo tuần', stage: 'D5' },
];

export default function App() {
  const api = useMemo(() => createApi(config), []);
  const [tab, setTab] = useState('overview');
  const current = TABS.find((t) => t.id === tab);

  return (
    <div className="app">
      <header>
        <h1>Giám sát nguồn phát thải trong nhà</h1>
        <span className={api.mode === 'mock' ? 'badge warn' : 'badge ok'}>
          {api.mode === 'mock' ? 'Dữ liệu mẫu (fixture)' : `Backend ${config.baseUrl}`}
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
        ) : (
          <p className="muted">Màn hình này làm ở chặng {current.stage}.</p>
        )}
      </main>
      <footer className="muted">Số liệu chỉ để tham khảo, không dùng làm cảnh báo sức khỏe.</footer>
    </div>
  );
}
