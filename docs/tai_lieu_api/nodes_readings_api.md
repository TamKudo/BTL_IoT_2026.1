# Tài liệu API — Hệ thống, Nodes & Readings

> Tham chiếu code: [main.py](../../backend/app/api/main.py), [v1_nodes_readings.py](../../backend/app/api/v1_nodes_readings.py), [nodes_readings.py](../../backend/app/services/nodes_readings.py).

---

## 1. Kiểm tra sức khỏe server
- **Endpoint:** `GET /health`
- **Auth:** Không yêu cầu token.
- **Request:** Không có tham số.
- **Response `200 OK`:**
  ```json
  {"ok": true}
  ```
- **Lỗi có thể trả:** `503 SERVICE_UNAVAILABLE` nếu không truy vấn được SQLite.
- **Logic xử lý:** Thực thi nhanh `SELECT 1` trên SQLite; thành công trả `{"ok": true}`, lỗi ghi log và trả `503`.

---

## 2. Lấy danh sách nút cảm biến
- **Endpoint:** `GET /api/v1/nodes`
- **Auth:** `Authorization: Bearer <token>`
- **Request (Query params — tất cả tùy chọn):**
  - `home_id` (`string`): lọc theo hộ gia đình.
  - `limit` (`int`, `1..500`, mặc định `100`): số lượng bản ghi mỗi trang.
  - `cursor` (`string`): con trỏ lấy trang tiếp theo.
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {"home_id": "H01", "room_id": "R01", "node_id": "N01"}
    ],
    "next_cursor": null
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`.
- **Logic xử lý:**
  1. Xác thực token và giới hạn phạm vi hộ được phép xem (`home_id` ngoài quyền → `403`).
  2. Truy vấn bảng `nodes`, sắp xếp theo `node_id ASC`.
  3. Lấy `limit + 1` dòng để xác định có trang kế tiếp hay không và mã hóa `next_cursor` theo `node_id` cuối trang (kèm digest bộ lọc).

---

## 3. Lấy trạng thái hoạt động của một nút
- **Endpoint:** `GET /api/v1/nodes/{node_id}/status`
- **Auth:** `Authorization: Bearer <token>`
- **Request:** Path param `node_id` (`string`).
- **Response `200 OK`:**
  ```json
  {
    "home_id": "H01",
    "room_id": "R01",
    "node_id": "N01",
    "boot_id": "B001",
    "online": true,
    "last_seen_at": "2026-11-26T01:00:00.120Z",
    "missing_packets": 0,
    "sensor_flags": {
      "pms5003": "ok",
      "sgp41": "ok",
      "scd40": "ok"
    }
  }
  ```
  *(Nếu nút chưa từng gửi bản tin nào: `boot_id`, `last_seen_at`, `sensor_flags` là `null`, `online` là `false`, `missing_packets` là `0`.)*
- **Lỗi có thể trả:** `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND` (nút không tồn tại).
- **Logic xử lý:**
  1. Tìm nút trong `nodes` (`404` nếu không có) và kiểm tra quyền truy cập hộ của nút (`403` nếu khác hộ).
  2. Đọc trạng thái trong `node_status` và tính `online` tại thời điểm gọi (**read-time**):
     - `online = true` chỉ khi `status_state = 'online_confirmed'` và `now - last_seen_at <= 30s`, hoặc `status_state = 'online_pending'` và `now - last_status_at <= 30s`.
     - Các trạng thái `offline` (LWT) hoặc `awaiting_confirm` (retained online lúc restart chờ telemetry) luôn trả `online = false`.

---

## 4. Lấy bản ghi cảm biến mới nhất của một nút
- **Endpoint:** `GET /api/v1/nodes/{node_id}/latest`
- **Auth:** `Authorization: Bearer <token>`
- **Request:** Path param `node_id` (`string`).
- **Response `200 OK`:**
  ```json
  {
    "schema_version": "1.0",
    "home_id": "H01",
    "node_id": "N01",
    "boot_id": "B001",
    "room_id": "R01",
    "seq": 120,
    "uptime_ms": 120000,
    "timestamp": "2026-11-26T01:00:00.000Z",
    "pm1": 8,
    "pm25": 12,
    "pm10": 18,
    "particles_gt_03": 1100,
    "particles_gt_05": 340,
    "particles_gt_10": 90,
    "particles_gt_25": 12,
    "particles_gt_50": 2,
    "particles_gt_100": 0,
    "voc_raw": 25000,
    "nox_raw": 14000,
    "co2": 650,
    "temperature": 25.4,
    "humidity": 62.1,
    "scd40_sample_at": "2026-11-26T00:59:57.000Z",
    "time_synced": true,
    "sensor_flags": {"pms5003": "ok", "sgp41": "ok", "scd40": "ok"},
    "received_at": "2026-11-26T01:00:00.120Z"
  }
  ```
- **Lỗi có thể trả:** `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND` (nút không tồn tại), `404 NO_READING` (nút hợp lệ nhưng chưa có bản ghi đồng bộ giờ nào).
- **Logic xử lý:**
  1. Kiểm tra tồn tại `node_id` (`404 NOT_FOUND`) và quyền truy cập hộ (`403 FORBIDDEN`).
  2. Lấy 1 dòng mới nhất trong `sensor_readings` thỏa `time_synced = 1` theo thứ tự `(timestamp DESC, boot_id DESC, seq DESC)`; bỏ qua gói chưa đồng bộ NTP. Không có dòng nào → trả `404 NO_READING`.

---

## 5. Truy vấn lịch sử bản ghi cảm biến
- **Endpoint:** `GET /api/v1/readings`
- **Auth:** `Authorization: Bearer <token>`
- **Request (Query params — tất cả tùy chọn):**
  - `home_id`, `room_id`, `node_id` (`string`): lọc theo hộ/phòng/nút.
  - `from`, `to` (`string`, ISO 8601 UTC `...Z`): lọc `timestamp` trong nửa khoảng `[from, to)`.
  - `limit` (`int`, `1..500`, mặc định `100`) và `cursor` (`string`).
- **Response `200 OK`:**
  ```json
  {
    "items": [
      { "...định dạng bản ghi giống GET /nodes/{node_id}/latest..." }
    ],
    "next_cursor": null
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR` (sai mốc UTC, `from >= to`, `limit` hoặc `cursor` sai), `401 UNAUTHENTICATED`, `403 FORBIDDEN`.
- **Logic xử lý:**
  1. Kiểm tra quyền hộ, validate `limit` và chuẩn hóa `[from, to)` về UTC 24 ký tự.
  2. Chỉ truy vấn các dòng `time_synced = 1` (tự động loại gói chưa đồng bộ NTP), lọc `timestamp >= from` và `timestamp < to`.
  3. Sắp xếp `(timestamp DESC, node_id DESC, boot_id DESC, seq DESC)` và phân trang bằng keyset cursor 4 khóa `(timestamp, node_id, boot_id, seq) < (...)`.
