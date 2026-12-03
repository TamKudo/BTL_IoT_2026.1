# Lộ trình & Danh sách công việc Backend — Mảng Thuỷ (BTL IoT Nhóm 10)

> **Cập nhật theo hiện trạng nhánh `main`:** Đã hoàn thành toàn bộ Tuần 1 (15 API v1), Tuần 2 Chặng 6–7B (MQTT Mosquitto thật + Telegram Bot Long Polling + M1 Export Dataset), và đồng bộ sạch phần cứng sang **Nova SDS011 + SGP40 + SCD40** (bỏ `pm1`, `particles_gt_*`, `nox_raw`, `nox_raw_delta`).

---

## 1. Đã hoàn thành

- [x] **Tuần 1 (Chặng 1–5B):**
  - CSDL SQLite WAL (`backend/app/core/schema.sql`, 8 bảng chính + `idempotency_keys`).
  - Đủ 15 endpoint `/api/v1/*`, `/internal/v1/*`, `/health`, Auth Bearer + phân quyền theo hộ, phân trang cursor, `Idempotency-Key`, CORS, thông báo lỗi tiếng Việt.
  - Script `backend/scripts/seed_fixtures.py` và bộ tài liệu API trong [docs/tai_lieu_api/README.md](tai_lieu_api/README.md).
- [x] **Tuần 2 — Chặng 6 (MQTT Worker):**
  - `backend/app/workers/mqtt_client.py` (`MqttIngestBridge` + `MqttWorker` paho-mqtt v2, reconnect tự động, gắn lifespan FastAPI, hook `on_reading` đơn điệu theo `node_id`).
  - `backend/scripts/mqtt_publish_fixtures.py` + kiểm thử chạy thật với Mosquitto Windows (`127.0.0.1:1883`).
- [x] **Tuần 2 — Chặng 7A & 7B (Telegram Bot Long Polling):**
  - `backend/bot/` (`keyboards.py`, `api_client.py`, `handlers.py`, `telegram_client.py`, `main.py`) dùng thuần `httpx`.
  - Hỗ trợ `/start`, `/help`, `/new` (3 bước + ngữ cảnh + mở nhiều phiên), `/active`, `/history` (sửa nhãn có khóa `revision` + xử lý `409 CONFLICT`), `/status` (hiển thị SDS011 / SGP40 / SCD40 + số đo mới nhất).
- [x] **M1 Handoff cho ML & Team:**
  - `backend/README.md`, `docs/EXPORT_FORMAT.md`, `backend/scripts/export_dataset.py` (`readings.jsonl`, `labels.json`, `manifest.json` kèm SHA-256 & `label_revisions`).
- [x] **Đồng bộ phần cứng Nova SDS011 & SGP40:**
  - Chuyển `sensor_flags.sds011` và `sensor_flags.sgp40`; loại bỏ `pm1`, `particles_gt_*`, `nox_raw` và `features_v1.nox_raw_delta` đồng bộ trên `contracts/`, `backend/`, `ml/`, `tests/` và toàn bộ `docs/`.

---

## 2. Việc ưu tiên ngay (Hỗ trợ Phúc làm LLM — F6)

- [x] **Chặng 7C — API lưu & đọc xác nhận câu hỏi LLM từ người dùng (cho Phúc):**
  - Đã triển khai `POST /api/v1/predictions/{prediction_id}/confirmation` và `GET /api/v1/predictions/{prediction_id}/confirmation` lưu vào cột `predictions.user_confirmation_json`.
  - Hỗ trợ `answer` đa kiểu (`integer >= 0 | boolean | string` 1–200 ký tự: số cụ thể `4`, khoảng gợi ý `"4-6"` / `">10"`, Có/Không `true`/`false`), `confirmed_source_label`, `context_patch`, `answered_at`, `Idempotency-Key`, kiểm tra quyền hộ, chỉ áp dụng cho `method='llm'` có `follow_up_question`, tách biệt hoàn toàn khỏi `label_sessions` và không làm vỡ `contracts/v1.schema.json`.
  - Đã viết kiểm thử đầy đủ (`backend/tests/test_prediction_confirmation.py`) và cập nhật [docs/tai_lieu_api/events_reports_api.md](tai_lieu_api/events_reports_api.md).

---

## 3. Phần còn lại của Tuần 2 — Chặng 8 (Báo cáo tuần & Kiểm thử tích hợp v1)

- [x] **Chặng 8A — Bộ tính báo cáo tuần (`backend/reports/weekly_calculator.py`):**
  - Ranh giới tuần địa phương `Asia/Ho_Chi_Minh` (Thứ Hai `00:00` → Thứ Hai kế tiếp `00:00`), đổi sang khoảng UTC `[week_start_utc, week_end_utc)`.
  - Chọn 1 node tham chiếu (`is_reference = 1`) cho mỗi phòng.
  - Chuẩn hóa 1 Hz trên mẫu `time_synced = 1 AND pm25 IS NOT NULL`; tính `coverage_ratio = valid_pm25_seconds / expected_seconds` (`null` nếu chưa khai báo lịch).
  - Gán nhãn sự kiện theo dự đoán ML/rule cuối (`method IN ('rule', 'rf', 'xgb')`, không dùng `llm`, thiếu → `unknown`); giây có ≥ 2 nguồn chồng lấn dồn vào `mixed`; tính `duration_s`, `pm25_integral_ug_min_m3 = sum(pm25) / 60`, `event_count`, `unclassified_duration_s`.
  - Tính cả báo cáo từng phòng (`room_id`) và tổng hợp cả hộ (`room_id = null`), lưu qua `upsert_weekly_report()`.
  - Nhận callback tùy chọn `recommender(stats_dict) -> list[str]` (đã ẩn danh bỏ `home_id`/`room_id`) để gọi LLM của Phúc diễn đạt `recommendations` (trả `[]` khi chưa có LLM, lỗi/timeout, hoặc `coverage_ratio < 0.7`).
  - CLI chạy trực tiếp: `python -m backend.reports.weekly_calculator --home H01 --week-start YYYY-MM-DD --db indoor_v1.db` + unit/API tests trong `backend/tests/test_weekly_calculator.py`.
- [x] **Chặng 8B — Kiểm thử tự động 6 kịch bản tích hợp v1 (`tests/integration/test_v1_scenarios.py`):**
  - Tự động hóa đầy đủ 6 kịch bản trong [tests/integration/README.md](../tests/integration/README.md) nối xuyên module (`MqttIngestBridge` + SQLite + REST/Internal API + `ml.readings` + `llm.mock_reviewer`/`llm.prompt` + `backend.reports.weekly_calculator` + `contracts/v1.schema.json`).
  - Bao gồm kiểm thử hồi quy SGP40 chuẩn, quarantine gói cũ chứa `sgp41`/`nox_raw`/`nox_raw_delta`, xác nhận đồng bộ 11 đặc trưng `features_v1` giữa Contract – Backend – LLM, và luồng `POST/GET /api/v1/predictions/{id}/confirmation`.

---

## 4. Kế hoạch Tuần 3 — Tích hợp toàn hệ thống & Chuẩn bị bảo vệ

- [ ] **Chặng 9 — Nối `llm/` của Phúc & Luồng xác nhận qua Telegram Bot (F6 + F7):**
  - Nối hàm review của Phúc (`llm/`) vào `app.state.llm_reviewer` trong `backend/app/api/main.py` (timeout 10s, fallback `503` giữ nguyên dự đoán ML gốc, ẩn danh hoàn toàn trước khi gửi LLM).
  - Nối hàm diễn đạt khuyến nghị báo cáo tuần của Phúc vào `backend/reports/weekly_calculator.py`.
  - Nâng cấp `backend/bot/`:
    - Cơ chế đẩy câu hỏi `follow_up_question` tới đúng hộ/phòng trên Telegram kèm các nút trả lời nhanh.
    - Xử lý callback nút trả lời → gọi `POST /api/v1/predictions/{prediction_id}/confirmation` (kèm `Idempotency-Key`) và phản hồi xác nhận cho người dùng.
- [ ] **Chặng 10 — Nối `ml/` của Thành vào luồng MQTT realtime & Bàn giao dataset thật (F4 + F5):**
  - Nối detector, bộ trích 11 đặc trưng `features_v1` và classifier (`rule`/`rf`/`xgb`) của Thành vào callback `on_reading` của `MqttWorker` (chỉ nhận mẫu `time_synced=1` tăng dần theo `node_id`, không chặn ingest khi ML chậm/lỗi).
  - Tự động điều phối vòng đời sự kiện: `create_event` → `patch_event` → `create_prediction` (tại các mốc 30s / 60s / 120s / final khi đóng) → tự gọi `run_llm_review` khi `decision_status = 'uncertain'` và chuyển `follow_up_question` sang Bot nếu có.
  - Chạy `backend/scripts/export_dataset.py` sau đợt thu thực tế (bỏ demo & unsynced) để khóa phiên bản dataset M4 (kèm `manifest.json` SHA-256 & `label_revisions`) bàn giao cho Thành huấn luyện/đánh giá.
- [ ] **Chặng 11 — Dự phòng bảo vệ & Diễn tập Demo end-to-end (F1–F8):**
  - Viết `backend/scripts/replay_demo.py`: phát lại chuỗi dữ liệu thật đã ghi (hoặc kịch bản chuẩn) qua Mosquitto MQTT ở tốc độ thật / tua nhanh làm phương án dự phòng khi bảo vệ.
  - Chạy diễn tập đầy đủ 3 tiến trình trên Windows (`Mosquitto` + `uvicorn` Backend + `backend.bot.main`) ghép thật với:
    - 1 nút **ESP32 (Nova SDS011 + SGP40 + SCD40)** của Tâm.
    - Pipeline **ML** của Thành.
    - **LLM + Dashboard** của Phúc.
  - Kiểm tra `logs/quarantine.jsonl`, mất kết nối Wi-Fi/MQTT (LWT), độ trễ phát hiện 30/60/120s và báo cáo tuần.

---

## 5. Nhắc nhở kỹ thuật chung (giữ xuyên suốt)

1. Luôn chạy đủ kiểm thử trước khi chốt từng chặng:
   - `python -m unittest discover -s backend/tests -v`
   - `python -m unittest discover -s tests -v`
   - `ruff check backend/app backend/bot backend/scripts backend/tests`
   - `python contracts/check_fixtures.py` *(khi có đụng schema/fixture)*
2. Giữ tách biệt 4 lớp dữ liệu: `sensor_readings` (thô) ↔ `label_sessions` (ground truth) ↔ `predictions` ML (`rule`/`rf`/`xgb`) ↔ hỗ trợ LLM & `user_confirmation_json`.
3. Không commit `.env`, `*.db`, `*.db-*`, token, `chat_id` hay dữ liệu định danh hộ gia đình lên Git.
