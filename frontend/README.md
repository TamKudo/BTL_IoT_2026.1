# Dashboard

Phúc phụ trách dashboard. Dùng [fixture API](../contracts/fixtures/rest_api.json) và response chi tiết trong [fixture event](../contracts/fixtures/event_flow.json) để làm lịch sử, trạng thái node, dự đoán và báo cáo tuần. Hiển thị giá trị `null` là chưa có dữ liệu và đổi UTC sang giờ Việt Nam khi hiển thị.

MVP lấy dữ liệu bằng polling từ `/api/v1`. Chi tiết endpoint, lọc, phân trang và trạng thái lỗi nằm trong [contract](../docs/Data_API_Contract.md).

## Chạy thử

Cần Node.js 20.19+ hoặc 22.12+ (bản LTS). Chạy trong thư mục `frontend/`:

```powershell
npm install
Copy-Item .env.example .env.local
npm run dev
```

Mở `http://localhost:5173`. Muốn đọc backend thật thì chạy backend theo [backend/README.md](../backend/README.md) (`seed_fixtures` rồi `uvicorn`), giữ `VITE_USE_MOCK=false` và `VITE_API_TOKEN=dev-home-h01` trong `.env.local`. Để trống token hoặc đặt `VITE_USE_MOCK=true` thì dashboard đọc fixture trong `contracts/`, không cần backend.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Địa chỉ backend |
| `VITE_API_TOKEN` | trống | Token hộ demo; trống thì dùng mock |
| `VITE_HOME_ID` | `H01` | Hộ hiển thị |
| `VITE_USE_MOCK` | `false` | `true` để dùng fixture |
| `VITE_POLL_MS` | `5000` | Chu kỳ gọi lại API của tab Tổng quan (ms) |

`.env.local` đã được Git bỏ qua; không commit token.

## Kiểm thử

Trạng thái Online/Offline lấy nguyên từ backend: backend tự chuyển Offline khi nhận LWT hoặc sau 30 giây không có telemetry. Dashboard gọi lại mỗi 5 giây, nên sau khi rút điện ESP32 thẻ chuyển Offline trong khoảng 30–35 giây.


```powershell
npm test
npm run build
```

## Giới hạn hiện tại

- Tab Lịch sử tối đa 6 giờ. `/readings` chưa có tham số gộp mẫu, nên 24 giờ ở 1 Hz là khoảng 86.400 bản ghi (173 lần gọi API), quá nặng cho trình duyệt. Muốn xem 24 giờ cần backend thêm cách gộp mẫu (ví dụ trung bình mỗi phút).
- Biểu đồ không tự cập nhật; bấm "Tải lại" hoặc "Bây giờ" để lấy dữ liệu mới.
- Báo cáo tuần do backend tính sẵn (`python -m backend.reports.weekly_calculator`); dashboard chỉ đọc. Chế độ mẫu chỉ có báo cáo phòng R01 tuần 23/11/2026.
- Cảnh báo chỉ hiện trên Dashboard khi đang mở tab Tổng quan; chưa gửi qua Telegram. Mốc PM2.5 theo thang AQI 2024 của US EPA (vốn cho trung bình 24 giờ), áp lên số đo tức thời nên chỉ là mức tham khảo để nhắc thông gió.
- Tab Sự kiện chỉ để xem. Chủ nhà trả lời câu hỏi LLM qua Telegram Bot; dashboard đọc lại câu trả lời qua `GET /api/v1/predictions/{id}/confirmation`.

## Cấu trúc

| File | Vai trò |
|---|---|
| `src/api/client.js` | Gọi REST v1: Bearer token, đọc hết các trang theo `next_cursor`, chuẩn hóa lỗi `{"error": {code, message}}` |
| `src/api/mock.js` | API giả lập từ fixture, cùng chữ ký và cùng mã lỗi với API thật (`NOT_FOUND`, `NO_REPORT`) |
| `src/api/errors.js` | `ApiError` và câu thông báo lỗi tiếng Việt |
| `src/lib/format.js` | `null` → "—", giờ Việt Nam, tên nhãn tiếng Việt, đơn vị, confidence, tuần bắt đầu thứ Hai |
| `src/App.jsx` | Khung tab; tab mặc định là Tổng quan |
| `src/components/Overview.jsx` | Tab Tổng quan: gọi lại trạng thái và số đo mới nhất mỗi `VITE_POLL_MS`, nút "Làm mới", giữ số liệu cũ kèm cảnh báo khi mất backend |
| `src/components/NodeCard.jsx` | Thẻ một nút: Online/Offline theo backend, cờ 3 cảm biến (SDS011, SGP40, SCD40), 6 ô số đo, nhắc khi số đo cũ hơn 30 giây hoặc chưa đồng bộ giờ |
| `src/components/SensorTrends.jsx` | Xu hướng CO₂ và độ ẩm từ 60 gói gần nhất; loại mẫu SCD40 lặp theo `scd40_sample_at`, hiển thị tuổi mẫu và mức thay đổi |
| `src/lib/poller.js`, `src/lib/usePolling.js` | Gọi lặp không chồng lệnh (đếm chu kỳ từ lúc lượt trước xong), bỏ kết quả của lượt đã hủy |
| `src/lib/nodeHealth.js` | Diễn giải trạng thái nút và cờ cảm biến thành chữ + màu |
| `src/components/History.jsx` | Tab Lịch sử: chọn nút, khung 15 phút / 1 giờ / 6 giờ, mốc kết thúc (giờ Việt Nam), nút "Tới số đo mới nhất"; bảng nhãn và sự kiện trong khung |
| `src/components/TimeChart.jsx` | Biểu đồ SVG một kênh đo: ngắt đoạn khi mất dữ liệu quá 5 giây, tô vùng nhãn (dải xanh) và sự kiện (dải vàng), rê chuột xem giá trị |
| `src/lib/history.js` | Hàm thuần cho tab Lịch sử: khung thời gian, chuỗi điểm, đoạn liền, thời gian mất dữ liệu, vùng nhãn/sự kiện |
| `src/components/Events.jsx` | Tab Sự kiện: lọc theo khoảng (24 giờ / 7 ngày / 30 ngày / tất cả), phòng, nguồn; tự tải lại mỗi 15 giây. Bấm một dòng để xem nhãn thật, các mốc dự đoán 30/60/120 giây và kết quả cuối, lượt LLM xem lại, câu hỏi gửi chủ nhà và câu trả lời, 11 đặc trưng |
| `src/components/AlertPanel.jsx` | Khung cảnh báo đầu tab Tổng quan (A1–A3), tô màu theo mức; số cảnh báo hiện trên tiêu đề tab trình duyệt |
| `src/lib/alerts.js` | Hàm thuần dựng cảnh báo: sự kiện đang diễn ra; PM2.5 ≥ 35,5 / 55,5 µg/m³ và CO₂ ≥ 1000 / 1500 ppm (chỉ xét số đo còn mới, cảm biến `ok`); nút mất kết nối, số đo cũ quá 30 giây, cảm biến lỗi hoặc dữ liệu cũ |
| `src/components/WeeklyReport.jsx` | Tab Báo cáo tuần: chuyển tuần (mặc định tuần đã kết thúc), chọn cả nhà hoặc từng phòng; ô độ phủ, số sự kiện, thời gian; khuyến nghị (hoặc lý do chưa có); bảng nguồn có thanh tỷ trọng PM2.5. Tuần chưa có báo cáo (`NO_REPORT`) hiện câu giải thích thay vì lỗi |
| `src/lib/report.js` | Hàm thuần cho tab Báo cáo tuần: tuần giờ Việt Nam, nhãn tuần, tổng hợp, tỷ trọng, trạng thái khuyến nghị |
| `src/lib/events.js` | Hàm thuần cho tab Sự kiện: bộ lọc, tên và đơn vị đặc trưng `features_v1`, ghép dự đoán ML với lượt LLM, so với nhãn thật, câu trả lời và ngữ cảnh |

## Tiến độ

- [x] D1 Khung, lớp gọi API, mock, hàm định dạng
- [x] D2 Tổng quan (polling trạng thái và số đo mới nhất)
- [x] D3 Lịch sử (biểu đồ, vùng nhãn và sự kiện)
- [x] D4 Sự kiện (dự đoán 30/60/120 giây, giải thích LLM, xác nhận)
- [x] D5 Báo cáo tuần
