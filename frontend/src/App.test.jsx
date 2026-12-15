import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App, { applyTheme, Labels, pageFromHash, PAGES } from './App.jsx';
import { config } from './config.js';
import { createMockApi } from './api/mock.js';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

describe('Theme trước khi React tải', () => {
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  const bootstrap = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  it.each([
    ['dark', false, 'dark'], ['light', true, 'light'],
    [null, true, 'dark'], ['invalid', false, 'light'],
  ])('ưu tiên lựa chọn %s trước theme hệ thống %s', (saved, prefersDark, expected) => {
    const root = { dataset: {}, style: {} };
    runInNewContext(bootstrap, {
      document: { documentElement: root },
      localStorage: { getItem: () => saved },
      window: { matchMedia: () => ({ matches: prefersDark }) },
    });
    expect(root.dataset.theme).toBe(expected);
    expect(root.style.colorScheme).toBe(expected);
    expect(html.indexOf('<script>')).toBeLessThan(html.indexOf('<body>'));
  });
  it('vẫn tải được khi localStorage bị chặn', () => {
    const root = { dataset: {}, style: {} };
    runInNewContext(bootstrap, {
      document: { documentElement: root },
      localStorage: { getItem: () => { throw new Error('Blocked'); } },
      window: { matchMedia: () => ({ matches: true }) },
    });
    expect(root.dataset.theme).toBe('dark');
  });
});

describe('Application layout', () => {
  beforeEach(() => {
    vi.stubGlobal('window', { location: { hash: '#overview' } });
    vi.stubGlobal('document', { documentElement: { dataset: { theme: 'light' }, style: {} } });
    vi.stubGlobal('localStorage', { setItem: vi.fn() });
  });
  afterEach(() => vi.unstubAllGlobals());

  it.each(PAGES.map((page) => [page.id, page.name]))('mở được route %s và đánh dấu menu', (id, name) => {
    window.location.hash = `#${id}`;
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain(`<h1>${id === 'overview' ? 'Overview' : name}</h1>`);
    expect(html).toContain(`aria-current="page" aria-label="${name}"`);
    expect(html).toContain('Điều hướng chính');
    expect(html).toContain('Làm mới trang và kiểm tra Backend');
    expect(html).toContain('Bật Dark Mode');
  });

  it('không báo Backend online dựa trên chế độ hoặc trạng thái node', () => {
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain(config.useMock ? 'Backend: không kiểm tra (fixture)' : 'Backend: đang kiểm tra…');
    expect(html).not.toContain('Backend: đã kết nối');
    expect(html).toContain('Last updated (Backend)');
  });

  it('khôi phục theme tối trước render', () => {
    document.documentElement.dataset.theme = 'dark';
    expect(renderToStaticMarkup(<App />)).toContain('Bật Light Mode');
  });

  it('áp dụng theme tức thì và lưu lựa chọn', () => {
    applyTheme('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(document.documentElement.style.colorScheme).toBe('dark');
    expect(localStorage.setItem).toHaveBeenCalledWith('iaq-theme', 'dark');
    localStorage.setItem.mockImplementation(() => { throw new Error('Blocked'); });
    expect(() => applyTheme('light')).not.toThrow();
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('route lạ về Dashboard, hỗ trợ hash có dấu /', () => {
    expect(pageFromHash('#missing')).toBe('overview');
    expect(pageFromHash('')).toBe('overview');
    expect(pageFromHash('#/events')).toBe('events');
    expect(pageFromHash('#devices/dynamic-node')).toBe('devices');
  });

  it('deep link thiết bị giữ menu Devices active và node ID trong breadcrumb', () => {
    window.location.hash = '#devices/device_test-42';
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain('Device Detail · device_test-42');
    expect(html).toContain('aria-current="page" aria-label="Devices"');
    expect(html).toContain('class="device-route-id"');
  });

  it('Labels có trạng thái chờ, không giả vờ có dữ liệu', () => {
    const html = renderToStaticMarkup(<Labels api={createMockApi()} homeId="H01" />);
    expect(html).toContain('Đang tải nhãn');
    expect(html).toContain('chỉ để xem. Kết nối Backend thật để tạo/sửa.');
  });
});
