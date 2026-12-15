# Task 7 — Frontend polish & verification

Ngày kiểm tra: 15/12/2026 (giờ Việt Nam).

## Kết quả thực tế

| Kiểm tra | Kết quả |
|---|---|
| `npm.cmd test` | 282 tests pass, 28 files |
| `npm.cmd run test:e2e` | 24 tests Chromium pass |
| `npm.cmd run build` | Thành công, Vite 8.4.1 |
| `.venv\Scripts\python.exe -m unittest discover -s backend/tests -v` tại repo root | 105 tests pass |
| `.venv\Scripts\python.exe -m unittest discover -s tests -v` tại repo root | 148 tests pass |
| `.venv\Scripts\python.exe contracts/check_fixtures.py` tại repo root | Cả 3 fixture pass |
| `.venv\Scripts\ruff.exe check backend/app backend/tests` tại repo root | Còn 2 lỗi I001 thứ tự import ở Backend |
| `git diff --check` | Pass |

Bundle production: JavaScript 342,30 kB (gzip 103,63 kB), CSS 28,62 kB
(gzip 5,88 kB). Không bổ sung thư viện UI hoặc chart.

## Phạm vi đã kiểm tra trên trình duyệt

- Dashboard, Devices, History, Events, Weekly Reports và Labels ở cả Mock Mode
  và API Mode, cả Light/Dark Mode.
- Năm viewport: 1920×1080, 1366×768, 768×1024, 390×844 và 320×740.
  Ma trận gồm 120 lượt mở trang; kiểm tra tràn ngang toàn trang, kích thước chart,
  trạng thái tải xong, theme và lỗi JavaScript/console ngoài các 404 dự kiến.
- Mobile drawer: mở/đóng, giữ focus trong menu, Escape trả focus, khóa cuộn nền,
  điều hướng đến Devices, deep link chi tiết node và Back.
- Theme giữ sau reload. Unit tests kiểm tra độ tương phản tối thiểu 4,5:1
  cho các cặp màu chữ/nền chính của cả hai theme.
- API Mode: tạo label chỉ POST sau bước xác nhận; có Idempotency-Key; giữ
  `false` và `0`; PATCH chỉ gửi trường đổi cùng revision; có toast thành công.
  Lịch sử đọc được số đo và dựng SVG từ dữ liệu Backend.
- Mở drawer sự kiện, xem timeline ML/LLM, gửi phản hồi xác nhận; báo cáo từng
  phòng có trạng thái chưa có báo cáo riêng.
- Rời Dashboard thì dừng polling của trang; thử lỗi kết nối rồi Refresh phục hồi.
  Unit tests xác minh abort request và dừng phân trang sau khi bị hủy.
- Đã xem trực tiếp ảnh chụp Dashboard/Labels ở desktop/mobile, Light/Dark.
  Kết quả HTML, screenshot và trace nằm trong các thư mục được Git bỏ qua:
  `playwright-report/`, `test-results/`.

## Các chỉnh sửa

- Mobile drawer có nút đóng, quản lý Tab/Shift+Tab, `inert` cho nội dung nền,
  khóa cuộn và trả focus sau khi vùng nền hết `inert`.
- Header mobile giữ các nút thao tác cùng hàng; status có thể xuống dòng.
  Các input/select không đẩy layout vượt màn hình.
- Events/Labels/Weekly Reports cuộn ngang trong bảng, không ép chữ thành từng
  ký tự. Bảng nhận focus bằng bàn phím; Events/Labels có chỉ dẫn cuộn ngang.
- Sửa độ ưu tiên CSS hover để nút primary giữ tương phản. Đồng bộ textarea,
  chiều cao control và màu checkbox theo token thiết kế.
- Truyền AbortSignal từ polling và metadata đến API client; cleanup hủy request
  khi rời trang/đổi client. Giữ chu kỳ polling và cơ chế không chạy chồng lượt.
- TimeChart ghi nhớ miền giá trị, phân đoạn và đường SVG; không dựng lại tất cả
  điểm mỗi lần rê chuột. Test 25.000 mẫu liên tục chỉ tạo một polyline.
- Dashboard giữ đầy đủ điểm đường biểu đồ, giới hạn số marker tooltip khi dày.
  Events chỉ kiểm tra có cột severity một lần mỗi lần render.

## File tạo/sửa riêng trong Task 7

Tất cả đường dẫn dưới đây tương đối với `frontend/`; repo còn các thay đổi
từ Task 1–6 chưa commit, không nên nhầm toàn bộ `git status` là Task 7.

| Nhóm | File |
|---|---|
| Layout/theme | `src/App.jsx`, `src/design-system.css`, `src/designSystem.test.js` |
| Polling/API | `src/lib/poller.js`, `src/lib/poller.test.js`, `src/api/client.js`, `src/api/client.test.js` |
| Node loaders | `src/lib/devices.js`, `src/lib/devices.test.js`, `src/components/DeviceOverview.jsx`, `src/components/Devices.jsx` |
| Dashboard/chart | `src/components/Overview.jsx`, `src/components/overview.css`, `src/components/TimeChart.jsx`, `src/components/history.test.jsx` |
| Các trang khác | `src/components/Events.jsx`, `src/components/History.jsx`, `src/components/HistoryExplorer.jsx`, `src/components/Labels.jsx`, `src/components/WeeklyReport.jsx` |
| Browser tests | `e2e/dashboard.spec.js`, `e2e/backend_server.py`, `playwright.config.js` |
| Cấu hình/tài liệu | `package.json`, `package-lock.json`, `vite.config.js`, `.gitignore`, `README.md`, `FINAL_POLISH_REPORT.md` |

## Công cụ đã cài theo xác nhận của người dùng

- Dev dependency frontend: `@playwright/test` 1.66.0, cùng các dependency
  Playwright; Chromium được tải vào cache công cụ, không đưa vào source control.
- Trong `.venv`: Ruff 0.17.7 và các gói đã khai báo ở `ml/requirements.txt`:
  scikit-learn 1.8.0, numpy 2.4.4, scipy 1.17.1, joblib 1.5.3,
  threadpoolctl 3.6.0. Không thay requirements hoặc nghiệp vụ ML.

## Dữ liệu và giới hạn

- API browser tests dùng FastAPI thật, SQLite `:memory:` và fixture có sẵn;
  không dùng database demo hay `.env` Backend của người dùng. Không sửa source
  Backend, contract, database schema, ngưỡng hoặc logic xác định trạng thái node
  trong Task 7. Các thay đổi Backend từ Task 2/6 được giữ nguyên.
- `N01` (H01/R01) và `N03` (H01/R02, không có số đo) do script có sẵn
  `backend/scripts/seed_fixtures.py:51–52` đăng ký. Browser test gọi script này
  trong bộ nhớ để thử trạng thái bình thường/thiếu dữ liệu. Chúng không chứng minh
  có hai ESP32 thật; N02 là trường hợp khác hộ để thử phân quyền.
- Ruff còn I001 tại `backend/app/api/v1_nodes_readings.py:2` và
  `backend/app/schemas/reading_aggregates.py:2`. Giữ nguyên theo yêu cầu Task 7
  không sửa Backend. Vì vậy chưa thể báo toàn bộ kiểm tra repo đều xanh.
- Đã kiểm tra Chromium; chưa kiểm tra Firefox/Safari, thiết bị di động vật lý,
  telemetry ESP32 trực tiếp hoặc chạy đo bộ nhớ nhiều giờ.
- Chưa commit hoặc push.

## Hướng dẫn chạy

Frontend (PowerShell tại repo root):

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Mở `http://localhost:5173`. Cấu hình trong `frontend/.env.local`:
`VITE_USE_MOCK=true` để xem fixture; API thật dùng `VITE_USE_MOCK=false`,
`VITE_API_BASE_URL=http://127.0.0.1:8000`, `VITE_HOME_ID` đúng phạm vi hộ
và `VITE_API_TOKEN` hợp lệ. Không commit token.

Backend (terminal khác tại repo root, sau khi đã cấu hình `.env` theo
`backend/README.md`):

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

Muốn nhận ESP32 thật cần Mosquitto và cấu hình MQTT theo hướng dẫn Backend.
Không cần seed thêm node mẫu để chạy giao diện với dữ liệu thật.

Chạy lại kiểm tra frontend:

```powershell
cd frontend
npm.cmd test
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd run test:e2e
```

E2E tự khởi động/dừng ba server riêng ở 8012, 5181, 5182; cần Python trong
`.venv` với dependency Backend. Không tắt Vite đang chạy của người dùng ở 5173.
Trên Windows, môi trường sandbox có thể cần cho phép quản lý tiến trình con
để Playwright đóng server sạch sau khi kiểm thử.
