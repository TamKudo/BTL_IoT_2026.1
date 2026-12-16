# Dashboard

## Final polish & testing (Task 7)

Kết quả và danh sách file nằm trong [FINAL_POLISH_REPORT.md](FINAL_POLISH_REPORT.md).
Frontend có browser tests Chromium: `npm.cmd run test:e2e` (cần chạy
`npx.cmd playwright install chromium` lần đầu). Bộ test tự chạy API trong bộ nhớ
và hai Vite riêng; N01/N03 là node fixture, không ghi vào database demo.
Các request đọc được hủy khi cleanup; bảng rộng cuộn ngang trong vùng bảng.

## Events & AI Predictions (Task 5)

- Events lọc theo Home (cấu hình + các node token nhìn thấy), Room, source label,
  khoảng 24 giờ/7 ngày/30 ngày/tất cả. Giữ polling 15 giây; lỗi giữ dữ liệu tốt
  gần nhất. Source trong bảng ghi kèm phương pháp của prediction mới nhất.
- Bảng có Event ID, node/phòng, thời gian, thời lượng, prediction status và số
  nhãn liên kết. `event_type` không có thì hiển thị “—”; chỉ hiện cột Severity
  khi dữ liệu cung cấp. Không tự tạo severity từ confidence hoặc source label.
- Click Event ID mở drawer bằng native dialog, có focus modal và đóng bằng
  Escape/nút Đóng. Drawer giữ từng prediction, ID/model/as_of, confidence null
  hiển thị chưa có; mỗi prediction có snapshot riêng. LLM liên kết với ML gốc
  qua review_of_prediction_id, kể cả trường hợp bản gốc không nằm trong danh sách.
- Event API không có sensor_flags hay số đo thô tại sự kiện; phần Sensor information
  dùng snapshot features_v1 và có liên kết tới trang node hiện tại. Không dùng
  số đo hiện tại để mô tả ngược trạng thái cảm biến tại thời điểm sự kiện.
- Ground truth theo label_ids được đọc riêng. Nhãn lỗi/thiếu thì không kết luận
  khớp/lệch. Confirmation được tải lại theo lượt cập nhật danh sách để thấy câu
  trả lời từ Bot hoặc người dùng khác mà không cần prediction mới.
- POST chỉ bật cho LLM có câu hỏi không trống, GET confirmation thành công và
  chưa có record. Văn bản mặc định (1–200 ký tự), hoặc người dùng chọn Có/Không,
  số nguyên không âm an toàn trong JavaScript. Nhãn nguồn xác nhận là tùy chọn
  riêng; không tự suy từ câu Có, không tự gán context_patch hoặc ground truth.
- Chỉ gọi public `/api/v1/predictions/{id}/confirmation`. Mỗi thao tác POST có
  UUID Idempotency-Key; payload/key giữ nguyên khi thử lại. Không gửi answered_at
  để Backend điền thời gian. Chặn submit chồng; 409 sẽ GET lại phản hồi đã lưu.
  Có nút kiểm tra kết quả sau lỗi mạng; không tự ghi đè record đã tồn tại.
- Fixture chỉ xem, không giả lập việc ghi phản hồi như thành công trên Backend.
  Không gọi `/internal/v1/events` hoặc `/internal/v1/llm/review` từ Frontend.

## History Explorer (Task 4)

- History dùng Apply Filter/Reset Filter cho Home, Room, Node, thời gian Việt Nam,
  thông số hiển thị và số bản ghi/trang (25/50/100/250/500). Chỉnh draft chưa gửi
  request; Apply và Reset quay về trang đầu, xóa cursor của bộ lọc cũ.
- Home lấy từ cấu hình và danh sách node token truy cập được qua `/nodes`.
  Backend chưa có API danh sách Home riêng, nên không liệt kê được các hộ trống
  ngoài hộ đã cấu hình. Room/Node phụ thuộc Home đang chọn.
- `getReadingsPage` gọi đúng một trang `/readings`, giữ `next_cursor` nguyên dạng.
  Trang trước dùng stack cursor; không tính tổng trang khi Backend không cung cấp.
  Giữ nguyên bộ lọc khi qua trang; không gọi `listReadings` tải toàn bộ lịch sử.
- Biểu đồ và bảng dùng cùng trang số đo, cùng các thông số đã áp dụng. Đường được
  tách theo node/phòng, có khoảng ngắt và dedup mẫu SCD40; biểu đồ không phải tổng
  hợp toàn bộ khoảng thời gian đã chọn. Xem Dashboard nếu cần xu hướng gộp dài ngày.
- Nhãn được truy vấn bằng `/labels` theo hộ/phòng và thời gian bao quanh trang
  số đo; không gửi `node_id` cho endpoint này. Đối chiếu `[start_at,end_at)` theo
  phòng, có thể có nhiều nhãn; nhãn này không phải prediction ML.
- Nhãn cũng tải từng trang, nút Tải thêm nhãn chạy khi còn cursor. Nếu chưa đủ
  nhãn hoặc request nhãn lỗi, hàng chưa khớp hiển thị Chưa xác minh nhãn.
- Tất cả request số đo/nhãn qua API client, hỗ trợ AbortSignal; đổi trang/bộ lọc
  hoặc rời trang sẽ hủy request trước. Fixture có phân trang riêng và banner rõ.

## Device Monitoring (Task 3)

- `#devices` hiển thị grid node với Home ID, Room ID, last seen, 6 số đo và
  sensor health. Có bộ lọc All/Online/Offline kết hợp phòng từ danh sách thực tế.
- Card và nút View Details ở Dashboard mở `#devices/<node_id>`. URL này hỗ trợ
  mở trực tiếp, reload và Back/Forward, giữ Devices active trong sidebar.
- Node detail xác minh metadata bằng `/nodes` theo hộ, rồi đọc `/status` và
  `/latest` của đúng node. Không tìm thấy node hoặc không có quyền sẽ hiện lỗi.
- Badge Online/Offline chỉ dùng boolean Backend trả về. Lỗi status hiển thị
  “Chưa xác minh”, không gộp vào Offline. Sensor health ghi rõ nguồn từ status
  hoặc số đo gần nhất; thiếu flags hiển thị chưa có trạng thái, không suy đoán.
- Giờ đo, giờ Backend nhận, last seen và giờ mẫu SCD40 được trình bày riêng.
  Số đo null/thiếu giữ dấu “—”, còn giá trị 0 vẫn hiện là 0.
- Lịch sử node dùng `/readings`, khung 15 phút/1 giờ/6 giờ; ngắt đường khi thiếu
  mẫu và loại mẫu SCD40 phát lặp. Nút tới số đo mới nhất hỗ trợ dữ liệu đã thu từ trước.
- Polling danh sách/detail dùng hook hiện có; lịch sử chỉ tải khi đổi khoảng
  hoặc làm mới. Request lịch sử bị hủy khi đổi node/khoảng hoặc rời trang;
  AbortSignal đi qua tất cả các trang phân trang trong API client.
- Có loading/empty/error, cảnh báo khi giữ dữ liệu cũ hoặc bị cắt trang, và
  banner fixture. Chặng này không thay đổi Backend hay API contract.

## Dashboard Overview (Task 2)

- Trang `#overview` dùng Bento Grid với 6 số đo theo node đang chọn. PM2.5 và CO₂
  nổi bật; mức tham khảo dùng lại `THRESHOLDS` hiện có. Các kênh chưa có ngưỡng
  hiển thị rõ điều đó; số liệu cũ, node mất kết nối hoặc sensor lỗi không báo tốt.
- System Overview đếm node đã tải và event đang diễn ra. Node lỗi đọc status
  được tách khỏi Offline. Alert Center đọc event giao với giờ gần nhất, dùng
  trạng thái đang diễn ra/đã đóng; API chưa có trạng thái xác nhận xử lý cảnh báo.
- Lịch sử dùng `GET /api/v1/readings/aggregate`: 1h/6h gộp mỗi phút,
  24h mỗi 5 phút, 7d mỗi giờ. Khoảng không có dữ liệu giữ null; SCD40 không đếm
  mẫu phát lặp. Đường biểu đồ thể hiện trung bình nhóm, tooltip giữ đơn vị gốc.
- Polling số đo và sự kiện giữ chu kỳ hiện có. Lịch sử chỉ tải khi đổi node,
  đổi khoảng hoặc Refresh; dùng AbortSignal để hủy lượt cũ khi đổi bộ lọc.
- Chế độ fixture có banner riêng, không tạo dữ liệu lịch sử giả. Muốn xem biểu đồ
  gộp mẫu, bật Backend API thật và khởi động lại Backend sau khi cập nhật code.
- Từ Task 3, View Details mở trang `#devices/<node_id>`; Devices dùng giao diện
  riêng. Bộ đọc số đo chung vẫn nằm trong `src/components/DeviceOverview.jsx`.
- Biểu đồ SVG hỗ trợ theme, không bổ sung thư viện chart. Các file giao diện mới:
  `components/overview.css`, `lib/overview.js`; API gộp được đặc tả trong contract.

## Application layout (Task 1)

- Điều hướng bằng URL hash, hỗ trợ reload, Back/Forward và liên kết đến từng trang:
  `#overview`, `#devices`, `#history`, `#events`, `#report`, `#labels`, `#settings`.
- Sidebar có icon Lucide, thu gọn trên desktop; dưới 760px dùng menu mở/đóng
  với nút menu, nền che và phím Escape.
- Bốn trang hiện có giữ các bộ lọc và logic API. Devices dùng lại màn hình giám sát
  node; Labels hỗ trợ quản lý nhãn từ Task 6; Settings hiển thị cấu hình và đổi theme.
- Header kiểm tra `/health` mỗi 15 giây, timeout 8 giây. Badge Backend độc lập với
  trạng thái node. Chế độ fixture ghi rõ không kiểm tra Backend.
- `Last updated (Backend)` là lần kiểm tra Backend thành công gần nhất;
  giờ cập nhật dữ liệu và thời điểm đo vẫn nằm trong từng trang/thẻ thiết bị.
- Nút refresh trên header tải lại API của trang hiện tại và kiểm tra Backend,
  giữ bộ lọc trang. Nút chuông mở lối tắt tới cảnh báo tại Dashboard.
- Token thiết kế trong `src/design-system.css`; style các trang hiện tại dùng
  chung biến màu, border, radius. Bảng rộng cuộn ngang trong vùng bảng.
- Theme lưu ở localStorage với khóa `iaq-theme`; khi chưa chọn thì theo hệ thống.
  Script ở đầu `index.html` áp dụng theme trước khi React tải để tránh nháy màu.
- Không có thay đổi API contract. React 19 và Vite 8 được giữ nguyên;
  dependency bổ sung duy nhất là `lucide-react`.

Phúc phụ trách dashboard. Dùng [fixture API](../contracts/fixtures/rest_api.json) và response chi tiết trong [fixture event](../contracts/fixtures/event_flow.json) để làm lịch sử, trạng thái node, dự đoán và báo cáo tuần. Hiển thị giá trị `null` là chưa có dữ liệu và đổi UTC sang giờ Việt Nam khi hiển thị.

MVP lấy dữ liệu bằng polling từ `/api/v1`. Chi tiết endpoint, lọc, phân trang và trạng thái lỗi nằm trong [contract](../docs/Data_API_Contract.md).

## Chạy thử

Cần Node.js thuộc các nhánh `22.12+`, `24.x` hoặc `26+` để chạy đủ công cụ,
bao gồm Vitest 5. Node 20 có thể chạy Vite nhưng không được Vitest 5 hỗ trợ.
Chạy trong thư mục `frontend/`:

```powershell
npm.cmd ci
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm.cmd run dev
```

Sau khi pull có thay đổi `package-lock.json`, chạy lại `npm.cmd ci` rồi khởi động
lại Vite để nạp dependency mới. Giữ `.env.local` đã cấu hình API/token của bạn.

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

- History Explorer chỉ hiển thị biểu đồ/bảng của trang hiện tại, tối đa 500 số đo;
  không suy diễn trang hiện tại là toàn bộ dữ liệu của khoảng thời gian đã chọn.
- Biểu đồ History không tự cập nhật; bấm Apply Filter để truy vấn lại. Lịch sử
  ở Device Detail có nút Tải lại; xu hướng dài ngày ở Dashboard dùng API gộp mẫu.
- Báo cáo tuần do backend tính sẵn (`python -m backend.reports.weekly_calculator`); dashboard chỉ đọc. Chế độ mẫu chỉ có báo cáo phòng R01 tuần 23/11/2026.
- Cảnh báo chỉ hiện trên Dashboard khi đang mở tab Tổng quan; chưa gửi qua Telegram. Mốc PM2.5 theo thang AQI 2024 của US EPA (vốn cho trung bình 24 giờ), áp lên số đo tức thời nên chỉ là mức tham khảo để nhắc thông gió.
- Tab Sự kiện có thể gửi phản hồi LLM bằng public confirmation API khi Backend
  cho phép; mỗi prediction chỉ có một record. Telegram và Dashboard dùng cùng
  record xác nhận; fixture chỉ cho xem. Xác nhận không tự thay đổi dự đoán ML.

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
| `src/components/History.jsx` | Entry point trang History và hook danh mục node dùng chung |
| `src/components/HistoryExplorer.jsx` | Bộ lọc Apply/Reset, biểu đồ và bảng cùng trang, cursor số đo và tải thêm nhãn |
| `src/components/TimeChart.jsx` | Biểu đồ SVG một kênh đo: ngắt đoạn khi mất dữ liệu quá 5 giây, tô vùng nhãn (dải xanh) và sự kiện (dải vàng), rê chuột xem giá trị |
| `src/lib/history.js` | Hàm thuần cho tab Lịch sử: khung thời gian, chuỗi điểm, đoạn liền, thời gian mất dữ liệu, vùng nhãn/sự kiện |
| `src/components/Events.jsx` | Tab Sự kiện: lọc theo khoảng (24 giờ / 7 ngày / 30 ngày / tất cả), phòng, nguồn; tự tải lại mỗi 15 giây. Bấm một dòng để xem nhãn thật, các mốc dự đoán 30/60/120 giây và kết quả cuối, lượt LLM xem lại, câu hỏi gửi chủ nhà và câu trả lời, 11 đặc trưng |
| `src/components/AlertPanel.jsx` | Khung cảnh báo đầu tab Tổng quan (A1–A3), tô màu theo mức; số cảnh báo hiện trên tiêu đề tab trình duyệt |
| `src/lib/alerts.js` | Hàm thuần dựng cảnh báo: sự kiện đang diễn ra; PM2.5 ≥ 35,5 / 55,5 µg/m³ và CO₂ ≥ 1000 / 1500 ppm (chỉ xét số đo còn mới, cảm biến `ok`); nút mất kết nối, số đo cũ quá 30 giây, cảm biến lỗi hoặc dữ liệu cũ |
| `src/components/WeeklyReport.jsx` | Tab Báo cáo tuần: mặc định tuần hiện tại, tự tải mỗi 15 giây; chọn cả nhà hoặc từng phòng; ô độ phủ, số sự kiện, thời gian; khuyến nghị và bảng nguồn có tỷ trọng PM2.5. Tuần chưa có báo cáo (`NO_REPORT`) hiện câu giải thích thay vì lỗi |
| `src/lib/report.js` | Hàm thuần cho tab Báo cáo tuần: tuần giờ Việt Nam, tổng từ `by_source` khi API v1 chưa gửi totals, tỷ trọng hiển thị, trạng thái khuyến nghị |
| `src/lib/events.js` | Hàm thuần cho tab Sự kiện: bộ lọc, tên và đơn vị đặc trưng `features_v1`, ghép dự đoán ML với lượt LLM, so với nhãn thật, câu trả lời và ngữ cảnh |

## Tiến độ

- [x] D1 Khung, lớp gọi API, mock, hàm định dạng
- [x] D2 Tổng quan (polling trạng thái và số đo mới nhất)
- [x] D3 Lịch sử (biểu đồ, vùng nhãn và sự kiện)
- [x] D4 Sự kiện (dự đoán 30/60/120 giây, giải thích LLM, xác nhận)
- [x] D5 Báo cáo tuần

## Weekly Report & Labels (Task 6)

- Báo cáo tuần có bộ chọn tuần (chuẩn hóa về thứ Hai), phòng và Refresh.
  Các ô tổng sự kiện, thời lượng và PM2.5 tích lũy cộng các dòng `by_source`
  trong cùng báo cáo khi API v1 chưa gửi các trường `total_*`. Nếu API có gửi,
  ưu tiên từng trường tổng đó (giữ cả giá trị 0). Backend đã phân bổ phần chồng
  lấn vào `mixed`, nên không cộng đôi thời lượng/PM2.5. Không cần migration DB
  hoặc đổi contract; báo cáo đã lưu vẫn hiển thị được.
- Biểu đồ nguồn chuyển được giữa số sự kiện, thời lượng và PM2.5 tích lũy.
  Thanh độ phủ và khuyến nghị giữ nguyên số liệu/quy tắc Backend.
  PM2.5 tích lũy không phải nồng độ trung bình, đỉnh hay liều phơi nhiễm cá nhân.
- Bấm **Tải báo cáo các phòng** để đọc lần lượt các báo cáo `room_id` từ danh mục
  node. Từng phòng có trạng thái thiếu báo cáo/lỗi riêng; không cộng các phòng ở
  Frontend thành báo cáo cả hộ. Tab báo cáo tự tải lại mỗi 15 giây; request cũ
  bị hủy khi đổi phạm vi. `coverage_ratio=null` vẫn hiển thị Chưa có lịch thu.
- Labels gọi từng trang `/api/v1/labels` (50 nhãn), giữ `next_cursor` và có nút
  Trang trước/Trang tiếp. Chỉ lọc Home, Room, from/to theo API; thời gian nhập và
  hiển thị theo Việt Nam. Backend mặc định không liệt kê nhãn cancelled.
- Modal tạo/sửa gồm nguồn, chất lượng, thời gian, ngữ cảnh và ghi chú. Bước đầu
  chỉ kiểm tra và xem lại; nút **Xác nhận lưu** mới gửi request. Tạo mới luôn là
  active theo schema POST; sửa gửi PATCH gồm revision và các trường thay đổi.
  Home/Room không sửa được; completed cần end sau start; không mở lại nhãn đã đóng.
- POST dùng Idempotency-Key cố định cho các lần thử lại cùng thao tác. PATCH giữ
  revision cũ; gặp 409 phải đóng modal để tải lại trước khi sửa tiếp. Boolean false,
  occupancy 0 và null được giữ đúng; không làm tròn mất mili giây thời điểm cũ.
  Có toast thành công/lỗi; chế độ fixture chỉ đọc, không giả lập ghi thành công.
- File chính: `components/WeeklyReport.jsx`, `components/analytics.css`,
  `components/Labels.jsx`, `components/LabelEditor.jsx`, `components/labels.css`,
  `lib/labels.js`, `lib/report.js`, `api/client.js`.
