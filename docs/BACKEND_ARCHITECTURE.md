# Thiết kế Kiến trúc Backend — Mảng Thuỷ (BTL IoT Nhóm 10)

> **Bối cảnh thực tế đã chốt:**
> - **Thời gian còn lại:** 2–3 tuần, mục tiêu **demo đồ án môn học** chạy trọn vẹn luồng chính F1–F8.
> - **Phần cứng:** **1 nút ESP32** (Nova SDS011 + SGP40 + SCD40), chạy cục bộ trên 1 máy tính (laptop).
> - **Công nghệ gọn nhẹ:** **Python 3.11+ + FastAPI + SQLite (WAL)**, **Mosquitto MQTT**, **Telegram Bot (Long Polling)**.
> - **Nguyên tắc:** Giữ hệ thống **tối giản, dễ chạy, dễ demo**, nhưng **tuân thủ 100% [Data_API_Contract.md](Data_API_Contract.md) và [v1.schema.json](../contracts/v1.schema.json)** để ghép mượt với Tâm (Firmware), Thành (ML) và Phúc (LLM & Dashboard).

---

## 1. Phạm vi làm chính & phần chủ động cắt gọn

### Làm kỹ (để ăn điểm kiến trúc và chạy mượt khi demo)
1. **MQTT Ingest v1 (`iot/v1/...`)**: nhận `telemetry` và `status` (online + LWT offline), kiểm tra schema + khớp ID topic, chống trùng `(node_id, boot_id, seq)`, tách gói chưa NTP (`time_synced=false`), theo dõi `online` (30s timeout) và `missing_packets`.
2. **CSDL SQLite WAL gọn đúng 8 bảng của Contract 1.5 (+ 1 bảng nhỏ `idempotency_keys`)**.
3. **REST API `/api/v1`** đầy đủ 10 endpoint + **Internal API `/internal/v1`** (hoặc hàm nội bộ cùng payload) có Bearer token phân quyền theo hộ, phân trang cursor, mã lỗi chuẩn hóa, `PATCH /labels` kiểm tra `revision` (`409`).
4. **Telegram Bot Long Polling (`backend/bot/`)**: gán nhãn tiếng Việt → mã v1, hỗ trợ đa phiên, sửa/hủy nhãn, nhận câu hỏi xác nhận từ LLM của Phúc.
5. **Điều phối ML & LLM**: truyền reading hợp lệ sang `ml/` của Thành; khi ca mơ hồ gọi `llm/` của Phúc có timeout & fallback `503` (không ghi đè kết quả ML).
6. **Báo cáo tuần (`backend/reports/`)**: tính đúng `coverage_ratio`, tách chồng lấn vào `mixed`, tính tích phân PM2.5 và gọi LLM diễn đạt `recommendations`.

### Cắt gọn (không làm trong 2–3 tuần để tránh sa lầy)
- ❌ Không cài PostgreSQL / TimescaleDB / Docker Compose nhiều container / Alembic phức tạp.
- ❌ Không làm VPS / tên miền HTTPS / MQTT TLS công khai (demo trong mạng LAN/Hotspot cục bộ, chỉ bật username/password cơ bản trên Mosquitto).
- ❌ Không làm WebSocket/SSE (Dashboard dùng polling 2–5 giây theo MVP trong Contract).
- ❌ Không tạo thêm các bảng quản trị phức tạp (như `rooms`, `api_tokens`, `telegram_bindings`, `label_revisions`, `event_label_links`, `node_boots`, `llm_audit_logs`...): chuyển cấu hình token/chat sang `.env`, giữ lịch sử/liên kết bằng cột JSON ngay trong 8 bảng chính, log gói hỏng ra file `.jsonl`.

---

## 2. Kiến trúc triển khai gọn cho 1 Laptop + 1 Nút ESP32

**Báo cáo tự động:** `backend/app/workers/weekly_reports.py` chạy trong lifespan
FastAPI khi `WEEKLY_REPORTS_ENABLED=true`, không cần tiến trình hay thư viện lập
lịch riêng. Tính ngay lúc khởi động, rồi mỗi `WEEKLY_REPORTS_INTERVAL_S` (mặc định
60 giây), upsert báo cáo tuần hiện tại và tuần trước theo múi giờ từng hộ cho
các phòng và cả hộ. Worker dừng trước khi đóng SQLite; lỗi một hộ/tuần được ghi
log và không dừng ingest/API. Tuần đang diễn ra là tạm tính. Không khai báo lịch
thu thì giữ `coverage_ratio=null`; R1 diễn đạt theo mẫu câu, không gọi provider.

Thay vì tách thành 5–6 dịch vụ rời rạc dễ gây lỗi khóa file SQLite (`SQLITE_BUSY`) và khó bật lúc bảo vệ, hệ thống chỉ gồm **3 tiến trình nhẹ** chạy trực tiếp trên Windows:

```mermaid
flowchart TD
    ESP["1 Nút ESP32 (Tâm)\nNova SDS011 + SGP40 + SCD40"] -->|"MQTT QoS 1 (LAN)\niot/v1/H01/N01/telemetry & status"| MQ["1. Mosquitto Broker\n(Cài trên Laptop)"]

    subgraph BackendProc["2. Backend App (1 tiến trình: FastAPI + MQTT Client)"]
        MQTT_IN["MQTT Subscriber\n(paho-mqtt background loop)"]
        SVC["Domain Services\nIngest / Labels / Events / Reports"]
        API["REST /api/v1 & /internal/v1"]
        ORCH["ML & LLM Adapter\n(Gọi trực tiếp ml/ và llm/)"]
    end

    MQ <--> MQTT_IN
    MQTT_IN --> SVC
    API --> SVC
    SVC <--> DB[("SQLite WAL\nindoor_v1.db\n(8 + 1 bảng)")]
    SVC -->|"Gói lỗi / xung đột"| LOG["logs/quarantine.jsonl"]
    SVC <--> ORCH
    ORCH <--> ML["ml/ (Thành)"]
    ORCH <--> LLM["llm/ (Phúc)"]

    BOT["3. Telegram Bot (backend/bot/)\nLong Polling (HTTPS Outbound)"] <-->|"REST /api/v1\n(Bot Token)"| API
    BOT <--> TG["Telegram API"]
    DASH["Dashboard (Phúc)"] <-->|"REST /api/v1\n(Polling 2-5s)"| API
```

### Vì sao gộp FastAPI + MQTT Client vào 1 tiến trình rất lợi cho đồ án này?
- **Loại bỏ triệt để lỗi split-brain của prototype:** Chỉ có đúng 1 tiến trình giữ luồng ingest và gọi detector của Thành.
- **Giảm tối đa lỗi lock SQLite:** Mọi thao tác ghi (từ MQTT, Dashboard, Bot) đều đi qua 1 tiến trình Backend duy nhất (bật thêm `PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; PRAGMA foreign_keys=ON;`).
- **Dễ demo trước hội đồng:** Chỉ cần chạy Mosquitto + 1 lệnh bật Backend + 1 lệnh bật Bot là lên toàn bộ hệ thống. Bot chạy tiến trình riêng để nếu mạng tới Telegram bị gián đoạn cũng không làm gián đoạn việc nhận dữ liệu từ ESP32.

---

## 3. Thiết kế CSDL gọn đúng chuẩn Mục 1.5 Contract (8 bảng chính + 1 bảng kỹ thuật)

Dựa trực tiếp trên bảng 1.5 của [Data_API_Contract.md](Data_API_Contract.md#L125-L135), thiết kế chỉ giữ đúng **8 bảng chính** và **1 bảng phụ cực nhỏ `idempotency_keys`** (để pass bài test retry trong `tests/integration/README.md`).

> **Quy ước chung trên SQLite:**
> - Toàn bộ timestamp lưu chuẩn chuỗi ISO 8601 UTC đủ mili giây (`YYYY-MM-DDTHH:MM:SS.sssZ`) → vừa khớp 100% output Contract v1, vừa so sánh/sắp xếp chuỗi chính xác tuyệt đối trên SQLite.
> - Các ID (`label_id`, `event_id`, `prediction_id`) dùng chuỗi sinh gọn (vd `L_<ulid>`, `E_<ulid>`, `P_<ulid>`).

### Sơ đồ ER gọn (8 + 1 bảng)

```mermaid
erDiagram
    homes ||--o{ nodes : "owns"
    nodes ||--|| node_status : "status"
    nodes ||--o{ sensor_readings : "produces"
    homes ||--o{ label_sessions : "labels"
    nodes ||--o{ detected_events : "detects"
    detected_events ||--o{ predictions : "predicts"
    predictions ||--o{ predictions : "llm_reviews"
    homes ||--o{ weekly_reports : "reports"
```

### Chi tiết từng bảng (tối giản nhưng đủ 100% quy tắc Contract v1)

| # | Tên bảng | Khóa chính & Cột cốt lõi | Vai trò & Mẹo gộp gọn |
|---|---|---|---|
| **1** | **`homes`** | `home_id PK`, `name`, `timezone` (`Asia/Ho_Chi_Minh`) | Quản lý hộ ẩn danh (`H01`, ...). |
| **2** | **`nodes`** | `node_id PK`, `home_id FK`, `room_id`, `is_reference` (`1`) | Gắn nút với hộ và phòng; không cần bảng `rooms` riêng với quy mô 1 nút. |
| **3** | **`sensor_readings`** | **PK `(node_id, boot_id, seq)`**; `home_id`, `room_id`, `schema_version`, `uptime_ms`, `timestamp` (NULL nếu chưa NTP), `pm25`, `pm10`, `voc_raw`, `co2`, `temperature`, `humidity`, `scd40_sample_at`, `time_synced` (`0`/`1`), `sensor_flags_json`, `received_at`, `payload_hash` | **Gộp 3 việc trong 1 bảng:** (1) `PK(node_id, boot_id, seq)` tự chống trùng QoS 1; (2) `payload_hash` phát hiện xung đột payload; (3) gói chưa NTP lưu luôn với `time_synced=0, timestamp=NULL` — API `/readings`, `/latest` và ML chỉ đọc `WHERE time_synced=1`! |
| **4** | **`node_status`** | `node_id PK`, `home_id`, `room_id`, `boot_id`, `status_state` (`offline`/`awaiting_confirm`/`online_pending`/`online_confirmed`), `last_seen_at`, `last_status_at`, `max_seq`, `received_count`, `missing_packets`, `sensor_flags_json`, `known_boot_ids_json` | Lưu trạng thái LWT/online, tính `missing_packets = (max_seq + 1) - received_count` chính xác cả khi gói về lệch thứ tự, và dùng `known_boot_ids_json` chặn boot cũ ghi đè mà **không cần bảng `node_boots` riêng**. |
| **5** | **`label_sessions`** | `label_id PK`, `home_id`, `room_id`, `source_label`, `start_at`, `end_at`, `state` (`active`/`completed`/`cancelled`), `context_json`, `details`, `label_quality` (`confirmed`/`uncertain`), `revision` (mặc định `1`), `history_json`, `created_at`, `updated_at` | Lưu ground truth từ Telegram. Cột `history_json` lưu mảng lịch sử chỉnh sửa (thay bảng `label_revisions`). Kiểm tra `WHERE label_id=? AND revision=?` để trả `409` khi xung đột. |
| **6** | **`detected_events`** | `event_id PK`, `home_id`, `room_id`, `node_id`, `start_at`, `detected_at`, `end_at`, `status` (`ongoing`/`closed`), `feature_version`, `features_json`, `features_as_of`, `label_ids_json`, `latest_prediction_id`, `latest_source_label`, `created_at`, `updated_at` | Lưu sự kiện phát hiện và snapshot `features_v1` mới nhất. Cột `label_ids_json` lưu danh sách `label_id` giao khoảng (thay bảng join `event_label_links`). |
| **7** | **`predictions`** | `prediction_id PK`, `event_id FK`, `window_s` (`30`/`60`/`120`/NULL), `as_of`, `feature_version`, `features_json`, `source_label`, `confidence`, `model_version`, `method` (`rule`/`rf`/`xgb`/`llm`), `decision_status` (`accepted`/`uncertain`/`mixed`), `review_of_prediction_id`, `explanation`, `follow_up_question`, `user_confirmation_json`, `created_at`, `seq_order` | Giữ tách bạch cả dự đoán ML gốc lẫn bản review LLM (`review_of_prediction_id`). Câu trả lời xác nhận qua Bot lưu vào `user_confirmation_json` (tách khỏi `label_sessions`). |
| **8** | **`weekly_reports`** | **PK `(home_id, room_scope, week_start)`**; `room_id` (NULL nếu cả hộ), `week_end`, `generated_at`, `coverage_ratio`, `by_source_json`, `unclassified_duration_s`, `recommendations_json` | `room_scope` gán `'__ALL__'` khi `room_id IS NULL` để khóa duy nhất hoạt động chuẩn trên SQLite. |
| *(Phụ)* | **`idempotency_keys`** | **PK `(caller_id, route_key, idempotency_key)`**; `request_hash`, `response_body_json`, `created_at` | Chỉ 5 cột, đảm bảo retry `POST` tạo nhãn/event/prediction trả đúng `200` (cùng payload) hoặc `409` (khác payload) theo Contract 2.3. |

### Chỉ mục (Indexes) tối thiểu cần có
- `sensor_readings`: `(time_synced, timestamp DESC, node_id DESC, boot_id DESC, seq DESC)` và `(node_id, time_synced, timestamp DESC, boot_id DESC, seq DESC)`.
- `label_sessions`: `(home_id, room_id, start_at DESC, label_id DESC)`.
- `detected_events`: `(home_id, room_id, start_at DESC, event_id DESC)`.
- `predictions`: `(event_id, as_of ASC, seq_order ASC)`.

### Cấu hình bảo mật & Quarantine không cần tạo bảng DB
- **Bearer Tokens & phân quyền hộ (`API_TOKENS`):** Khai báo gọn trong `.env` (file local, không commit Git), ánh xạ `token → {role, homes: ["H01"]}` (dùng cho middleware kiểm tra `401`/`403`).
- **Liên kết Telegram (`TELEGRAM_CHAT_HOMES`):** Khai báo `chat_id → {home_id, room_id}` trong `.env` (hoặc 1 file JSON local không commit Git) — tránh lưu PII trong DB.
- **Gói hỏng cú pháp / sai topic / xung đột payload:** Ghi nối dòng vào file `logs/quarantine.jsonl` (kèm thời gian và lý do từ chối) để Tâm và Thuỷ mở xem debug ngay.

---

## 4. Quy tắc xử lý cốt lõi (bám sát Contract v1)

### 4.1. Luồng nhận MQTT (`iot/v1/{home_id}/{node_id}/telemetry` & `/status`)
1. **Kiểm tra nhận dạng & schema:**
   - Topic `{home_id}/{node_id}` khớp payload, node đã tồn tại trong bảng `nodes` đúng `(home_id, room_id)`.
   - Đúng schema [v1.schema.json](../contracts/v1.schema.json) (nhất là luật `sensor_flags != "ok"` ⇒ giá trị đo tương ứng phải là `null`; `time_synced=false` ⇒ `timestamp` & `scd40_sample_at` đều `null`; nếu có `scd40_sample_at` thì bắt buộc `scd40_sample_at <= timestamp`).
   - Sai → ghi `logs/quarantine.jsonl` và bỏ qua.
2. **Chống trùng & phát hiện xung đột:**
   - Tính `payload_hash = SHA256(canonical_json)`. Thử insert vào `sensor_readings`.
   - Nếu trùng `(node_id, boot_id, seq)`: so sánh `payload_hash` trong DB; giống → no-op; khác → giữ bản đầu + ghi vào `logs/quarantine.jsonl`.
3. **Cập nhật `node_status`:**
   - Gói từ `boot_id` cũ (đã có trong `known_boot_ids_json`) không ghi đè trạng thái boot hiện tại.
   - Nhận telemetry mới của boot hiện tại → đặt `status_state = 'online_confirmed'`, cập nhật `last_seen_at`, `sensor_flags_json`, `max_seq`, `received_count`, `missing_packets = (max_seq + 1) - received_count`.
   - Nhận status `online=false` (LWT) → `status_state = 'offline'`.
   - Nhận status `online=true` với `retain=True` (khi backend vừa bật lại) → đặt `status_state = 'awaiting_confirm'` (API trả `online=false` cho đến khi có telemetry mới xác nhận).
   - Khi đọc `GET /api/v1/nodes/{node_id}/status`: đánh giá động `online = true` chỉ khi `online_confirmed` (trong 30s từ `last_seen_at`) hoặc `online_pending` (trong 30s từ `last_status_at`).
4. **Đẩy vào ML Pipeline (chỉ khi `time_synced = 1` và không trùng):**
   - Kiểm tra `timestamp > last_ml_ts` của node (bỏ qua mẫu realtime đến muộn hơn mốc đã xử lý theo Contract 2.3) rồi đẩy sang module `ml/` của Thành.

### 4.2. REST API `/api/v1` & `/internal/v1`
- **Public `/api/v1` (10 endpoint):**
  - `GET /nodes`, `GET /nodes/{node_id}/status`, `GET /readings`, `GET /nodes/{node_id}/latest`
  - `POST /labels`, `PATCH /labels/{label_id}`, `GET /labels`
  - `GET /events`, `GET /events/{event_id}`
  - `GET /reports/weekly`
- **Internal `/internal/v1` (4 endpoint — đồng thời gọi trực tiếp được qua hàm Python trong cùng tiến trình):**
  - `POST /internal/v1/events`
  - `PATCH /internal/v1/events/{event_id}`
  - `POST /internal/v1/events/{event_id}/predictions`
  - `POST /internal/v1/llm/review`
- **Các quy tắc bắt buộc giữ chuẩn:**
  - Phân trang `limit` (mặc định 100, tối đa 500) + `cursor` (Base64URL chứa sort keys + filter hash).
  - Khoảng thời gian `[from, to)` (`from < to`): readings lọc `timestamp >= from AND timestamp < to`; labels/events lọc khoảng giao `start_at < to AND (end_at IS NULL OR end_at > from)`. Labels mặc định bỏ `cancelled`.
  - Lỗi luôn trả `{"error": {"code": "...", "message": "..."}}` đúng 9 mã của Contract (`VALIDATION_ERROR`, `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`, `NO_READING`, `NO_REPORT`, `CONFLICT`, `INTERNAL_ERROR`, `SERVICE_UNAVAILABLE`).
  - `POST` tạo nhãn / event / prediction hỗ trợ `Idempotency-Key` (`201` lần đầu, `200` khi retry cùng payload, `409` nếu khác payload).
  - `PATCH /labels/{label_id}`: tăng `revision`, lưu bản cũ vào `history_json`, cập nhật lại `label_ids_json` của các event liên quan, trả `409 CONFLICT` nếu lệch `revision`.
  - `POST /internal/v1/llm/review`: chỉ truyền dữ liệu đã ẩn danh sang `llm/` của Phúc với **timeout 10 giây**; nếu timeout/lỗi/sai schema thì trả `503` và **giữ nguyên dự đoán ML gốc**.

### 4.3. Telegram Bot (`backend/bot/` — Long Polling)
- Gọi trực tiếp vào `http://127.0.0.1:8000/api/v1` bằng Bot Bearer Token.
- **Giao diện tiếng Việt + giờ Việt Nam (`UTC+7`), lưu mã tiếng Anh v1 + UTC (`Z`):**
  - Nút chọn nguồn: *Thắp hương (`incense`), Chiên xào (`frying`), Nấu canh/luộc (`boiling`), Hương muỗi (`mosquito_incense`), Hóa chất tẩy rửa (`cleaning`), Đông người/bí phòng (`occupied_room`), Ngoài trời tràn vào (`outdoor_inflow`), Mức nền (`background`), Không chắc chắn (`unknown`)*.
  - Thao tác tối giản 3 bước: **[Bắt đầu hoạt động]** → (tùy chọn bật/tắt nhanh `cửa chính`, `cửa sổ`, `quạt`, `hút mùi`, `số người`) → **[Kết thúc]** hoặc **[Hủy]**.
  - Cho phép mở nhiều phiên cùng lúc (`/active`) và sửa nhanh phiên gần nhất (`/history`, gửi kèm `revision`).
  - Nhận câu hỏi `follow_up_question` từ LLM của Phúc (nếu có), gửi cho người dùng trả lời rồi lưu vào `predictions.user_confirmation_json` (không chạm vào `label_sessions`).

### 4.4. Báo cáo tuần (`backend/reports/weekly_calculator.py`)
- Tính trên tuần địa phương `Asia/Ho_Chi_Minh` (Thứ Hai `00:00` → Thứ Hai kế tiếp `00:00`), chạy bằng script CLI (hoặc gọi từ scheduler) cho tuần đã kết thúc để lưu vào `weekly_reports`.
- Quy đổi chuỗi giây 1 Hz từ node tham chiếu (`pm25 IS NOT NULL`), gán nguồn theo dự đoán ML/rule cuối của mỗi event (`unknown` nếu thiếu), **gộp các giây có ≥2 nguồn chồng lấn vào `mixed`**, tính tích phân $\sum (\text{pm25} / 60)$ (`µg·min/m³`), gọi hàm diễn đạt của Phúc (nếu chưa sẵn sàng thì để `recommendations = []`).

---

## 5. Cấu trúc thư mục `backend/` gọn nhẹ (chưa tạo code)

```text
backend/
├── app/
│   ├── config.py            # Đọc .env (DB_PATH, MQTT_*, API_TOKENS, TELEGRAM_*)
│   ├── db.py                # Kết nối SQLite WAL + khởi tạo 8+1 bảng (schema.sql)
│   ├── schema.sql           # DDL đầy đủ 8+1 bảng + indexes
│   ├── schemas.py           # Pydantic v2 models khớp 100% contracts/v1.schema.json
│   ├── auth.py              # Kiểm tra Bearer token + phân quyền theo home_id
│   ├── services/
│   │   ├── ingest.py        # Validate, dedup, conflict, unsynced, node_status
│   │   ├── labels.py        # Tạo/sửa nhãn, revision lock, re-link event
│   │   ├── events.py        # Event lifecycle, predictions, idempotency, LLM review
│   │   └── reports.py       # Đọc & sinh weekly_reports
│   ├── api/
│   │   ├── main.py          # FastAPI app + lifespan (khởi động MQTT client) + error handler
│   │   ├── v1.py            # 10 public endpoints /api/v1
│   │   └── internal_v1.py   # 4 internal endpoints /internal/v1
│   └── mqtt_client.py       # paho-mqtt subscribe iot/v1/+/+/telemetry & status
├── bot/
│   ├── main.py              # Telegram Bot Long Polling (python-telegram-bot hoặc aiogram)
│   └── keyboards.py         # Nút bấm tiếng Việt <-> mã lớp v1
├── reports/
│   └── weekly_calculator.py # Tính thống kê tuần & gọi llm/ sinh recommendations
├── scripts/
│   ├── seed_fixtures.py     # Nạp nhanh contracts/fixtures/ cho Phúc & Thành test ngay
│   ├── replay_demo.py       # Phát lại dữ liệu thật đã ghi để dự phòng khi bảo vệ demo
│   └── export_dataset.py    # Xuất CSV/JSON sạch (bỏ demo & unsynced) cho Thành train ML
└── tests/
    └── test_v1_api.py       # Tự động hóa đủ 5 kịch bản trong tests/integration/README.md
```

---

## 6. Kế hoạch triển khai gọn trong 2–3 tuần (cho Thuỷ)

| Giai đoạn | Mục tiêu bàn giao cụ thể | Kết nối với nhóm |
|---|---|---|
| **Tuần 1** (Ngày 1–6) | • Chốt `schema.sql` (8+1 bảng) trên SQLite WAL.<br>• Xong 10 endpoint `/api/v1` + 4 endpoint `/internal/v1` + Auth + Cursor + Idempotency.<br>• Xong `seed_fixtures.py` nạp mẫu từ `contracts/fixtures/` và pass validate theo `v1.schema.json`. | **Phúc** nối Dashboard vào `/api/v1` thật.<br>**Thành** test đọc `/readings` và ghi event/prediction. |
| **Tuần 2** (Ngày 7–13) | • Cài Mosquitto trên laptop + xong `mqtt_client.py` (`iot/v1/...`, LWT, dedup, unsynced, `missing_packets`).<br>• Xong **Telegram Bot Long Polling** (`backend/bot/`) gán/kết thúc/sửa nhãn.<br>• Xong 5 bài test tự động theo `tests/integration/README.md`. | **Tâm** bắn telemetry thật từ 1 nút ESP32 vào Mosquitto → vào DB → hiện lên API.<br>Cả nhóm bắt đầu thu dữ liệu mẫu & gán nhãn qua Bot. |
| **Tuần 3** (Ngày 14–20) | • Thay detector PM2.5 cũ bằng module `ml/` của Thành.<br>• Nối `llm/` của Phúc (review ca mơ hồ + gửi câu hỏi qua Bot + timeout fallback `503`).<br>• Xong `weekly_calculator.py` (F7) & `export_dataset.py` + `replay_demo.py` (kịch bản dự phòng khi bảo vệ). | Tích hợp hoàn chỉnh F1–F8 và diễn tập demo live 1 nút ESP32 + replay dự phòng. |

### 2 điểm nhỏ cần nhắn nhanh với Tâm & Thành trước khi bắt tay vào Tuần 1
1. **Với Tâm:** Xác nhận firmware chuyển sang topic `iot/v1/H01/N01/telemetry` & `/status` (JSON) theo đúng [contracts/fixtures/telemetry.json](../contracts/fixtures/telemetry.json). *(Vì chỉ còn 2–3 tuần, chưa cần mở thêm topic `/health` nếu Tâm chưa kịp làm).*
2. **Với Thành:** Thống nhất cách truyền `top_candidates` cho Backend khi gọi `llm/review` (gọn nhất là truyền kèm khi gọi hàm nội bộ `save_prediction(..., top_candidates=...)`).
