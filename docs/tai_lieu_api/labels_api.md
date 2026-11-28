# Tài liệu API — Phiên gán nhãn Ground Truth (Labels — F3)

> Tham chiếu code: [v1_labels.py](../../backend/app/api/v1_labels.py), [labels.py](../../backend/app/services/labels.py), [idempotency.py](../../backend/app/services/idempotency.py).
>
> **10 mã `source_label` hợp lệ:** `incense`, `frying`, `boiling`, `mosquito_incense`, `cleaning`, `occupied_room`, `outdoor_inflow`, `background`, `unknown`, `mixed`.

---

## 1. Tạo phiên gán nhãn mới (bắt đầu hoạt động)
- **Endpoint:** `POST /api/v1/labels`
- **Auth:** `Authorization: Bearer <token>`
- **Header tùy chọn:** `Idempotency-Key: <uuid>` (1–128 ký tự không rỗng, giữ nguyên khi retry chống tạo trùng).
- **Request Body (`application/json`):**
  ```json
  {
    "home_id": "H01",
    "room_id": "R01",
    "source_label": "occupied_room",
    "start_at": "2026-11-26T01:00:00Z",
    "context": {
      "window_open": true,
      "occupancy": 3
    },
    "details": null,
    "label_quality": "confirmed"
  }
  ```
  - `label_quality`: tùy chọn (`"confirmed"` hoặc `"uncertain"`), mặc định `"confirmed"`.
  - `context`: object chứa các khóa tùy chọn `door_open`, `window_open`, `fan_on`, `hood_on` (`boolean | null`) và `occupancy` (`integer >= 0 | null`).
- **Response `201 Created`** *(hoặc `200 OK` nếu retry trùng `Idempotency-Key` và trùng payload)*:
  ```json
  {
    "label_id": "L_87421a9994c94b67",
    "home_id": "H01",
    "room_id": "R01",
    "source_label": "occupied_room",
    "start_at": "2026-11-26T01:00:00.000Z",
    "end_at": null,
    "state": "active",
    "context": {
      "window_open": true,
      "occupancy": 3
    },
    "details": null,
    "label_quality": "confirmed",
    "revision": 1
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND` (hộ chưa đăng ký), `409 CONFLICT` (dùng lại `Idempotency-Key` nhưng khác nội dung).
- **Logic xử lý:**
  1. Kiểm tra quyền truy cập `home_id` (`403`) và kiểm tra hộ tồn tại trong `homes` (`404`).
  2. Chạy trong transaction qua `run_idempotent()` theo `(caller_id, route, idempotency_key)`:
     - Nếu khóa đã tồn tại & cùng hash payload → trả lại response gốc với HTTP `200`.
     - Nếu khóa đã tồn tại & khác hash → trả `409 CONFLICT`.
     - Nếu mới → sinh `label_id`, chuẩn hóa `start_at` sang UTC `.000Z`, lưu `label_sessions` ở trạng thái `active`, `end_at = null`, `revision = 1` (cho phép nhiều phiên `active` đồng thời trong cùng phòng).

---

## 2. Kết thúc, hủy hoặc chỉnh sửa phiên nhãn
- **Endpoint:** `PATCH /api/v1/labels/{label_id}`
- **Auth:** `Authorization: Bearer <token>`
- **Request:** Path param `label_id` (`string`) + Body gồm `revision` (bắt buộc) và **ít nhất 1 trường** cần cập nhật (`source_label`, `start_at`, `end_at`, `state`, `context`, `details`, `label_quality`):
  ```json
  {
    "revision": 1,
    "state": "completed",
    "end_at": "2026-11-26T01:02:00Z"
  }
  ```
- **Response `200 OK`:**
  ```json
  {
    "label_id": "L_87421a9994c94b67",
    "home_id": "H01",
    "room_id": "R01",
    "source_label": "occupied_room",
    "start_at": "2026-11-26T01:00:00.000Z",
    "end_at": "2026-11-26T01:02:00.000Z",
    "state": "completed",
    "context": {
      "window_open": true,
      "occupancy": 3
    },
    "details": null,
    "label_quality": "confirmed",
    "revision": 2
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR` (thiếu trường sửa, `active` có `end_at != null`, hoặc `completed` có `end_at <= start_at`), `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND`, `409 CONFLICT` (sai `revision` hoặc chuyển trạng thái không hợp lệ).
- **Logic xử lý:**
  1. Đọc bản ghi hiện tại (`404`), kiểm tra quyền hộ (`403`) và kiểm tra khóa lạc quan `patch.revision == current_revision` (lệch → `409 CONFLICT`).
  2. Kiểm tra chuyển trạng thái hợp lệ: `active -> active/completed/cancelled`, `completed -> completed/cancelled`; cấm `completed -> active` và cấm sửa sau khi đã `cancelled` (`409 CONFLICT`).
  3. Ghép trường cập nhật: nếu gửi `context` thì **thay toàn bộ object**; các trường vắng mặt giữ giá trị cũ; kiểm tra ràng buộc `start_at`/`end_at` theo trạng thái mới.
  4. Lưu snapshot bản cũ vào `history_json`, tăng `revision = revision + 1`, cập nhật atomic `WHERE label_id = ? AND revision = ?`.
  5. Tự động gọi `sync_event_labels_for_room()` cập nhật lại `detected_events.label_ids_json` cho các sự kiện cùng `(home_id, room_id)` giao với các phiên `completed` + `confirmed`.

---

## 3. Lấy danh sách phiên nhãn theo khoảng thời gian
- **Endpoint:** `GET /api/v1/labels`
- **Auth:** `Authorization: Bearer <token>`
- **Request (Query params — tất cả tùy chọn):**
  - `home_id`, `room_id` (`string`): lọc theo hộ/phòng.
  - `from`, `to` (`string`, ISO 8601 UTC `...Z`): lọc các phiên nhãn có khoảng thời gian **giao** với `[from, to)`.
  - `limit` (`int`, `1..500`, mặc định `100`) và `cursor` (`string`).
- **Response `200 OK`:**
  ```json
  {
    "items": [
      { "...định dạng phiên nhãn giống POST / PATCH /labels..." }
    ],
    "next_cursor": null
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`.
- **Logic xử lý:**
  1. Kiểm tra quyền hộ, validate `limit` và chuẩn hóa `[from, to)` (`from < to`).
  2. Mặc định loại bỏ các phiên đã hủy (`state != 'cancelled'`).
  3. Lọc giao khoảng `[from, to)`: thỏa `end_at IS NULL OR end_at > from` (phiên `active` chưa kết thúc xem như không có giới hạn cuối) và `start_at < to`.
  4. Sắp xếp `(start_at DESC, label_id DESC)` và phân trang bằng keyset cursor 2 khóa `(start_at, label_id) < (?, ?)`.
