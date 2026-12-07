# Tài liệu API — Sự kiện phát thải, Báo cáo tuần & Internal ML/LLM (F4–F8)

> Tham chiếu code: [v1_events_reports.py](../../backend/app/api/v1_events_reports.py), [internal_v1.py](../../backend/app/api/internal_v1.py), [events.py](../../backend/app/services/events.py), [llm_review.py](../../backend/app/services/llm_review.py), [reports.py](../../backend/app/services/reports.py).
>
> **Phân quyền:**
> - Các endpoint `/api/v1/*` dùng cho Frontend/Bot (lọc theo quyền hộ của token).
> - Các endpoint `/internal/v1/*` chỉ dành cho dịch vụ nội bộ (ML/LLM worker) với token có vai trò **`service`** hoặc **`admin`** (token `user`/`bot` sẽ bị chặn với `403 FORBIDDEN`).

---

## Phần A — Public API (`/api/v1/*`)

### 1. Lấy danh sách sự kiện phát thải
- **Endpoint:** `GET /api/v1/events`
- **Auth:** `Authorization: Bearer <token>`
- **Request (Query params — tất cả tùy chọn):**
  - `home_id`, `room_id` (`string`): lọc theo hộ/phòng.
  - `from`, `to` (`string`, ISO 8601 UTC `...Z`): lọc các sự kiện có khoảng thời gian **giao** với `[from, to)`.
  - `source_label` (`string`): lọc theo nhãn dự đoán mới nhất (`latest_source_label`, thuộc 10 mã hợp lệ).
  - `limit` (`int`, `1..500`, mặc định `100`) và `cursor` (`string`).
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {
        "event_id": "E_9f1b2c3d4e5f6a7b",
        "home_id": "H01",
        "room_id": "R01",
        "node_id": "N01",
        "start_at": "2026-11-26T01:00:00.000Z",
        "detected_at": "2026-11-26T01:00:03.000Z",
        "feature_version": "features_v1",
        "status": "closed",
        "end_at": "2026-11-26T01:02:00.000Z",
        "label_ids": ["L_87421a9994c94b67"],
        "latest_prediction": {
          "prediction_id": "P_3c4d5e6f7a8b9c0d",
          "event_id": "E_9f1b2c3d4e5f6a7b",
          "window_s": null,
          "as_of": "2026-11-26T01:02:00.000Z",
          "feature_version": "features_v1",
          "features": { "as_of": "2026-11-26T01:02:00.000Z", "values": { "...": "..." } },
          "source_label": "unknown",
          "confidence": null,
          "model_version": "rf-v1",
          "method": "rf",
          "decision_status": "uncertain",
          "review_of_prediction_id": null
        }
      }
    ],
    "next_cursor": null
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`.
- **Logic xử lý:**
  1. Kiểm tra quyền hộ (`403`), validate `source_label`, `limit` và khoảng `[from, to)` (`from < to`).
  2. Lọc giao khoảng (`end_at IS NULL OR end_at > from`, `start_at < to`) và theo `latest_source_label` nếu có.
  3. Sắp xếp `(start_at DESC, event_id DESC)`, phân trang bằng keyset cursor 2 khóa `(start_at, event_id) < (?, ?)`, đồng thời nạp kèm `latest_prediction` cho từng sự kiện trong trang.

---

### 2. Xem chi tiết 1 sự kiện và lịch sử dự đoán
- **Endpoint:** `GET /api/v1/events/{event_id}`
- **Auth:** `Authorization: Bearer <token>`
- **Request:** Path param `event_id` (`string`).
- **Response `200 OK`:**
  ```json
  {
    "event_id": "E_9f1b2c3d4e5f6a7b",
    "home_id": "H01",
    "room_id": "R01",
    "node_id": "N01",
    "start_at": "2026-11-26T01:00:00.000Z",
    "detected_at": "2026-11-26T01:00:03.000Z",
    "feature_version": "features_v1",
    "status": "closed",
    "end_at": "2026-11-26T01:02:00.000Z",
    "features": {
      "as_of": "2026-11-26T01:02:00.000Z",
      "values": {
        "pm25_peak": 39,
        "pm25_delta": 27,
        "pm25_slope": 0.42,
        "pm10_peak": 46,
        "pm25_pm10_ratio": 0.85,
        "voc_raw_delta": 230,
        "co2_delta": 180,
        "temperature_delta": 0.5,
        "humidity_delta": 0.9,
        "duration_s": 120,
        "valid_sample_ratio": 0.97
      }
    },
    "label_ids": ["L_87421a9994c94b67"],
    "predictions": [
      { "method": "rf", "window_s": 60, "source_label": "occupied_room", "confidence": 0.72, "...": "..." },
      { "method": "llm", "window_s": 60, "source_label": "unknown", "confidence": null, "review_of_prediction_id": "P_...", "explanation": "...", "follow_up_question": "...", "...": "..." },
      { "method": "rf", "window_s": null, "source_label": "unknown", "confidence": null, "...": "..." }
    ]
  }
  ```
- **Lỗi có thể trả:** `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND`.
- **Logic xử lý:**
  1. Tìm bản ghi trong `detected_events` (`404`) và kiểm tra quyền truy cập `home_id` (`403`).
  2. Lấy toàn bộ bản ghi `predictions` của sự kiện sắp tăng dần theo `(as_of ASC, seq_order ASC)` — giữ nguyên cả kết quả ML/rule lẫn bản review của LLM (không ghi đè lẫn nhau).

---

### 3. Lấy báo cáo phơi nhiễm theo tuần
- **Endpoint:** `GET /api/v1/reports/weekly`
- **Auth:** `Authorization: Bearer <token>`
- **Request (Query params):**
  - `home_id` (`string`, **bắt buộc**): mã hộ gia đình.
  - `week_start` (`string`, **bắt buộc**, định dạng `YYYY-MM-DD`): phải là ngày **Thứ Hai** theo lịch địa phương (ví dụ `2026-11-23`).
  - `room_id` (`string`, tùy chọn): truyền để lấy báo cáo theo phòng; bỏ trống để lấy báo cáo tổng hợp toàn hộ (`room_id: null`).
- **Response `200 OK`:**
  ```json
  {
    "home_id": "H01",
    "room_id": "R01",
    "week_start": "2026-11-23",
    "week_end": "2026-11-30",
    "generated_at": "2026-11-30T01:00:00.000Z",
    "coverage_ratio": 0.8,
    "by_source": [
      {
        "source_label": "unknown",
        "event_count": 1,
        "duration_s": 120,
        "pm25_integral_ug_min_m3": 54
      }
    ],
    "unclassified_duration_s": 120,
    "recommendations": []
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR` (sai định dạng ngày hoặc không phải Thứ Hai), `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NO_REPORT` (chưa có báo cáo cho tuần/phạm vi yêu cầu).
- **Logic xử lý:**
  1. Kiểm tra quyền hộ (`403`) và xác thực `week_start` là ngày lịch hợp lệ rơi vào Thứ Hai (`400`).
  2. Quy đổi `room_id = null` thành khóa nội bộ `room_scope = "__ALL__"`, truy vấn bảng `weekly_reports` theo `(home_id, room_scope, week_start)`; không tìm thấy trả `404 NO_REPORT`.

---

### 3A. Lưu phản hồi xác nhận câu hỏi LLM từ người dùng (F6 — Bot/LLM)
- **Endpoint:** `POST /api/v1/predictions/{prediction_id}/confirmation`
- **Auth:** `Authorization: Bearer <token>` (kiểm tra quyền truy cập `home_id` của sự kiện chứa dự đoán).
- **Header tùy chọn:** `Idempotency-Key: <uuid>` (1–128 ký tự, chống bấm đúp nút trên Telegram).
- **Request Body:**
  - `answer` (**bắt buộc**, `integer >= 0 | boolean | string` 1–200 ký tự không rỗng): hỗ trợ trực tiếp nút gợi ý khoảng (`"1-3"`, `"4-6"`, `"7-10"`, `">10"`), số nguyên cụ thể (`4`, `0`), nút Có/Không (`true`, `false`), hoặc mã nguồn (`"frying"`).
  - `confirmed_source_label` (`SourceLabel | null`, tùy chọn, mặc định `null`): mã nguồn trong 10 lớp v1 nếu người dùng xác nhận nguồn.
  - `context_patch` (`ContextModel | null`, tùy chọn, mặc định `null`): ngữ cảnh có cấu trúc trích từ câu trả lời (`door_open`, `window_open`, `fan_on`, `hood_on`, `occupancy`). Khi người dùng chỉ bấm nút khoảng (vd `"4-6"`), để trống thay vì bịa 1 số `occupancy` cố định.
  - `answered_at` (`string | null`, tùy chọn, ISO 8601 UTC `...Z`): bỏ trống thì Backend tự điền thời điểm UTC hiện tại.
  - *Không gửi trường thừa hay PII (`chat_id`, tên hộ) — schema strict sẽ từ chối với `400 VALIDATION_ERROR`.*

  Ví dụ (người dùng bấm nút gợi ý khoảng trên Telegram):
  ```json
  {
    "answer": "4-6"
  }
  ```
  Ví dụ (người dùng nhập số cụ thể kèm ngữ cảnh):
  ```json
  {
    "answer": 4,
    "confirmed_source_label": "occupied_room",
    "context_patch": {"occupancy": 4, "window_open": false},
    "answered_at": "2026-11-26T01:02:15Z"
  }
  ```
- **Response `201 Created`** *(hoặc `200 OK` nếu retry trùng `Idempotency-Key` & trùng payload)*:
  ```json
  {
    "prediction_id": "P_1a2b3c4d5e6f7a8b",
    "event_id": "E_9f1b2c3d4e5f6a7b",
    "confirmation": {
      "answer": 4,
      "confirmed_source_label": "occupied_room",
      "context_patch": {"occupancy": 4, "window_open": false},
      "answered_at": "2026-11-26T01:02:15.000Z",
      "recorded_at": "2026-11-26T01:02:15.120Z"
    }
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR` (sai kiểu `answer`, gửi trường thừa, hoặc dự đoán không phải `method="llm"` / không có `follow_up_question`), `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND` (không thấy `prediction_id`), `409 CONFLICT` (dự đoán đã được xác nhận trước đó hoặc trùng `Idempotency-Key` nhưng khác payload).
- **Logic xử lý:**
  1. Tìm `prediction_id` kèm `detected_events.home_id` (`404`), kiểm tra quyền hộ (`403`) và kiểm tra `method = "llm"` có `follow_up_question` khác rỗng (`400`).
  2. Chạy trong transaction qua `run_idempotent()`: chỉ ghi vào cột `predictions.user_confirmation_json`, **không** ghi đè `predictions.source_label`, **không** chạm `label_sessions` (ground truth) và **không** thêm trường lạ vào `GET /api/v1/events/{event_id}` để giữ nguyên tương thích `contracts/v1.schema.json`.

---

### 3B. Đọc lại phản hồi xác nhận câu hỏi LLM của một dự đoán
- **Endpoint:** `GET /api/v1/predictions/{prediction_id}/confirmation`
- **Auth:** `Authorization: Bearer <token>` (kiểm tra quyền truy cập `home_id`).
- **Response `200 OK`:**
  ```json
  {
    "prediction_id": "P_1a2b3c4d5e6f7a8b",
    "event_id": "E_9f1b2c3d4e5f6a7b",
    "confirmation": null
  }
  ```
  *(Khi đã có phản hồi, `confirmation` trả object đầy đủ giống response của `POST` ở mục 3A.)*
- **Lỗi có thể trả:** `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND`.

---

## Phần B — Internal API (`/internal/v1/*`)

> Yêu cầu token vai trò **`service`** hoặc **`admin`** (trong `.env` demo: `dev-service`).

### 4. Tạo sự kiện phát thải mới (ML Detector)
- **Endpoint:** `POST /internal/v1/events`
- **Auth:** `Authorization: Bearer <service-token>`
- **Header tùy chọn:** `Idempotency-Key: <uuid>` (1–128 ký tự, chống tạo trùng khi retry).
- **Request Body:**
  ```json
  {
    "home_id": "H01",
    "room_id": "R01",
    "node_id": "N01",
    "start_at": "2026-11-26T01:00:00Z",
    "detected_at": "2026-11-26T01:00:03Z",
    "feature_version": "features_v1"
  }
  ```
- **Response `201 Created`** *(hoặc `200 OK` nếu retry trùng `Idempotency-Key` & trùng payload)*:
  ```json
  {
    "event_id": "E_9f1b2c3d4e5f6a7b"
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR` (`detected_at < start_at` hoặc `node_id` không thuộc `home_id`/`room_id`), `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND` (chưa đăng ký `node_id`), `409 CONFLICT` (dùng lại `Idempotency-Key` với payload khác).
- **Logic xử lý:**
  1. Xác thực role nội bộ + quyền hộ, kiểm tra `node_id` tồn tại và khớp `(home_id, room_id)`.
  2. Chạy trong transaction qua `run_idempotent()`: sinh `event_id` (tiền tố `E_`), chuẩn hóa UTC `.000Z`, lưu `detected_events` ở trạng thái `ongoing`, `end_at = null`, `label_ids_json = "[]"`.

---

### 5. Cập nhật đặc trưng hoặc đóng sự kiện
- **Endpoint:** `PATCH /internal/v1/events/{event_id}`
- **Auth:** `Authorization: Bearer <service-token>`
- **Request:** Path param `event_id` + Body:
  ```json
  {
    "status": "closed",
    "end_at": "2026-11-26T01:02:00Z",
    "features": {
      "as_of": "2026-11-26T01:02:00Z",
      "values": {
        "pm25_peak": 39,
        "pm25_delta": 27,
        "pm25_slope": 0.42,
        "pm10_peak": 46,
        "pm25_pm10_ratio": 0.85,
        "voc_raw_delta": 230,
        "co2_delta": 180,
        "temperature_delta": 0.5,
        "humidity_delta": 0.9,
        "duration_s": 120,
        "valid_sample_ratio": 0.97
      }
    }
  }
  ```
- **Response `200 OK`:**
  ```json
  {
    "event_id": "E_9f1b2c3d4e5f6a7b",
    "status": "closed"
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR` (`ongoing` có `end_at != null`, hoặc `closed` thiếu `end_at` / `end_at < detected_at`), `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND`, `409 CONFLICT` (mở lại sự kiện đã đóng, sửa sự kiện đã đóng khác bản cũ, hoặc gửi `features.as_of` cũ hơn snapshot hiện có).
- **Logic xử lý:**
  1. Đọc sự kiện (`404`), kiểm tra quyền hộ (`403`) và ràng buộc `end_at >= detected_at` khi đóng.
  2. Nếu sự kiện đã `closed`: gửi lại đúng payload đã lưu → idempotent trả `200`; khác dữ liệu hoặc chuyển về `ongoing` → `409 CONFLICT`. Chặn ghi đè snapshot `features` cũ hơn.
  3. Cập nhật `detected_events`; khi đóng sự kiện (`status = "closed"`), tự động gọi `sync_event_labels_for_room()` để liên kết các phiên ground truth `completed` + `confirmed` giao thời gian vào `label_ids`.

---

### 6. Lưu dự đoán nguồn phát thải (ML/Rule hoặc LLM)
- **Endpoint:** `POST /internal/v1/events/{event_id}/predictions`
- **Auth:** `Authorization: Bearer <service-token>`
- **Header tùy chọn:** `Idempotency-Key: <uuid>`
- **Request:** Path param `event_id` + Body (ví dụ dự đoán ML 60s):
  ```json
  {
    "window_s": 60,
    "as_of": "2026-11-26T01:01:03Z",
    "feature_version": "features_v1",
    "features": {
      "as_of": "2026-11-26T01:01:03Z",
      "values": { "...11 trường đặc trưng..." }
    },
    "source_label": "occupied_room",
    "confidence": 0.72,
    "model_version": "rf-v1",
    "method": "rf",
    "decision_status": "uncertain",
    "review_of_prediction_id": null
  }
  ```
  - **Quy tắc bắt buộc tách biệt 2 lớp dữ liệu:**
    - `method ∈ {"rule", "rf", "xgb"}`: `review_of_prediction_id` phải là `null`, không gửi `follow_up_question`; nếu `decision_status = "confident"` thì bắt buộc có `confidence` trong `[0, 1]`.
    - `method = "llm"`: bắt buộc `confidence = null`, `review_of_prediction_id` trỏ tới 1 dự đoán ML/rule cùng sự kiện (khớp `as_of` & `window_s`), bắt buộc có `explanation` (chuỗi không rỗng) và `follow_up_question` (`string | null`).
    - Luôn bắt buộc `features.as_of == as_of`.
- **Response `201 Created`** *(hoặc `200 OK` nếu retry trùng `Idempotency-Key` & trùng payload)*:
  ```json
  {
    "prediction_id": "P_1a2b3c4d5e6f7a8b"
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND` (không thấy `event_id` hoặc `review_of_prediction_id`), `409 CONFLICT`.
- **Logic xử lý:**
  1. Kiểm tra `event_id` tồn tại (`404`), quyền hộ (`403`); nếu `method = "llm"` đối chiếu `review_of_prediction_id` phải thuộc cùng sự kiện, không phải `llm`, và trùng `as_of` + `window_s`.
  2. Chạy `run_idempotent()` chèn bản ghi mới vào bảng `predictions` (chỉ thêm mới, không sửa dự đoán cũ), rồi cập nhật `latest_prediction_id` và `latest_source_label` trên `detected_events` theo `(as_of DESC, seq_order DESC)`.

---

### 7. Gọi LLM review các ca ML không chắc chắn (F6)
- **Endpoint:** `POST /internal/v1/llm/review`
- **Auth:** `Authorization: Bearer <service-token>`
- **Request Body:**
  ```json
  {
    "event_id": "E_9f1b2c3d4e5f6a7b",
    "review_of_prediction_id": "P_1a2b3c4d5e6f7a8b",
    "as_of": "2026-11-26T01:01:03Z",
    "window_s": 60,
    "feature_version": "features_v1",
    "features": {
      "as_of": "2026-11-26T01:01:03Z",
      "values": { "...11 trường đặc trưng..." }
    },
    "top_candidates": [
      {"source_label": "occupied_room", "confidence": 0.72},
      {"source_label": "boiling", "confidence": 0.16}
    ]
  }
  ```
  - `top_candidates`: từ `1` đến `3` ứng viên; `context`: tùy chọn (object ngữ cảnh nếu có, không gửi `null`).
- **Response `200 OK`:**
  ```json
  {
    "source_label": "unknown",
    "decision_status": "uncertain",
    "explanation": "Chưa đủ thông tin để xác nhận nguồn.",
    "follow_up_question": "Lúc đó có bao nhiêu người trong phòng?",
    "model_version": "review-v1"
  }
  ```
- **Lỗi có thể trả:** `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND`, `503 SERVICE_UNAVAILABLE` (chưa gắn LLM provider, quá timeout `LLM_TIMEOUT_S`, lỗi provider hoặc output sai schema v1).
- **Logic xử lý:**
  1. Kiểm tra `event_id` tồn tại, quyền hộ, và `review_of_prediction_id` là dự đoán ML/rule thuộc cùng sự kiện.
  2. **Ẩn danh hóa dữ liệu** qua `build_anonymized_review_payload()`: loại bỏ `event_id`, `review_of_prediction_id` và mọi mã định danh hộ/phòng/nút trước khi chuyển đặc trưng sang LLM.
  3. Gọi provider trên luồng riêng giới hạn bởi `LLM_TIMEOUT_S`; mọi lỗi/timeout/sai schema trả `503 SERVICE_UNAVAILABLE` để pipeline ML giữ nguyên kết quả ML và không bị chặn.
