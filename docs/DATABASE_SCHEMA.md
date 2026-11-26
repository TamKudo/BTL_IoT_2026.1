# Tài liệu Cơ sở Dữ liệu — Backend v1 (SQLite WAL)

> **Nguồn đối chiếu trực tiếp:** [backend/app/core/schema.sql](../backend/app/core/schema.sql) và [Data_API_Contract.md](Data_API_Contract.md).
>
> **Cấu trúc gồm 9 bảng:** 8 bảng chính theo Mục 1.5 của Contract (`homes`, `nodes`, `sensor_readings`, `node_status`, `label_sessions`, `detected_events`, `predictions`, `weekly_reports`) + 1 bảng kỹ thuật nhỏ (`idempotency_keys`) phục vụ chống tạo trùng khi retry `POST`.

---

## Quy ước chung trong toàn bộ CSDL

- **Chế độ vận hành SQLite:** Bật `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, `PRAGMA synchronous = FULL` (trên file DB thật).
- **Thời gian (Timestamp):** Toàn bộ cột thời gian lưu dạng chuỗi ISO 8601 UTC cố định 24 ký tự `YYYY-MM-DDTHH:MM:SS.sssZ` (ví dụ `2026-11-26T01:00:00.000Z`). Độ dài cố định giúp các phép so sánh `<`, `<=`, `>`, `ORDER BY` trong SQLite chính xác tuyệt đối theo thời gian. Riêng ngày lịch (`week_start`, `week_end`) dùng `YYYY-MM-DD`.
- **Giá trị thiếu / cảm biến lỗi:** Lưu `NULL`, tuyệt đối không thay bằng `0`.
- **Các cột `*_json`:** Lưu chuỗi JSON (object hoặc array) theo đúng cấu trúc trong [v1.schema.json](../contracts/v1.schema.json).
- **10 mã `source_label` hợp lệ:** `incense`, `frying`, `boiling`, `mosquito_incense`, `cleaning`, `occupied_room`, `outdoor_inflow` (7 nguồn chính) + `background`, `unknown`, `mixed`.

```mermaid
erDiagram
    homes ||--o{ nodes : "home_id"
    nodes ||--|| node_status : "node_id"
    nodes ||--o{ sensor_readings : "node_id"
    homes ||--o{ label_sessions : "home_id"
    nodes ||--o{ detected_events : "node_id"
    detected_events ||--o{ predictions : "event_id"
    predictions ||--o{ predictions : "review_of_prediction_id"
    homes ||--o{ weekly_reports : "home_id"
```

---

## 1. Bảng `homes` — Danh sách hộ gia đình ẩn danh

**Ý nghĩa:** Lưu thông tin cơ bản của từng hộ gia đình tham gia thu dữ liệu bằng mã ẩn danh (không lưu địa chỉ hay danh tính cá nhân). Đây là bảng gốc để phân quyền dữ liệu theo hộ (`home_id`).

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `home_id` | `TEXT PRIMARY KEY`, dài 1–64 | Mã định danh ẩn danh của hộ gia đình (ví dụ `H01`). |
| `name` | `TEXT`, có thể `NULL` | Tên hiển thị ngắn gọn / bí danh phục vụ demo (ví dụ `Home 1`), không chứa thông tin riêng tư. |
| `timezone` | `TEXT NOT NULL`, mặc định `'Asia/Ho_Chi_Minh'` | Múi giờ địa phương dùng khi tính tuần báo cáo và hiển thị cho người dùng. |
| `created_at` | `TEXT NOT NULL` | Thời điểm đăng ký hộ vào hệ thống (UTC). |

---

## 2. Bảng `nodes` — Danh sách nút cảm biến ESP32

**Ý nghĩa:** Đăng ký từng nút ESP32 thuộc hộ gia đình nào và đang đặt ở phòng nào. Khi nhận MQTT telemetry/status, Backend đối chiếu với bảng này để đảm bảo nút hợp lệ và đúng `(home_id, room_id)`.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `node_id` | `TEXT PRIMARY KEY`, dài 1–64 | Mã định danh duy nhất toàn hệ thống của nút ESP32 (ví dụ `N01`). |
| `home_id` | `TEXT NOT NULL`, FK → `homes(home_id)` | Mã hộ gia đình đang sở hữu/đặt nút. |
| `room_id` | `TEXT NOT NULL`, dài 1–64 | Mã phòng nơi đặt nút (ví dụ `R01`). |
| `is_reference` | `INTEGER NOT NULL` (`0` hoặc `1`), mặc định `1` | Cờ đánh dấu nút này có phải node tham chiếu của phòng khi tính báo cáo tuần hay không (`1` = có, `0` = không). |
| `created_at` | `TEXT NOT NULL` | Thời điểm đăng ký nút (UTC). |

- **Index:** `idx_nodes_home(home_id, node_id)` — tăng tốc `GET /api/v1/nodes` lọc theo hộ và sắp xếp `node_id ASC`.

---

## 3. Bảng `sensor_readings` — Dữ liệu đo cảm biến mỗi giây (F1, F2)

**Ý nghĩa:** Kho lưu trữ bất biến (raw) toàn bộ bản ghi cảm biến nhận từ ESP32 theo tần số 1 Hz. Bảng này kiêm luôn 2 nhiệm vụ quan trọng của Contract v1:
- **Chống trùng MQTT QoS 1** thông qua khóa chính kết hợp `(node_id, boot_id, seq)`.
- **Cô lập gói chưa đồng bộ NTP** (`time_synced = 0`, `timestamp = NULL`) ngay trong bảng; API `/api/v1/readings`, `/latest` và đầu vào ML chỉ đọc các dòng `time_synced = 1`.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `node_id` | `TEXT NOT NULL`, PK (1/3), FK → `nodes(node_id)` | Mã nút ESP32 gửi gói dữ liệu. |
| `boot_id` | `TEXT NOT NULL`, PK (2/3), dài 1–64 | Mã phiên khởi động của ESP32 (đổi mới mỗi lần reboot). |
| `seq` | `INTEGER NOT NULL`, PK (3/3), `>= 0` | Số thứ tự gói tăng dần từ `0` trong cùng `boot_id`; gói phát lại giữ nguyên `seq`. |
| `home_id` | `TEXT NOT NULL`, FK → `homes(home_id)` | Mã hộ gia đình tại thời điểm ghi nhận. |
| `room_id` | `TEXT NOT NULL`, dài 1–64 | Mã phòng tại thời điểm ghi nhận. |
| `schema_version` | `TEXT NOT NULL` | Phiên bản schema payload (Contract v1 là `'1.0'`). |
| `uptime_ms` | `INTEGER NOT NULL`, `>= 0` | Số mili giây đơn điệu kể từ lúc ESP32 khởi động trong phiên `boot_id` đó. |
| `timestamp` | `TEXT`, có thể `NULL` | Thời điểm ESP32 tạo bản ghi (UTC). Bắt buộc có khi `time_synced = 1`, bắt buộc `NULL` khi `time_synced = 0`. |
| `pm1` | `REAL`, `NULL` hoặc `>= 0` | Nồng độ PM1 (µg/m³, trường atmospheric) từ PMS5003. |
| `pm25` | `REAL`, `NULL` hoặc `>= 0` | Nồng độ PM2.5 (µg/m³, trường atmospheric) từ PMS5003. |
| `pm10` | `REAL`, `NULL` hoặc `>= 0` | Nồng độ PM10 (µg/m³, trường atmospheric) từ PMS5003. |
| `particles_gt_03` | `INTEGER`, `NULL` hoặc `>= 0` | Số hạt tích lũy kích thước `> 0.3 µm` trên 0,1 L khí (PMS5003). |
| `particles_gt_05` | `INTEGER`, `NULL` hoặc `>= 0` | Số hạt tích lũy kích thước `> 0.5 µm` trên 0,1 L khí (PMS5003). |
| `particles_gt_10` | `INTEGER`, `NULL` hoặc `>= 0` | Số hạt tích lũy kích thước `> 1.0 µm` trên 0,1 L khí (PMS5003). |
| `particles_gt_25` | `INTEGER`, `NULL` hoặc `>= 0` | Số hạt tích lũy kích thước `> 2.5 µm` trên 0,1 L khí (PMS5003). |
| `particles_gt_50` | `INTEGER`, `NULL` hoặc `>= 0` | Số hạt tích lũy kích thước `> 5.0 µm` trên 0,1 L khí (PMS5003). |
| `particles_gt_100` | `INTEGER`, `NULL` hoặc `>= 0` | Số hạt tích lũy kích thước `> 10 µm` trên 0,1 L khí (PMS5003). |
| `voc_raw` | `INTEGER`, `NULL` hoặc `>= 0` | Tín hiệu thô VOC (raw ticks) từ SGP41 — không phải ppm/ppb. |
| `nox_raw` | `INTEGER`, `NULL` hoặc `>= 0` | Tín hiệu thô NOx (raw ticks) từ SGP41 — không phải ppm/ppb. |
| `co2` | `REAL`, `NULL` hoặc `>= 0` | Nồng độ CO₂ (ppm) từ SCD40 (chu kỳ cập nhật thật ~5 giây). |
| `temperature` | `REAL`, có thể `NULL` | Nhiệt độ môi trường (°C) từ SCD40. |
| `humidity` | `REAL`, `NULL` hoặc `0..100` | Độ ẩm tương đối (%RH) từ SCD40. |
| `scd40_sample_at` | `TEXT`, có thể `NULL` | Thời điểm tạo mẫu SCD40 gần nhất (UTC) để biết tuổi mẫu CO₂ khi gói 1 Hz lặp lại số đo. Luôn `<= timestamp`. |
| `time_synced` | `INTEGER NOT NULL` (`0` hoặc `1`) | Trạng thái đồng bộ giờ NTP: `1` = đã đồng bộ (dùng cho API & ML), `0` = chưa đồng bộ (cô lập quarantine). |
| `sensor_flags_json` | `TEXT NOT NULL` | JSON trạng thái 3 cảm biến: `{"pms5003":"ok","sgp41":"ok","scd40":"ok"}` (`ok`/`warming_up`/`stale`/`error`). |
| `received_at` | `TEXT NOT NULL` | Thời điểm Backend nhận và lưu bản ghi (UTC). |
| `payload_hash` | `TEXT NOT NULL` | Mã băm SHA-256 của payload gốc, dùng kiểm tra xung đột khi gặp trùng khóa `(node_id, boot_id, seq)` nhưng khác nội dung. |

- **Ràng buộc `CHECK` cấp bảng:**
  - `(time_synced = 1 AND timestamp IS NOT NULL) OR (time_synced = 0 AND timestamp IS NULL AND scd40_sample_at IS NULL)`.
  - `scd40_sample_at <= timestamp` khi cả hai khác `NULL`.
- **Indexes:**
  - `idx_readings_cursor(time_synced, timestamp DESC, node_id DESC, boot_id DESC, seq DESC)` — phục vụ phân trang cursor `GET /api/v1/readings`.
  - `idx_readings_node_latest(node_id, time_synced, timestamp DESC, boot_id DESC, seq DESC)` — phục vụ `GET /api/v1/nodes/{node_id}/latest`.
  - `idx_readings_home_room_time(home_id, room_id, time_synced, timestamp DESC)` — phục vụ lọc theo hộ/phòng và tính báo cáo tuần.

---

## 4. Bảng `node_status` — Trạng thái hoạt động & mất gói của nút (F2, F8)

**Ý nghĩa:** Theo dõi tình trạng sống/chết (`online`/`offline` qua LWT và ngưỡng 30 giây), cờ lỗi cảm biến gần nhất, số gói tin bị thiếu trong phiên boot hiện tại và danh sách `boot_id` cũ để chống gói trễ từ boot trước ghi đè trạng thái hiện tại. Phục vụ trực tiếp `GET /api/v1/nodes/{node_id}/status`.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `node_id` | `TEXT PRIMARY KEY`, FK → `nodes(node_id)` | Mã nút ESP32 (mỗi nút đúng 1 dòng trạng thái hiện hành). |
| `home_id` | `TEXT NOT NULL`, FK → `homes(home_id)` | Mã hộ gia đình của nút. |
| `room_id` | `TEXT NOT NULL` | Mã phòng của nút. |
| `boot_id` | `TEXT`, có thể `NULL` | Mã phiên khởi động hiện tại của nút (`NULL` nếu nút chưa từng gửi bản tin nào). |
| `status_state` | `TEXT NOT NULL`, mặc định `'offline'` | Máy trạng thái nội bộ: `'offline'` (mất kết nối/LWT), `'awaiting_confirm'` (nhận retained online lúc backend vừa khởi động lại, chờ telemetry xác nhận), `'online_pending'` (nhận status online mới), `'online_confirmed'` (đã nhận telemetry mới của boot hiện tại). |
| `last_seen_at` | `TEXT`, có thể `NULL` | Thời điểm cuối cùng Backend nhận được telemetry mới của `boot_id` hiện tại (UTC). |
| `last_status_at` | `TEXT`, có thể `NULL` | Thời điểm cuối cùng nhận thông báo MQTT `/status` `online=true` không retain (UTC), dùng xét timeout 30 giây khi node mới kết nối. |
| `max_seq` | `INTEGER NOT NULL`, mặc định `-1` | Số `seq` lớn nhất đã nhận được trong `boot_id` hiện tại (`-1` khi chưa có gói nào). |
| `received_count` | `INTEGER NOT NULL`, `>= 0`, mặc định `0` | Tổng số gói duy nhất đã nhận được (gồm cả synced và unsynced) trong `boot_id` hiện tại. |
| `missing_packets` | `INTEGER NOT NULL`, `>= 0`, mặc định `0` | Số gói bị thiếu trong `boot_id` hiện tại, tính bằng `(max_seq + 1) - received_count` (tự giảm khi gói muộn về bù). |
| `sensor_flags_json` | `TEXT`, có thể `NULL` | Trạng thái 3 cảm biến từ bản ghi telemetry gần nhất của boot hiện tại (`NULL` nếu chưa có mẫu). |
| `known_boot_ids_json` | `TEXT NOT NULL`, mặc định `'[]'` | Mảng JSON các `boot_id` cũ đã biết trước đây để chặn gói/status từ boot cũ ghi đè boot hiện tại. |
| `updated_at` | `TEXT NOT NULL` | Thời điểm dòng trạng thái được cập nhật lần cuối (UTC). |

---

## 5. Bảng `label_sessions` — Phiên gán nhãn thực tế từ Telegram (F3)

**Ý nghĩa:** Lưu dữ liệu **ground truth** do người dùng khai báo qua Telegram Bot (bắt đầu/kết thúc hoạt động, loại nguồn, ngữ cảnh phòng). Hoàn toàn tách biệt với dự đoán ML/LLM và hỗ trợ khóa lạc quan `revision` để chống ghi đè khi chỉnh sửa.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `label_id` | `TEXT PRIMARY KEY`, dài 1–64 | ID duy nhất của phiên nhãn do Backend sinh (ví dụ `L001` hoặc `L_<hex>`). |
| `home_id` | `TEXT NOT NULL`, FK → `homes(home_id)` | Mã hộ gia đình nơi diễn ra hoạt động. |
| `room_id` | `TEXT NOT NULL`, dài 1–64 | Mã phòng nơi diễn ra hoạt động. |
| `source_label` | `TEXT NOT NULL`, thuộc 10 mã lớp v1 | Loại nguồn phát thải người dùng chọn (lưu mã tiếng Anh cố định). |
| `start_at` | `TEXT NOT NULL` | Thời điểm bắt đầu hoạt động (UTC). |
| `end_at` | `TEXT`, có thể `NULL` | Thời điểm kết thúc hoạt động (UTC). Bắt buộc `NULL` khi `state='active'`, bắt buộc `> start_at` khi `state='completed'`. |
| `state` | `TEXT NOT NULL` (`'active'`, `'completed'`, `'cancelled'`) | Trạng thái phiên nhãn: đang diễn ra, đã kết thúc, hoặc đã hủy (API `GET /labels` mặc định ẩn `cancelled`). |
| `context_json` | `TEXT NOT NULL` | JSON ngữ cảnh phòng: `door_open`, `window_open`, `fan_on`, `hood_on` (boolean/null), `occupancy` (integer >= 0 / null). |
| `details` | `TEXT`, có thể `NULL` | Ghi chú mô tả thêm về hoạt động sinh hoạt thông thường (không chứa thông tin định danh cá nhân). |
| `label_quality` | `TEXT NOT NULL` (`'confirmed'`, `'uncertain'`), mặc định `'confirmed'` | Mức độ chắc chắn của nhãn do người dùng đánh giá. Chỉ phiên `completed` + `confirmed` mới được ghép ground truth cho event. |
| `revision` | `INTEGER NOT NULL`, `>= 1`, mặc định `1` | Số phiên bản bản ghi, tăng `+1` sau mỗi lần `PATCH` thành công; gửi `revision` cũ sẽ bị từ chối với lỗi `409 CONFLICT`. |
| `history_json` | `TEXT NOT NULL`, mặc định `'[]'` | Mảng JSON lưu lịch sử các snapshot trước khi chỉnh sửa để truy vết dataset. |
| `created_at` | `TEXT NOT NULL` | Thời điểm tạo phiên nhãn (UTC). |
| `updated_at` | `TEXT NOT NULL` | Thời điểm sửa đổi gần nhất (UTC). |

- **Index:** `idx_labels_query(home_id, room_id, start_at DESC, label_id DESC)` — phục vụ truy vấn khoảng thời gian và phân trang cursor `GET /api/v1/labels`.

---

## 6. Bảng `detected_events` — Sự kiện phát thải do ML phát hiện (F4, F5, F8)

**Ý nghĩa:** Lưu các sự kiện tăng bất thường của không khí do module ML (`ml/`) phát hiện trên một nút, kèm snapshot đặc trưng `features_v1` mới nhất, danh sách nhãn ground truth liên kết và con trỏ tới dự đoán mới nhất để Dashboard hiển thị nhanh.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `event_id` | `TEXT PRIMARY KEY`, dài 1–64 | ID duy nhất của sự kiện (ví dụ `E001` hoặc `E_<hex>`). |
| `home_id` | `TEXT NOT NULL`, FK → `homes(home_id)` | Mã hộ gia đình xảy ra sự kiện. |
| `room_id` | `TEXT NOT NULL`, dài 1–64 | Mã phòng xảy ra sự kiện. |
| `node_id` | `TEXT NOT NULL`, FK → `nodes(node_id)` | Mã nút ESP32 phát hiện sự kiện. |
| `start_at` | `TEXT NOT NULL` | Thời điểm bắt đầu sự kiện ước lượng (UTC). |
| `detected_at` | `TEXT NOT NULL`, `>= start_at` | Thời điểm detector thực sự ra quyết định mở sự kiện (UTC) — dùng làm mốc tính các cửa sổ realtime 30/60/120 giây. |
| `end_at` | `TEXT`, có thể `NULL` | Thời điểm kết thúc sự kiện (UTC). Bắt buộc `NULL` khi `status='ongoing'`, bắt buộc `>= detected_at` khi `status='closed'`. |
| `status` | `TEXT NOT NULL` (`'ongoing'`, `'closed'`), mặc định `'ongoing'` | Trạng thái sự kiện đang diễn ra hay đã đóng (khi đã `closed` không được mở lại). |
| `feature_version` | `TEXT NOT NULL`, mặc định `'features_v1'` | Phiên bản bộ đặc trưng sử dụng cho sự kiện. |
| `features_json` | `TEXT`, có thể `NULL` | JSON snapshot đặc trưng mới nhất dạng `{"as_of": "...", "values": {...12 đặc trưng...}}` (`NULL` nếu mới mở event chưa tính). |
| `features_as_of` | `TEXT`, có thể `NULL` | Mốc `as_of` của `features_json` hiện tại, dùng kiểm tra và từ chối (`409`) nếu có cập nhật snapshot cũ hơn. |
| `label_ids_json` | `TEXT NOT NULL`, mặc định `'[]'` | Mảng JSON các `label_id` (`completed` & `confirmed` cùng hộ/phòng) có khoảng thời gian giao với sự kiện. |
| `latest_prediction_id` | `TEXT`, có thể `NULL` | ID dự đoán mới nhất của sự kiện (theo `as_of` lớn nhất và thứ tự lưu khi bằng nhau) để trả nhanh `latest_prediction` trong `GET /api/v1/events`. |
| `latest_source_label` | `TEXT`, có thể `NULL` | Mã nguồn của `latest_prediction_id`, giúp lọc nhanh `GET /api/v1/events?source_label=...`. |
| `created_at` | `TEXT NOT NULL` | Thời điểm tạo bản ghi sự kiện (UTC). |
| `updated_at` | `TEXT NOT NULL` | Thời điểm cập nhật gần nhất (UTC). |

- **Indexes:**
  - `idx_events_query(home_id, room_id, start_at DESC, event_id DESC)` — phục vụ phân trang cursor `GET /api/v1/events`.
  - `idx_events_source(latest_source_label, start_at DESC, event_id DESC)` — phục vụ lọc danh sách sự kiện theo `source_label`.

---

## 7. Bảng `predictions` — Kết quả phân loại ML & rà soát LLM (F5, F6)

**Ý nghĩa:** Lưu toàn bộ lịch sử dự đoán theo từng mốc quan sát (`30s`, `60s`, `120s`, và kết quả cuối `NULL`) của mỗi sự kiện. Giữ **độc lập hoàn toàn** kết quả ML gốc (`rule`/`rf`/`xgb`) với kết quả review của LLM (`llm`, liên kết qua `review_of_prediction_id`) để đánh giá so sánh công bằng.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `seq_order` | `INTEGER PRIMARY KEY AUTOINCREMENT` | Số thứ tự lưu tăng đơn điệu nội bộ, dùng phá hòa thứ tự khi hai dự đoán (vd ML gốc và LLM review) có cùng mốc `as_of`. |
| `prediction_id` | `TEXT NOT NULL UNIQUE`, dài 1–64 | ID công khai duy nhất của dự đoán (ví dụ `P001` hoặc `P_<hex>`). |
| `event_id` | `TEXT NOT NULL`, FK → `detected_events(event_id)` | Sự kiện mà dự đoán này thuộc về. |
| `window_s` | `INTEGER`, `NULL` hoặc `30`/`60`/`120` | Cửa sổ dự đoán sớm tính từ `detected_at` (`30`, `60`, `120` giây) hoặc `NULL` đối với kết quả cuối sau khi đóng sự kiện. |
| `as_of` | `TEXT NOT NULL` | Mốc thời gian quan sát dữ liệu của dự đoán (UTC) — chỉ dùng dữ liệu tới thời điểm này. |
| `feature_version` | `TEXT NOT NULL`, mặc định `'features_v1'` | Phiên bản bộ đặc trưng tạo ra dự đoán. |
| `features_json` | `TEXT NOT NULL` | Bản sao snapshot `features` tại đúng mốc `as_of` để truy vết tái lập dự đoán. |
| `source_label` | `TEXT NOT NULL`, thuộc 10 mã lớp v1 | Nguồn phát thải được dự đoán (hoặc `unknown`/`mixed`). |
| `confidence` | `REAL`, `NULL` hoặc `0..1` | Độ tin cậy dự đoán. Với `method = 'llm'` bắt buộc là `NULL`; với ML có thể là `NULL` nếu chưa hiệu chỉnh xác suất. |
| `model_version` | `TEXT NOT NULL`, dài 1–64 | Phiên bản mô hình/bộ luật tạo dự đoán (ví dụ `rule-v1`, `rf-v1`, `review-v1`). |
| `method` | `TEXT NOT NULL` (`'rule'`, `'rf'`, `'xgb'`, `'llm'`) | Phương pháp tạo dự đoán. |
| `decision_status` | `TEXT NOT NULL` (`'accepted'`, `'uncertain'`, `'mixed'`) | Trạng thái kết luận: chấp nhận, chưa chắc chắn (có thể kích hoạt LLM review), hoặc nhiều nguồn chồng lấn. |
| `review_of_prediction_id` | `TEXT`, FK → `predictions(prediction_id)` | ID của dự đoán ML gốc được rà soát. Bắt buộc có khi `method = 'llm'`, bắt buộc `NULL` với `rule`/`rf`/`xgb`. |
| `explanation` | `TEXT`, có thể `NULL` | Giải thích ngắn gọn của LLM cho kết quả rà soát (bắt buộc khác `NULL` khi `method = 'llm'`). |
| `follow_up_question` | `TEXT`, có thể `NULL` | Câu hỏi xác nhận do LLM đề xuất để Bot gửi hỏi người dùng khi còn mơ hồ. |
| `user_confirmation_json` | `TEXT`, có thể `NULL` | Phản hồi của người dùng qua Telegram trả lời cho `follow_up_question` (lưu tách riêng khỏi ground truth `label_sessions`). |
| `created_at` | `TEXT NOT NULL` | Thời điểm lưu dự đoán vào DB (UTC). |

- **Index:** `idx_predictions_event(event_id, as_of ASC, seq_order ASC)` — tải danh sách `predictions` theo đúng thứ tự thời gian trong `GET /api/v1/events/{event_id}`.

---

## 8. Bảng `weekly_reports` — Báo cáo thống kê môi trường theo tuần (F7)

**Ý nghĩa:** Lưu kết quả thống kê tổng hợp theo tuần lịch địa phương (Thứ Hai → Thứ Hai kế tiếp theo `Asia/Ho_Chi_Minh`) cho từng phòng hoặc tổng hợp cả hộ gia đình, kèm mảng khuyến nghị do LLM diễn đạt. Phục vụ `GET /api/v1/reports/weekly`.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `home_id` | `TEXT NOT NULL`, PK (1/3), FK → `homes(home_id)` | Mã hộ gia đình của báo cáo. |
| `room_scope` | `TEXT NOT NULL`, PK (2/3) | Khóa phụ bảo đảm tính duy nhất trên SQLite: nhận giá trị `'__ALL__'` khi `room_id IS NULL` (báo cáo cả hộ), hoặc bằng đúng `room_id` khi báo cáo từng phòng. |
| `week_start` | `TEXT NOT NULL`, PK (3/3) | Ngày bắt đầu tuần (Thứ Hai địa phương, định dạng `YYYY-MM-DD`). |
| `room_id` | `TEXT`, có thể `NULL` | Mã phòng nếu là báo cáo riêng 1 phòng; `NULL` nếu là báo cáo tổng hợp cả hộ gia đình. |
| `week_end` | `TEXT NOT NULL` | Ngày đầu tuần kế tiếp (mốc loại trừ, định dạng `YYYY-MM-DD`, tức `week_start + 7 ngày`). |
| `generated_at` | `TEXT NOT NULL` | Thời điểm sinh báo cáo (UTC). |
| `coverage_ratio` | `REAL`, `NULL` hoặc `0..1` | Tỷ lệ độ phủ dữ liệu (số giây có PM2.5 hợp lệ / số giây dự kiến theo lịch thu); `NULL` nếu chưa khai báo lịch thu. |
| `by_source_json` | `TEXT NOT NULL` | Mảng JSON thống kê theo từng nguồn: mỗi phần tử gồm `source_label`, `event_count`, `duration_s`, `pm25_integral_ug_min_m3`. |
| `unclassified_duration_s` | `REAL NOT NULL`, `>= 0` | Tổng thời lượng (giây) của các sự kiện quy về `unknown` trong tuần. |
| `recommendations_json` | `TEXT NOT NULL` | Mảng chuỗi JSON các nhận xét/khuyến nghị do LLM diễn đạt từ số liệu đã tính (mặc định `[]` nếu LLM chưa sẵn sàng). |

---

## 9. Bảng `idempotency_keys` — Bảng kỹ thuật chống tạo trùng khi retry `POST`

**Ý nghĩa:** Hỗ trợ cơ chế `Idempotency-Key` bắt buộc ở Mục 2.3 Contract cho các lệnh tạo mới (`POST /api/v1/labels`, `POST /internal/v1/events`, `POST /internal/v1/events/{event_id}/predictions`). Nếu client/Bot/ML gửi lại cùng yêu cầu do lỗi mạng, Backend trả lại đúng kết quả cũ (HTTP `200`) thay vì tạo ra bản ghi thứ hai, và báo lỗi `409 CONFLICT` nếu cùng khóa nhưng khác nội dung payload.

| Cột | Kiểu & Ràng buộc | Ý nghĩa |
|---|---|---|
| `caller_id` | `TEXT NOT NULL`, PK (1/3) | Định danh bên gọi (lấy từ `token_id` của Bearer token hoặc caller nội bộ). |
| `route_key` | `TEXT NOT NULL`, PK (2/3) | Tuyến đầy đủ của thao tác (ví dụ `POST /internal/v1/events/E001/predictions`). |
| `idempotency_key` | `TEXT NOT NULL`, PK (3/3) | Chuỗi khóa duy nhất (UUID) do caller gửi trong header `Idempotency-Key`. |
| `request_hash` | `TEXT NOT NULL` | Mã băm SHA-256 của request payload chuẩn hóa, dùng kiểm tra retry có trùng nội dung gốc hay không. |
| `response_body_json` | `TEXT NOT NULL` | Nội dung JSON response của lần tạo ban đầu để trả lại y nguyên khi retry hợp lệ. |
| `created_at` | `TEXT NOT NULL` | Thời điểm lưu khóa (UTC). |
