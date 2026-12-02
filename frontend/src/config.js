// Cấu hình đọc từ frontend/.env.local (không commit). Thiếu token thì tự chạy chế độ mock.
const env = import.meta.env;
const token = env.VITE_API_TOKEN ?? '';

export const config = {
  baseUrl: env.VITE_API_BASE_URL || 'http://127.0.0.1:8000',
  token,
  homeId: env.VITE_HOME_ID || 'H01',
  useMock: env.VITE_USE_MOCK === 'true' || token === '',
  pollMs: Number(env.VITE_POLL_MS) || 5000,
};
