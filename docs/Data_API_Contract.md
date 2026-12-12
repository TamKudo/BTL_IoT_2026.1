# Đặc tả dữ liệu và giao tiếp hệ thống IoT — Nhóm 10

**Phiên bản:** 1.0 (draft để phát triển song song, chờ nhóm xác nhận khi tích hợp)

**Mục tiêu:** Cho phép bốn thành viên phát triển song song firmware, backend, ML, LLM và dashboard mà không phải chờ module khác hoàn thiện. Các ví dụ dưới đây là dữ liệu giả lập để kiểm thử tích hợp, không phải dữ liệu thực nghiệm.

## 1. Data Schema

### 1.1. Quy ước chung

- JSON UTF-8, tên trường `snake_case`, đơn vị cố định theo bảng bên dưới.
- Timestamp dùng ISO 8601 UTC với hậu tố `Z`, theo `YYYY-MM-DDTHH:MM:SSZ` hoặc `YYYY-MM-DDTHH:MM:SS.sssZ`. Dashboard hiển thị theo `Asia/Ho_Chi_Minh`. Ngày theo lịch như `week_start` dùng `YYYY-MM-DD`.
- `home_id`, `room_id`, `node_id` là mã định danh ẩn danh. ID và `model_version` dài 1–64 ký tự, dùng chữ ASCII, số, gạch ngang hoặc gạch dưới. Dữ liệu chia sẻ chỉ dùng mã ẩn danh.
- Giá trị thiếu hoặc lỗi cảm biến dùng `null`, không thay bằng 0. Backend không tự suy diễn giá trị thiếu.
- Telemetry và status MQTT mang `schema_version: "1.0"`. API JSON xác định phiên bản qua đường dẫn. Bản draft hiện hành dùng cấu hình SDS011 + SGP40 + SCD40. Các module cập nhật đồng bộ schema và fixture trong giai đoạn draft. Sau khi chốt contract, thay đổi không tương thích cần phiên bản giao diện mới.
- Các trường trong schema bắt buộc có mặt trừ trường được ghi rõ là tùy chọn. Kiểu `null` cho phép gửi giá trị rỗng. Số phải hữu hạn, boolean là kiểu riêng.

### 1.2. Sensor reading — bản ghi mỗi giây (F1, F2)

Bảng và ví dụ dưới đây mô tả payload v1 chuẩn cho cấu hình phần cứng **Nova SDS011 + SGP40 + SCD40**.

| Trường | Kiểu | Đơn vị / ý nghĩa |
|---|---|---|
| schema_version | string | `1.0` |
| home_id | string | Mã hộ gia đình |
| room_id | string | Mã phòng |
| node_id | string | Mã ESP32 duy nhất toàn hệ thống, gắn với một hộ và một phòng trong đợt thu |
| boot_id | string | Mã phiên khởi động, thay đổi khi ESP32 khởi động lại |
| seq | integer | Bắt đầu từ 0, tăng theo từng gói ở phiên khởi động. Gói phát lại giữ nguyên số |
| uptime_ms | integer | Mili giây đơn điệu kể từ lúc khởi động, không quay về 0 trong cùng boot |
| timestamp | string/null | Thời điểm tạo bản ghi theo UTC. Null khi `time_synced=false` |
| pm25, pm10 | number/null | µg/m³, Nova SDS011 |
| voc_raw | integer/null | Tín hiệu thô VOC (ticks), SGP40; không phải ppm/ppb |
| co2 | number/null | ppm, SCD40 |
| temperature | number/null | °C |
| humidity | number/null | %RH |
| scd40_sample_at | string/null | Thời điểm mẫu SCD40 gần nhất |
| time_synced | boolean | Trạng thái đồng bộ thời gian |
| sensor_flags | object | `sds011`, `sgp40`, `scd40`, mỗi trường là `ok`, `warming_up`, `stale` hoặc `error` |

Ví dụ payload:

```json
{
  "schema_version": "1.0",
  "home_id": "H01",
  "room_id": "R01",
  "node_id": "N01",
  "boot_id": "B001",
  "seq": 120,
  "uptime_ms": 120000,
  "timestamp": "2026-11-26T01:00:00.000Z",
  "pm25": 12,
  "pm10": 18,
  "voc_raw": 25000,
  "co2": 650,
  "temperature": 25.4,
  "humidity": 62.1,
  "scd40_sample_at": "2026-11-26T00:59:57.000Z",
  "time_synced": true,
  "sensor_flags": {"sds011": "ok", "sgp40": "ok", "scd40": "ok"}
}
```

Lưu ý: chu kỳ gửi gói 1 giây không có nghĩa tất cả cảm biến đều cho mẫu mới mỗi giây. SCD40 có thể giữ mẫu hợp lệ gần nhất và gửi kèm thời điểm mẫu; backend/ML phải nhận biết tuổi mẫu. Nova SDS011 cung cấp hai kênh nồng độ khối lượng `pm25` và `pm10` (µg/m³, không có `pm1` và số đếm hạt); SGP40 cung cấp một kênh khí thô `voc_raw` (ticks, không có kênh NOx).

Mỗi sensor có trạng thái `ok` cho mẫu dùng được, `warming_up` trong lúc khởi động/ổn định ban đầu, `stale` khi mẫu cuối đã quá hạn và `error` khi đọc lỗi. Với trạng thái khác `ok`, đặt tất cả giá trị của sensor đó về `null`, kể cả `scd40_sample_at` nếu áp dụng. SCD40 ở trạng thái `ok` có thể lặp mẫu và giữ nguyên `scd40_sample_at`. Mốc này phải có khi SCD40 và giờ đều hợp lệ, đồng thời không muộn hơn `timestamp`. Khi chưa đồng bộ, cả hai timestamp đều null và vẫn có thể giữ các giá trị đo hợp lệ.

Ngưỡng tuổi mẫu ban đầu dựa trên prototype. SDS011 quá hạn từ 5 giây, SCD40 từ 15 giây. SGP40 đọc `voc_raw` theo nhịp 1 Hz và đặt cờ `warming_up` trong giai đoạn ổn định sau khi mới bật nguồn. Firmware xét tuổi mẫu bằng đồng hồ đơn điệu để áp dụng cả trước khi có NTP.

Backend thêm `received_at` khi lưu, giữ riêng gói chưa đồng bộ để chẩn đoán hoặc hiệu chỉnh có căn cứ. Dữ liệu này nằm ngoài API readings và đầu vào ML cho tới khi có timestamp hiệu chỉnh. Giữ bản gốc và ghi nguồn gốc hiệu chỉnh. Khóa chống trùng `(node_id, boot_id, seq)`. Giao lại payload giống nhau là no-op. Cùng khóa nhưng khác payload giữ bản đầu và ghi xung đột. Mẫu đến muộn có thể vào lịch sử và sửa bộ đếm mất gói. Dự đoán realtime đã xuất được giữ nguyên.

### 1.3. Label session — nhãn thực tế từ Telegram (F3)

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| label_id | string | ID duy nhất do backend sinh |
| home_id, room_id | string | Phòng xảy ra hoạt động |
| source_label | string | Mã lớp trong mục 3 |
| start_at | string | Thời điểm người dùng xác nhận bắt đầu |
| end_at | string/null | Thời điểm kết thúc; null nếu đang diễn ra |
| state | string | `active`, `completed`, `cancelled` |
| context | object | `door_open`, `window_open`, `fan_on`, `hood_on` (boolean/null), `occupancy` (integer/null) |
| details | string/null | Mô tả hoạt động thông thường; không chứa thông tin nhận dạng |
| label_quality | string | `confirmed`, `uncertain` |
| revision | integer | Bắt đầu từ 1. Tăng mỗi lần sửa thành công |

Một phòng có thể có nhiều label session đồng thời. Nhãn là ground truth do người dùng cung cấp, không được ghi đè bằng dự đoán ML/LLM. Chỉ thu thập từ hoạt động sinh hoạt bình thường; không chủ động tạo khói, phát tán hóa chất hay làm tăng mức ô nhiễm để lấy dữ liệu.

`active` có `end_at=null`. `completed` yêu cầu `end_at > start_at`. Bot có thể hủy phiên ở trạng thái active hoặc completed. Phiên hủy giữ khoảng đã ghi nếu có, chỉ dùng cho lịch sử. API PATCH yêu cầu `revision` đang đọc và có thể sửa `source_label`, `start_at`, `end_at`, `state`, `context`, `details`, `label_quality`. Nếu gửi `context`, nó thay toàn bộ object. Các trường PATCH còn lại vắng mặt thì giữ giá trị cũ. Backend kiểm tra trạng thái và khoảng thời gian sau khi ghép cập nhật, trả 409 cho revision cũ hoặc chuyển trạng thái không hợp lệ, và giữ lịch sử sửa. Khi tạo phiên, `label_quality` tùy chọn, mặc định `confirmed`.

Các khóa trong `context` là tùy chọn. `occupancy` là số nguyên không âm hoặc null. Để ghép ground truth, lấy phiên `completed` và `confirmed` cùng hộ/phòng có giao với khoảng sự kiện, rồi lưu các `label_id`. Khi có nhiều lớp chính thực sự đồng thời, dùng nhóm `mixed` cho đoạn chồng lấn. Việc xác nhận sau dự đoán được lưu riêng để đánh giá độc lập. Khi sửa nhãn đã ghép, Backend cập nhật liên kết và lưu revision đã dùng cho mỗi bản dataset.

### 1.4. Detected event — sự kiện và đặc trưng ML (F4, F5, F6)

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| event_id | string | ID sự kiện |
| home_id, room_id, node_id | string | Vị trí và nút phát hiện |
| start_at, end_at | string, string/null | Khoảng thời gian phát hiện |
| detected_at | string | Thời điểm detector ra quyết định phát hiện, từ `start_at` trở đi |
| status | string | `ongoing` hoặc `closed` |
| label_ids | array[string] | Các nhãn liên quan, có thể rỗng |
| feature_version | string | `features_v1` |
| features | object/null | Snapshot đặc trưng mới nhất, hoặc null khi chưa tính |
| predictions | array[object] | Kết quả theo từng mốc quan sát |

Đặc trưng phiên bản `features_v1` giữ 11 khóa: `pm25_peak`, `pm25_delta`, `pm25_slope`, `pm10_peak`, `pm25_pm10_ratio`, `voc_raw_delta`, `co2_delta`, `temperature_delta`, `humidity_delta`, `duration_s`, `valid_sample_ratio`. Quy tắc tính từ đợt cập nhật `rule-v2`:

- `pm25_peak`, `pm10_peak` là số đo hợp lệ lớn nhất trong `[start_at, as_of]`. `pm25_delta` là PM2.5 hợp lệ cuối trong cửa sổ trừ nền PM2.5 đã chốt từ detector.
- Nền của VOC, CO₂, nhiệt độ và độ ẩm là trung vị các mẫu hợp lệ trong `[start_at - 300 giây, start_at)`, đã có sẵn trước `start_at`. SCD40 tính mỗi `scd40_sample_at` một lần để mẫu phát lặp không làm lệch trung vị.
- `voc_raw_delta = min(voc_raw trong cửa sổ) - trung vị nền VOC`. Raw SGP40 giảm theo đáp ứng VOC tăng, nên delta âm là hướng baseline xét cho tín hiệu VOC tăng.
- `co2_delta`, `temperature_delta`, `humidity_delta` lấy số đo hợp lệ lớn nhất của từng kênh trong cửa sổ trừ trung vị nền của kênh đó. Đây là mức tăng lớn nhất theo hướng tín hiệu. Các delta giữ đơn vị số đo và trả `null` khi thiếu nền hoặc mẫu sự kiện.
- `pm25_pm10_ratio` là tỷ lệ hai đỉnh. `pm25_slope` là độ dốc hồi quy PM2.5 theo thời gian thực, đơn vị µg/m³/giây.
- `valid_sample_ratio` lấy số slot 1 giây có PM2.5 hợp lệ chia số slot kỳ vọng. Slot neo tại `start_at`, chỉ số là `floor((timestamp - start_at + 0,5 giây) / 1 giây)` để chịu lệch timestamp vài mili giây. Số slot kỳ vọng dùng cùng phép làm tròn với `as_of`, cộng 1. Mỗi slot chỉ đếm một lần. Có reading nhưng không có PM2.5 hợp lệ thì tỷ lệ bằng 0, không có reading trong cửa sổ thì bằng `null`.

Chỉ dùng mẫu cùng hộ/phòng/node đã có sẵn tới `as_of`. Nếu có `received_at`, mốc sẵn có là `max(timestamp, received_at)`. Snapshot sớm chỉ dùng dữ liệu đến `as_of`.

Tên trường và `feature_version='features_v1'` giữ nguyên theo quyết định của nhóm. Bốn delta VOC/SCD40 đã đổi cách tính so với bản trước (giá trị cuối trừ nền). Dataset và kết quả đánh giá cần ghi phiên bản dữ liệu cùng revision code ML; dựng lại đặc trưng của toàn bộ split bằng cùng cách tính. Snapshot đã lưu từ trước giữ kết quả tính tại thời điểm tạo.

Bộ lọc ML tạm thời loại VOC raw từ 65000 trở lên. `Scd40Guard` bỏ SCD40 và SGP40 trong lúc cờ SCD40 khác `ok` và 60 giây từ reading lỗi cuối. Dữ liệu cảm biến gốc vẫn lưu đầy đủ. Trigger VOC đang tắt, chỉ bật sau khi xác minh firmware đã xử lý lỗi liên quan SCD40/SGP40.

Snapshot `features` gồm `as_of` và `values`. `values` chứa các khóa `features_v1` ở trên, với số hoặc null. `duration_s` trong snapshot sớm là thời gian đã quan sát, tính từ `start_at` tới `as_of`. API trả `end_at=null` khi `ongoing`, và `end_at >= detected_at` khi `closed`.

Mỗi prediction gồm `prediction_id`, `event_id`, `window_s` (30, 60, 120 hoặc `null` đối với kết quả cuối), `as_of`, `feature_version`, `source_label`, `confidence` (0–1 hoặc null nếu chưa có xác suất có ý nghĩa), `model_version`, `method` (`rule`, `rf`, `xgb`, `llm`), `decision_status` (`accepted`, `uncertain`, `mixed`) và `review_of_prediction_id` (ID dự đoán được review nếu method là `llm`, null với các method khác). Snapshot dùng cho từng prediction được gửi kèm trong `features` và giữ cùng prediction để truy vết. Kết quả LLM giữ riêng và có thể có `explanation`, `follow_up_question`.

**Mốc realtime.** `as_of = detected_at + window_s` cho các mốc 30/60/120 giây. Chỉ xuất mốc nằm trước khi đóng sự kiện. Sau khi đóng, kết quả cuối có `window_s=null`, `as_of=end_at`. Khi review, LLM dùng cùng `as_of`, mốc và snapshot với dự đoán gốc.

**Mốc đánh giá.** Tính 30/60/120 giây từ lúc bắt đầu theo nhãn thật trong replay và báo cáo độ trễ từ lúc bắt đầu theo nhãn tới `detected_at`. Dữ liệu đầu vào tại từng mốc chỉ gồm mẫu quan sát được tới `as_of`. Nhãn thật, thời lượng cuối, dữ liệu đến sau mốc và thông tin xác nhận sau đó dành cho đánh giá. Tách tập theo sự kiện và hộ.

### 1.5. Node status và dữ liệu lưu trữ

| Bảng / collection | Khóa / dữ liệu chính | Chủ sở hữu |
|---|---|---|
| homes, nodes | home_id; node_id, home_id, room_id | Backend |
| sensor_readings | node_id, boot_id, seq, timestamp | Backend |
| label_sessions | label_id, start_at, end_at, source_label | Backend |
| detected_events | event_id, thời gian, features | ML + Backend |
| predictions | prediction_id, event_id, window_s, method | ML + Backend |
| node_status | node_id, online, last_seen_at, missing_packets, sensor_flags | Backend |
| weekly_reports | home_id, week_start, thống kê, generated_at | LLM + Backend |

Lập chỉ mục theo `(node_id, timestamp)` và `(home_id, room_id, timestamp)`. Dữ liệu cảm biến có thể lưu trong PostgreSQL/TimescaleDB; nhóm có thể đổi công nghệ lưu trữ nếu giữ nguyên hợp đồng dữ liệu. Cảnh báo mất gói dựa trên chênh lệch `seq` theo từng `boot_id`; dữ liệu đến muộn có thể cập nhật lại số gói thiếu. Cảnh báo kẹt cảm biến phải xét chu kỳ cập nhật thực của cảm biến.

`GET /nodes/{node_id}/status` trả `home_id`, `room_id`, `node_id`, `boot_id` (string/null), `online` (boolean), `last_seen_at` (UTC/null, lần cuối backend nhận telemetry mới của boot hiện tại), `missing_packets` (số nguyên không âm, trong boot hiện tại) và `sensor_flags` (cùng cấu trúc telemetry hoặc null nếu chưa có mẫu). LWT chuyển node sang offline. Khi chưa có LWT, backend đánh dấu offline sau 30 giây không có telemetry mới hoặc thông báo online mới. Thông báo retained online được nhận khi backend khởi động lại cần được xác nhận bằng telemetry mới của boot đó. Status/telemetry từ boot cũ đã biết không thay trạng thái boot hiện tại.

## 2. API Contract

### 2.1. MQTT giữa ESP32 và backend

| Topic | Chiều | QoS | Retain | Payload |
|---|---|---|---|---|
| iot/v1/{home_id}/{node_id}/telemetry | ESP32 → Backend | 1 | Không | Sensor reading mục 1.2 |
| iot/v1/{home_id}/{node_id}/status | ESP32 → Backend | 1 | Có | JSON có `schema_version`, `home_id`, `node_id`, `boot_id`, `online` |

LWT dùng cùng schema/status topic với `online=false`, QoS 1, retained. Backend kiểm tra ID topic khớp payload và node đã đăng ký đúng hộ/phòng. MQTT dùng tài khoản riêng theo node với quyền publish topic của node đó. Giữ thông tin kết nối ngoài Git.

### 2.2. REST API Backend dành cho Dashboard, Bot và ML

Base path: `/api/v1`. JSON UTF-8. Các truy vấn thời gian dùng `from` (bao gồm) và `to` (không bao gồm); kết quả danh sách dùng `limit`, `cursor` với giới hạn do backend đặt.

| Method | Endpoint | Request / filter | Response |
|---|---|---|---|
| GET | /nodes | home_id | Danh sách node và room |
| GET | /nodes/{node_id}/status | — | online, last_seen_at, missing_packets, sensor_flags |
| GET | /readings | home_id, room_id, node_id, from, to, limit, cursor | Danh sách sensor readings |
| GET | /nodes/{node_id}/latest | — | Bản ghi mới nhất |
| POST | /labels | home_id, room_id, source_label, start_at, context, details | Session có label_id, state=active |
| PATCH | /labels/{label_id} | revision và các trường có thể sửa ở mục 1.3 | Session đã cập nhật |
| GET | /labels | home_id, room_id, from, to | Danh sách nhãn giao khoảng thời gian truy vấn |
| GET | /events | home_id, room_id, from, to, source_label | Tóm tắt sự kiện và `latest_prediction` hoặc null |
| GET | /events/{event_id} | — | Chi tiết sự kiện, features, predictions |
| GET | /reports/weekly | home_id, week_start, room_id (tùy chọn) | Báo cáo thống kê tuần và khuyến nghị |

Ví dụ `POST /api/v1/labels`:

```json
{
  "home_id": "H01",
  "room_id": "R01",
  "source_label": "occupied_room",
  "start_at": "2026-11-26T01:00:00Z",
  "context": {"window_open": true, "occupancy": 3},
  "details": null
}
```

Response thành công HTTP 201:

```json
{
  "label_id": "L001",
  "home_id": "H01",
  "room_id": "R01",
  "source_label": "occupied_room",
  "start_at": "2026-11-26T01:00:00Z",
  "end_at": null,
  "state": "active",
  "context": {"window_open": true, "occupancy": 3},
  "details": null,
  "label_quality": "confirmed",
  "revision": 1
}
```

Danh sách trả `{"items": [...], "next_cursor": null}`. Bộ lọc danh sách là tùy chọn và chỉ trả dữ liệu trong phạm vi quyền của token. Mọi endpoint danh sách nhận `limit` (mặc định 100, tối đa 500) và `cursor` (chuỗi do backend cấp, giữ nguyên bộ lọc khi theo trang tiếp theo). Nodes sắp xếp theo `node_id` tăng dần. Readings sắp xếp theo `(timestamp, node_id, boot_id, seq)` giảm dần. Events/labels theo `(start_at, event_id/label_id)` giảm dần. Mốc thời gian thiếu nghĩa là không giới hạn phía đó. Khi đủ hai mốc, yêu cầu `from < to`. Readings lọc timestamp trong `[from,to)`. Labels và events lọc các khoảng giao với `[from,to)`, với `end_at=null` xem là chưa có giới hạn cuối. Labels mặc định bỏ phiên hủy. `source_label` của danh sách event lọc theo `latest_prediction`.

`GET /nodes` trả item có `node_id`, `home_id`, `room_id`. Readings và latest trả schema mục 1.2 cộng `received_at`. Node hợp lệ chưa có reading thì latest trả 404 với `NO_READING`. Tóm tắt event bỏ `features` và `predictions` của bản chi tiết, giữ `latest_prediction` theo `as_of` lớn nhất và thứ tự lưu khi bằng nhau.

API nhận `Authorization: Bearer <token>`. Backend gắn người dùng/Bot với hộ được phép truy cập, kiểm tra quyền cho từng ID và phạm vi lọc. Endpoint nội bộ dùng token dịch vụ khi qua HTTP. Mock dùng token thử nghiệm. POST tạo bản ghi trả 201, GET/PATCH thành công trả 200.

Lỗi trả `{"error":{"code":"VALIDATION_ERROR","message":"Invalid timestamp"}}`. Dùng 400/`VALIDATION_ERROR`, 401/`UNAUTHENTICATED`, 403/`FORBIDDEN`, 404/`NOT_FOUND` (hoặc `NO_READING`, `NO_REPORT`), 409/`CONFLICT`, 500/`INTERNAL_ERROR`, 503/`SERVICE_UNAVAILABLE` khi dịch vụ phụ trợ chưa sẵn sàng. Dashboard xử lý trạng thái thiếu dữ liệu riêng với lỗi.

### 2.3. Giao tiếp Backend — ML — LLM

Backend sở hữu các endpoint nội bộ và lưu DB. Thành triển khai detector và dự đoán trong `ml/`. Phúc triển khai review trong `llm/` để Backend gọi. MVP có thể gọi hàm trong cùng tiến trình. Payload dưới đây áp dụng cho cả gọi hàm và HTTP nội bộ.

| Method | Endpoint | Chức năng |
|---|---|---|
| POST | /internal/v1/events | ML đăng ký/phát hiện sự kiện; trả event_id |
| PATCH | /internal/v1/events/{event_id} | ML cập nhật trạng thái, thời điểm kết thúc và features |
| POST | /internal/v1/events/{event_id}/predictions | ML/LLM lưu từng kết quả dự đoán, backend trả prediction_id |
| POST | /internal/v1/llm/review | Backend yêu cầu LLM đánh giá trường hợp mơ hồ |

Backend chuyển các reading đã xác thực, có timestamp và chưa trùng vào ML sau khi lưu thành công. Luồng realtime hoặc replay đưa dữ liệu theo thứ tự tăng dần trong từng node. ML bỏ qua mẫu realtime đến muộn hơn mốc đã xử lý của node. Khi làm độc lập, ML đọc reading từ fixture JSON hoặc phân trang `GET /api/v1/readings` rồi sắp xếp lại trong cửa sổ cần replay.

- **Tạo event.** Request gồm `home_id`, `room_id`, `node_id`, `start_at`, `detected_at`, `feature_version`. Response 201 gồm `event_id`. Backend khởi tạo `status=ongoing`, `end_at=null`, `features=null`, `label_ids=[]`, `predictions=[]`.
- **Cập nhật event.** Request gồm `status`, `end_at`, `features` (snapshot có `as_of` và `values`, hoặc null nếu chưa có). Response 200 gồm `event_id` và `status`. Cho phép `ongoing → ongoing/closed` và áp dụng lại cập nhật giống hệt lên event đã đóng. Từ chối mở lại event hoặc snapshot cũ hơn snapshot đã lưu với 409.
- **Lưu prediction.** `event_id` lấy từ path. Request có các trường prediction trừ `event_id` và `prediction_id`. Response 201 gồm `prediction_id`. Gửi `review_of_prediction_id=null` với ML/rule. Với LLM, gửi ID dự đoán gốc cùng event, `confidence=null`, `explanation` và `follow_up_question`.
- **Retry.** POST tạo event, lưu prediction và tạo nhãn gửi `Idempotency-Key` (UUID do caller tạo, giữ nguyên khi retry cùng thao tác). Backend lưu khóa theo caller và route đầy đủ. Cùng khóa và payload trả lại nội dung response tạo ban đầu với HTTP 200. Cùng khóa nhưng khác payload trả 409. Khi gọi hàm truyền khóa như tham số riêng.

Ví dụ payload dự đoán, thể hiện các trường ngoài snapshot:

```json
{
  "window_s": 60,
  "as_of": "2026-11-26T01:01:03Z",
  "feature_version": "features_v1",
  "source_label": "occupied_room",
  "confidence": 0.72,
  "model_version": "rf-v1",
  "method": "rf",
  "decision_status": "uncertain",
  "review_of_prediction_id": null
}
```

LLM review request gồm `event_id`, `review_of_prediction_id`, `as_of`, `window_s`, `feature_version`, `features`, `top_candidates` (mảng `{source_label, confidence}`), và `context` (object tùy chọn, giới hạn ở các trường ngữ cảnh có cấu trúc đã biết tại mốc dự đoán). Response 200 gồm `source_label`, `decision_status`, `explanation`, `follow_up_question` (string/null), `model_version`. Backend giữ các ID nội bộ để ghép kết quả và chỉ chuyển dữ liệu cần thiết đã ẩn danh sang nhà cung cấp LLM. Kết quả thiếu bằng chứng dùng `unknown`. Khi timeout, lỗi hoặc kết quả sai schema, giữ kết quả ML và trả 503 cho luồng review. Backend lưu kết quả hợp lệ và chuyển câu hỏi xác nhận cho Bot nếu có.

Ví dụ đầy đủ nhiều bước được lưu trong [fixture backend–ML–LLM](../contracts/fixtures/event_flow.json).

### 2.4. Dữ liệu realtime và báo cáo tuần (F7, F8)

Dashboard dùng polling API trong MVP, ví dụ 2–5 giây cho bản ghi mới nhất. Khi cần, bổ sung WebSocket/SSE: `sensor_reading`, `node_status`, `event_updated`, `prediction_updated`. Mỗi message có `type`, `timestamp`, `data` theo schema tương ứng. Không gửi dữ liệu giữa các hộ không có quyền truy cập.

Báo cáo tuần: backend tính theo hộ, phòng và tuần bắt đầu thứ Hai theo múi giờ Việt Nam. Response gồm `week_start`, `week_end`, `coverage_ratio`, `by_source` (mỗi dòng có `source_label`, `event_count`, `duration_s`, `pm25_integral_ug_min_m3`), `unclassified_duration_s`, `recommendations`. Tích phân PM theo thời gian là chỉ số môi trường tham khảo, không phải liều cá nhân hay khẳng định quan hệ nhân quả; nếu nhiều nguồn chồng lấn, giữ nhóm `mixed` để tránh đếm đôi. LLM chỉ diễn đạt thống kê đã tính, không tự bịa số liệu hay đưa ra chẩn đoán sức khỏe.

`week_start` và `week_end` là ngày địa phương, đầu tuần kế tiếp là mốc cuối loại trừ. Báo cáo MVP dùng tuần đã kết thúc và trả `home_id`, `room_id` (null nếu tổng hợp cả hộ), `generated_at` (UTC). Backend chọn một node tham chiếu mỗi phòng cho cả kỳ báo cáo. `coverage_ratio` lấy số giây có PM2.5 hợp lệ chia số giây dự kiến theo lịch thu của các node tham chiếu, null nếu chưa có lịch. Tổng hợp cả hộ cộng thời gian đo theo phòng, nên hai phòng cùng đo đóng góp hai khoảng thời gian. Với gói 1 Hz, tích phân cộng `pm25 / 60` cho mỗi giây hợp lệ đã quy về một mẫu mỗi phòng. Bỏ khoảng mất dữ liệu, chỉ tính nguồn trong khoảng event, và dồn khoảng chồng lấn giữa nhiều nguồn vào `mixed`. `event_count` đếm event phân loại theo dự đoán ML/rule cuối (`unknown` nếu thiếu), lấy các event có giao với tuần. `unclassified_duration_s` là thời lượng event quy về `unknown`. `recommendations` là mảng chuỗi, mặc định rỗng khi LLM chưa sẵn sàng. Tuần chưa có báo cáo trả 404/`NO_REPORT`.

## 3. Danh sách nhãn nguồn phát thải

| Mã lớp cố định | Tên hiển thị | Phạm vi |
|---|---|---|
| incense | Thắp hương | Hoạt động thắp hương thông thường |
| frying | Chiên xào | Nấu ăn bằng dầu/mỡ |
| boiling | Nấu canh / luộc | Nấu ăn có hơi nước |
| mosquito_incense | Hương muỗi | Hoạt động sử dụng thông thường |
| cleaning | Hóa chất tẩy rửa | Hoạt động vệ sinh thông thường |
| occupied_room | Đông người / bí phòng | Nhiều người trong phòng, thông khí hạn chế được ghi nhận tự nhiên |
| outdoor_inflow | Ô nhiễm ngoài trời tràn vào | Sự kiện có ngữ cảnh phù hợp, cần xác nhận nếu có thể |
| background | Mức nền | Khoảng không ghi nhận sự kiện; dùng đánh giá phát hiện |
| unknown | Không xác định | Không đủ bằng chứng để chọn một lớp |
| mixed | Nhiều nguồn đồng thời | Có nhiều nguồn hoặc nhãn chồng lấn |

7 lớp đầu là các lớp phân loại nguồn chính theo đề cương. `background` dùng cho detection, còn `unknown` và `mixed` dùng cho xử lý bất định và đánh giá riêng, không gộp vào 7 lớp chính khi báo cáo Macro-F1 trừ khi mô tả rõ giao thức đánh giá.

Quy tắc gán nhãn:

- Telegram cho người dùng chọn nhãn bằng tên tiếng Việt, backend lưu mã lớp tiếng Anh cố định.
- Mỗi phiên có thời điểm bắt đầu/kết thúc và chất lượng nhãn; không ép chọn lớp nếu không chắc chắn.
- Các hoạt động chồng lấn lưu phiên riêng; không tự động coi dự đoán là nhãn thật.
- Nhãn `outdoor_inflow` cần thông tin ngữ cảnh hỗ trợ, không suy ra chắc chắn chỉ từ một cảm biến trong nhà.
- Không đưa nhãn, thông tin riêng tư hoặc dữ liệu tương lai vào đầu vào dự đoán tại mốc nhận diện sớm.

## 4. Checklist triển khai song song

| Module | Việc có thể làm ngay | Kiểm thử bàn giao |
|---|---|---|
| IoT | Sinh JSON đúng schema, firmware, MQTT | Backend nhận gói và phân biệt gói trùng/khởi động lại |
| Backend | Tạo DB, MQTT subscriber, REST API và bot với mock | API trả đúng kiểu dữ liệu; kiểm tra trường thiếu, quyền và thời gian |
| ML | Tạo fixture giả lập, feature pipeline, baseline và đánh giá | Nhận readings, trả đúng event/prediction ở 30/60/120 giây |
| LLM & dashboard | Mock API, hiển thị nhãn và confidence, review mơ hồ | UI không lỗi khi `null`; LLM trả mã nhãn hợp lệ và không ghi đè ML |

Xem [phân công thư mục và ranh giới bàn giao](TEAM_WORKFLOW.md) và [schema/fixture dùng chung](../contracts/README.md). Các module phát triển bằng cùng fixture rồi đổi sang MQTT/API thật khi tích hợp.

## 5. Chuyển từ prototype hiện tại

- Firmware và MQTT ingest chuyển cùng lượt từ `indoor/...` sang `iot/v1/...` và chuyển status chuỗi sang JSON. Trong lab có thể chạy riêng phiên cũ và phiên v1 bằng topic riêng.
- Gói cũ dùng `schema=1`, `ts` Unix giây, `ntp_synced`, `scd_age_ms`, `pm1`, mảng sáu số đếm và `nox_raw`. Firmware v1 (dùng Nova SDS011 + SGP40 + SCD40) chuyển sang `schema_version`, `timestamp`, `time_synced`, `scd40_sample_at`, `sensor_flags.sds011`, `sensor_flags.sgp40`, chỉ gửi hai kênh bụi `pm25`, `pm10` và một kênh khí `voc_raw` (đã loại bỏ `pm1`, `particles_gt_*`, `nox_raw` và `features_v1.nox_raw_delta` khỏi schema v1). Chỉ suy ra thời gian SCD40 từ tuổi mẫu nếu đã có UTC hợp lệ. Kiểm tra mã node duy nhất toàn hệ thống trước khi dùng khóa chống trùng mới.
- Backend tạo `/api/v1/...` song song với API demo. Mã nhãn cũ `mosquito_coil`, `crowded`, `outdoor` lần lượt đổi thành `mosquito_incense`, `occupied_room`, `outdoor_inflow`. Khi chuyển nhãn đã có, giữ nguồn gốc và xử lý `room_id` thiếu bằng quy tắc có thể kiểm chứng.
- [Hướng dẫn prototype](DEVELOPMENT.md) mô tả lệnh và giao diện đang chạy. Mốc tích hợp đầu là một reading v1 đi từ firmware hoặc fixture qua MQTT, lưu đúng một lần và xuất hiện ở `GET /api/v1/readings`.
