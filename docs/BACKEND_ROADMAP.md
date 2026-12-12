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

- [x] **Chặng 9A — Gắn cấu hình `LLM_REVIEW_MODE` & nối `llm/` vào `create_app()`:**
  - Thêm `LLM_REVIEW_MODE=off|mock|real` trong `backend/app/core/config.py` + `.env.example` và hàm `resolve_llm_reviewer()` trong `backend/app/services/llm_review.py` gắn tự động vào `app.state.llm_reviewer` (giữ timeout `LLM_TIMEOUT_S`, ẩn danh hóa và fallback `503` an toàn).
  - Bật `LLM_REVIEW_MODE=mock` để nối ngay `llm.mock_reviewer.mock_review` của Phúc; khi Phúc hoàn thiện `llm/reviewer.py` (`review(payload)`), chuyển `LLM_REVIEW_MODE=real` là chạy ngay.
  - Kiểm thử đầy đủ trong `backend/tests/test_llm_wiring.py`.
- [x] **Chặng 9B — Nâng cấp Telegram Bot (`backend/bot/`) cho luồng hỏi & xác nhận LLM:**
  - Tạo `backend/bot/confirmations.py` (`FollowUpTracker`, phân loại 3 dạng câu hỏi số người / Có-Không / chọn nguồn, nút bấm gọn trong giới hạn 64 byte của Telegram) và nối `on_tick` vào `TelegramPoller`.
  - Hỗ trợ tự động đẩy `follow_up_question` mới tới đúng hộ/phòng, lệnh `/questions` xem câu hỏi chờ, nút khoảng (`1-3`, `4-6`, `7-10`, `>10`), nhập số nguyên cụ thể (`⌨️ Nhập số cụ thể`), `Idempotency-Key` và xử lý `409 CONFLICT` đa thành viên.
  - Kiểm thử đầy đủ trong `backend/tests/test_bot_confirmations.py`.
- [x] **Chặng 9C — Nối hoàn chỉnh R1 khuyến nghị tuần & L3 LLM review thật (`llm/reviewer.py`):**
  - [x] Đã nối hàm diễn đạt khuyến nghị báo cáo tuần R1 (`llm.weekly_recommender.recommend`) vào `backend/reports/weekly_calculator.py` (mặc định bật khi chạy CLI, hỗ trợ `--no-recommendations`).
  - [x] Đã xác minh `LLM_REVIEW_MODE=real` tự động nối `llm.reviewer.review` (PR #18 L3 của Phúc), fallback `503` an toàn khi thiếu key/lỗi mạng/timeout (`backend/tests/test_llm_wiring.py`, `tests/test_llm_reviewer.py`).
- [x] **Chặng 10A — Khung điều phối realtime Backend ↔ ML ↔ LLM (`backend/app/workers/ml_orchestrator.py`):**
  - Thêm cấu hình `ML_PIPELINE_MODE=off|rule|model` (`backend/app/core/config.py`, `.env.example`), `resolve_ml_pipeline()`, `ThanhMlPipelineAdapter` (khớp trực tiếp chữ ký `ml.detector.PM25Detector`, `ml.features.extract_features`, `ml.baseline.build_rule_prediction` của Thành, giữ buffer nền ≥ 30s trước `start_at`, bỏ `received_at` để hoạt động đồng nhất cả realtime lẫn replay) và `RealtimeMlOrchestrator` (hàng đợi nền không chặn ingest MQTT, gắn lifespan trong `create_app()`).
  - Tự động điều phối trọn vòng đời sự kiện theo Contract 2.3: `create_event` → dự đoán sớm `30s/60s/120s` + `patch_event(ongoing)` → `patch_event(closed)` + dự đoán `final` (`window_s=null`) → tự gọi `run_llm_review` khi `decision_status = 'uncertain'` (gộp ngữ cảnh nhân quả từ `user_confirmation_json` cùng sự kiện nếu có, giữ nguyên ML gốc khi timeout/503) để Telegram Bot tự đẩy `follow_up_question`.
  - Kiểm thử đầy đủ + xác minh `contracts/v1.schema.json` trong `backend/tests/test_ml_orchestrator.py`.
- [ ] **Chặng 10B — Ghép bản `ml/` thật của Thành & Bàn giao dataset thật M4:**
  - [x] Đã xác minh chạy thật `ML_PIPELINE_MODE=rule` với `ml.detector`, `ml.features`, `ml.baseline` (PR #14 của Thành) nối `RealtimeMlOrchestrator` + `llm.mock_reviewer` trên kịch bản `frying`.
  - [ ] Chạy `backend/scripts/export_dataset.py` sau đợt thu thực tế (bỏ demo & unsynced) để khóa phiên bản dataset M4 (kèm `manifest.json` SHA-256 & `label_revisions`) bàn giao cho Thành huấn luyện/đánh giá, và xác minh `ML_PIPELINE_MODE=model` khi Thành có RF/XGB.
- [x] **Chặng 11A — Công cụ phát lại demo & dự phòng bảo vệ (`backend/scripts/replay_demo.py`):**
  - Hỗ trợ 3 nguồn dữ liệu chuẩn Contract v1: kịch bản tích hợp sẵn (`frying` 200s đủ mốc 30/60/120s, `occupied_room` 130s kích hoạt câu hỏi Telegram, `spike` 88s thiếu SGP40/SCD40), file JSONL/JSON (`export_dataset.py` `readings.jsonl`, output `ml.replay`, fixture) và đọc trực tiếp từ SQLite DB đã thu (`--from-db`).
  - Hỗ trợ phát tốc độ thật (`--speed 1`), tua nhanh (`--speed 5`), bắn tức thời (`--speed 0`), giới hạn khoảng trống (`--max-gap-s`), dịch chuyển timestamp an toàn không bao giờ gây `CLOCK_SKEW_FUTURE`, đổi mã demo (`--remap-*`), gửi `status online` / `LWT`, và xuất bản ghi ẩn danh (`--export-jsonl`, `--dry-run`) cho M6.
  - Kiểm thử đầy đủ + xác minh `contracts/v1.schema.json` trong `backend/tests/test_replay_demo.py`.
- [ ] **Chặng 11B — Diễn tập Demo end-to-end 3 tiến trình cùng cả nhóm (M6, F1–F8):**
  - Chạy diễn tập đầy đủ 3 tiến trình trên Windows (`Mosquitto` + `uvicorn` Backend + `backend.bot.main`) ghép thật với:
    - 1 nút **ESP32 (Nova SDS011 + SGP40 + SCD40)** của Tâm.
    - Pipeline **ML** của Thành.
    - **LLM + Dashboard** của Phúc.
  - Kiểm tra `logs/quarantine.jsonl`, mất kết nối Wi-Fi/MQTT (LWT), chuyển sang `replay_demo.py` khi mất kết nối, độ trễ phát hiện 30/60/120s và báo cáo tuần.

---

## 5. Nhắc nhở kỹ thuật chung (giữ xuyên suốt)

1. Luôn chạy đủ kiểm thử trước khi chốt từng chặng:
   - `python -m unittest discover -s backend/tests -v`
   - `python -m unittest discover -s tests -v`
   - `ruff check backend/app backend/bot backend/scripts backend/tests`
   - `python contracts/check_fixtures.py` *(khi có đụng schema/fixture)*
2. Giữ tách biệt 4 lớp dữ liệu: `sensor_readings` (thô) ↔ `label_sessions` (ground truth) ↔ `predictions` ML (`rule`/`rf`/`xgb`) ↔ hỗ trợ LLM & `user_confirmation_json`.
3. Không commit `.env`, `*.db`, `*.db-*`, token, `chat_id` hay dữ liệu định danh hộ gia đình lên Git.
