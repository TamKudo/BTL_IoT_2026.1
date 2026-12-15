import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  timeout: 45000,
  workers: 1,
  retries: 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: { browserName: 'chromium', trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  webServer: [
    { command: '..\\.venv\\Scripts\\python.exe e2e/backend_server.py', url: 'http://127.0.0.1:8012/health', timeout: 30000 },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5181 --strictPort --bypass-lock', url: 'http://127.0.0.1:5181',
      env: { VITE_USE_MOCK: 'true', VITE_API_TOKEN: '', VITE_HOME_ID: 'H01' } },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5182 --strictPort --bypass-lock', url: 'http://127.0.0.1:5182',
      env: { VITE_USE_MOCK: 'false', VITE_API_TOKEN: 'browser-test-only', VITE_API_BASE_URL: 'http://127.0.0.1:8012', VITE_HOME_ID: 'H01' } },
  ],
});
