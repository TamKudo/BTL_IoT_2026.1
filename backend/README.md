# Backend v1 — Hướng dẫn chạy Broker, Backend & Mẫu API (Bàn giao M1)

> **Phụ trách:** Thuỷ (`backend/`) — FastAPI + SQLite (WAL) + Mosquitto MQTT + Telegram Bot (Long Polling).
>
> **Tài liệu API đầy đủ (15/15 endpoint v1):** [docs/tai_lieu_api/README.md](../docs/tai_lieu_api/README.md)
> **Định dạng Export Dataset cho ML (M1/M3A/M4):** [docs/EXPORT_FORMAT.md](../docs/EXPORT_FORMAT.md)
> **Kiến trúc & CSDL (8 + 1 bảng):** [BACKEND_ARCHITECTURE.md](../docs/BACKEND_ARCHITECTURE.md) · [DATABASE_SCHEMA.md](../docs/DATABASE_SCHEMA.md)

---

## 1. Cài đặt môi trường (chạy 1 lần)

Yêu cầu **Python 3.11+** (đã kiểm thử trên Python 3.12.10, Windows PowerShell). Mở terminal tại **thư mục gốc repo**:

```powershell
python -m pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

Mở file `.env` (file local, đã nằm trong `.gitignore`) và bật `MQTT_ENABLED=true` khi muốn Backend tự nhận gói từ Mosquitto:

```env
DB_PATH=indoor_v1.db
MQTT_ENABLED=true
MQTT_HOST=127.0.0.1
MQTT_PORT=1883
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173
API_TOKENS_JSON={"dev-home-h01":{"role":"user","homes":["H01"]},"dev-bot":{"role":"bot","homes":["H01"]},"dev-service":{"role":"service","homes":["*"]}}
BACKEND_API_BASE_URL=http://127.0.0.1:8000
BACKEND_BOT_TOKEN=dev-bot
```

---

## 2. Cài đặt & chạy Mosquitto MQTT Broker trên Windows

### Bước 1 — Tải và cài đặt Eclipse Mosquitto
1. Tải bản cài đặt Windows (64-bit `.exe`) tại: `https://mosquitto.org/download/`
2. Cài giữ nguyên cấu hình mặc định (thư mục cài đặt mặc định là `C:\Program Files\mosquitto\`, tự đăng ký **Windows Service** tên `Mosquitto Broker`).

### Bước 2 — Khởi động hoặc kiểm tra Broker
Mở một cửa sổ PowerShell và chạy:

```powershell
& "C:\Program Files\mosquitto\mosquitto.exe" -v
```

- Nếu thấy `Opening ipv4 listen socket on port 1883` → Broker đã bật (giữ cửa sổ này mở).
- Nếu báo `Error: Only one usage of each socket address...` trên cổng `1883` → **Windows Service `Mosquitto Broker` đang chạy sẵn ngầm rồi**, bạn dùng luôn được mà không cần mở thêm cửa sổ này *(có thể kiểm tra/bật/tắt tại `Win + R` → `services.msc` → **Mosquitto Broker**)*.

### Bước 3 — Đăng ký nghe topic để quan sát gói tin (tùy chọn để debug)
Mở một cửa sổ PowerShell riêng để xem trực tiếp mọi gói tin v1 đi qua Broker:

```powershell
& "C:\Program Files\mosquitto\mosquitto_sub.exe" -h 127.0.0.1 -t "iot/v1/#" -v
```

**Quy ước topic MQTT v1 (QoS 1):**
| Loại bản tin | Topic | Retain |
|---|---|---|
| Dữ liệu cảm biến (1 Hz) | `iot/v1/{home_id}/{node_id}/telemetry` | `false` |
| Trạng thái online & LWT offline | `iot/v1/{home_id}/{node_id}/status` | `true` |

> **Lưu ý khi ghép ESP32 thật qua Wi-Fi/Hotspot (M2):** Mặc định Mosquitto v2 chạy ở chế độ `local only` (`127.0.0.1`). Khi Tâm kết nối ESP32 từ mạng LAN vào laptop chạy Broker, cần khởi động Mosquitto với file cấu hình có `listener 1883` (kèm tài khoản/mật khẩu) và mở Windows Firewall cho cổng TCP `1883`.

**Khi thu dữ liệu thật:** Backend giữ phiên MQTT bằng `MQTT_CLIENT_ID` cố định
và `clean_session=False`. Bổ sung các dòng sau vào cấu hình Mosquitto để
phiên và các gói QoS 1 đang chờ còn tồn tại sau khi broker khởi động lại.
Thay đường dẫn bằng thư mục local có quyền ghi trên máy của bạn.

```conf
persistence true
persistence_location D:/Documents/BTL_IoT_2026.1/local/
persistence_file mosquitto-pilot.db
autosave_interval 30
max_queued_messages 2400
```

Trong lần cấu hình đầu tiên, bật broker, bật một backend với ID cố định,
đợi broker báo `Sending SUBACK` cho backend, rồi mới cấp nguồn cho ESP32.
Khi thử restart broker, dùng `Ctrl+C` để Mosquitto lưu phiên trước khi tắt.
Giới hạn 2.400 gói chờ đủ cho bộ đệm 1.200 mẫu của một nút pilot. PUBACK
của Mosquitto xác nhận broker nhận gói. Nếu laptop tắt đột ngột, các gói
broker chưa kịp lưu xuống đĩa vẫn có thể mất.

---

## 3. Khởi động Backend v1 & kiểm tra luồng MQTT → DB → API

### Bước 1 — Nạp dữ liệu mẫu chuẩn từ `contracts/fixtures/` *(idempotent, chạy nhiều lần an toàn)*
Tại thư mục gốc repo:

```powershell
python -m backend.scripts.seed_fixtures --db indoor_v1.db
```

Lệnh này tạo sẵn hộ `H01`/`H02`, các nút `N01`/`N03`/`N02`, mẫu `sensor_readings`, `label_sessions`, `detected_events` + `predictions` (ML + LLM) và `weekly_reports` để Thành và Phúc test ngay.

### Bước 2 — Chạy FastAPI Backend (kèm MQTT Subscriber)

```powershell
uvicorn backend.app.api.main:create_app --factory --reload
```

- **Health check:** `http://127.0.0.1:8000/health` → `{"ok": true}`
- **Swagger UI:** `http://127.0.0.1:8000/docs`
  - Bấm nút **Authorize** góc trên bên phải, nhập:
    - `dev-home-h01` để test toàn bộ `/api/v1/*` của hộ `H01` (Dashboard / Frontend).
    - `dev-service` để test nhóm `/internal/v1/*` (ML / LLM).
- **Bật điều phối ML realtime (`ML_PIPELINE_MODE` trong `.env`):**
  - `off` *(mặc định)*: tắt điều phối ML tự động khi nhận MQTT.
  - `rule`: tự động gắn pipeline của Thành (`ml.detector.PM25Detector` + `ml.features.extract_features` + `ml.baseline.build_rule_prediction`) qua `ThanhMlPipelineAdapter` vào hàng đợi nền không chặn MQTT; tự tạo sự kiện, dự đoán mốc `30s/60s/120s/final` và tự gọi LLM review khi `decision_status = 'uncertain'`. Nếu nhánh hiện tại chưa có đủ module `ml/` thì tự tắt an toàn (không làm sập server).
  - `model`: tự động tải `ml.pipeline.create_pipeline()` khi Thành hoàn thiện mô hình RF/XGB (tự fallback an toàn nếu chưa có).
- **Bật LLM Review cục bộ (`LLM_REVIEW_MODE` trong `.env`):**
  - `off` *(mặc định)*: chưa gắn reviewer, `POST /internal/v1/llm/review` trả `503 SERVICE_UNAVAILABLE` và giữ nguyên ML gốc.
  - `mock`: tự động gắn `llm.mock_reviewer.mock_review` của Phúc vào `app.state.llm_reviewer` (timeout `LLM_TIMEOUT_S=10` giây, ẩn danh hóa trước khi gọi).
  - `real`: tự động tải `llm.reviewer.review` khi Phúc hoàn thiện L3 (nếu chưa có module thì tự fallback về `503` an toàn, không làm sập server).

### Bước 3 — Bắn thử gói MQTT v1 qua Mosquitto thật *(ESP32 giả lập)*
Mở terminal mới tại thư mục gốc repo:

```powershell
python -m backend.scripts.mqtt_publish_fixtures
```

- Ở cửa sổ `mosquitto_sub` sẽ thấy 6 gói `iot/v1/H01/N01/...` đi qua (gồm 1 cặp gói trùng kiểm chứng chống trùng QoS 1, 1 gói thiếu cảm biến `null`, 1 gói `time_synced=false` và 1 gói `reboot`).
- Gọi `GET /api/v1/nodes/N01/status` trong vòng 30 giây sẽ thấy `"online": true`.
- Kiểm tra LWT offline ngay lập tức bằng lệnh:

```powershell
python -m backend.scripts.mqtt_publish_fixtures --send-lwt
```

### Bước 4 — Phát lại kịch bản demo & dự phòng bảo vệ (`replay_demo.py`, M3B/M5/M6)
Khi cần chạy chuỗi dài kích hoạt đủ mốc `30s/60s/120s/final` hoặc làm phương án dự phòng lúc mất kết nối ESP32:

```powershell
# Phát lại kịch bản chiên xào (155s) tua nhanh 5x (~31 giây) vào Mosquitto thật:
python -m backend.scripts.replay_demo --scenario frying --speed 5

# Phát lại kịch bản đông người / bí phòng (85s) tua nhanh 5x (kích hoạt câu hỏi Telegram):
python -m backend.scripts.replay_demo --scenario occupied_room --speed 5

# Phát lại từ bản export thật (readings.jsonl) hoặc trực tiếp từ SQLite DB đã thu:
python -m backend.scripts.replay_demo --input exports/m4/readings.jsonl --speed 2
python -m backend.scripts.replay_demo --from-db indoor_v1.db --node N01 --speed 2

# Xuất bản ghi replay ẩn danh đã kiểm tra để dự phòng M6 (chưa cần kết nối Broker):
python -m backend.scripts.replay_demo --from-db indoor_v1.db --node N01 --keep-timestamps --export-jsonl demo_backup.jsonl --dry-run
```

---

## 4. (Tùy chọn) Chạy Telegram Bot Long Polling (F3)

Điền `TELEGRAM_BOT_TOKEN` (từ `@BotFather`) và `TELEGRAM_CHAT_HOMES_JSON` trong `.env`:

```env
TELEGRAM_BOT_TOKEN=<token_tu_BotFather>
TELEGRAM_CHAT_HOMES_JSON={"<chat_id>":{"home_id":"H01","room_id":"R01"}}
```

Chạy ở một terminal riêng (khi Backend đang bật):

```powershell
python -m backend.bot.main
```

*(Nếu chưa biết `<chat_id>`, để tạm `TELEGRAM_CHAT_HOMES_JSON={}`, chạy Bot rồi nhắn `/start` trên Telegram — Bot sẽ trả về mã `chat_id` của bạn).*

---

## 5. Mẫu Request & Response `GET /api/v1/readings` (Bàn giao M1)

### Request thử nghiệm (PowerShell)

```powershell
curl.exe -s -H "Authorization: Bearer dev-home-h01" "http://127.0.0.1:8000/api/v1/readings?home_id=H01&node_id=N01&limit=2"
```

### Response mẫu (`200 OK`, đúng schema `contracts/v1.schema.json`)

Ví dụ bên dưới gồm **1 mẫu đầy đủ** (`seq: 120`) và **1 mẫu có cảm biến lỗi/warming_up/stale** (`seq: 121`, toàn bộ giá trị đo tương ứng trả `null`) để ML và Dashboard đối chiếu ngay:

```json
{
  "items": [
    {
      "schema_version": "1.0",
      "home_id": "H01",
      "room_id": "R01",
      "node_id": "N01",
      "boot_id": "B001",
      "seq": 121,
      "uptime_ms": 121000,
      "timestamp": "2026-11-26T01:00:01.000Z",
      "pm25": null,
      "pm10": null,
      "voc_raw": null,
      "co2": null,
      "temperature": null,
      "humidity": null,
      "scd40_sample_at": null,
      "time_synced": true,
      "sensor_flags": {
        "sds011": "error",
        "sgp40": "warming_up",
        "scd40": "stale"
      },
      "received_at": "2026-11-26T01:00:01.120Z"
    },
    {
      "schema_version": "1.0",
      "home_id": "H01",
      "room_id": "R01",
      "node_id": "N01",
      "boot_id": "B001",
      "seq": 120,
      "uptime_ms": 120000,
      "timestamp": "2026-11-26T01:00:00.000Z",
      "pm25": 12.0,
      "pm10": 18.0,
      "voc_raw": 25000,
      "co2": 650.0,
      "temperature": 25.4,
      "humidity": 62.1,
      "scd40_sample_at": "2026-11-26T00:59:57.000Z",
      "time_synced": true,
      "sensor_flags": {
        "sds011": "ok",
        "sgp40": "ok",
        "scd40": "ok"
      },
      "received_at": "2026-11-26T01:00:00.120Z"
    }
  ],
  "next_cursor": null
}
```

**Lưu ý quy ước cho ML & Frontend:**
- Mọi timestamp trả về theo **ISO 8601 UTC** (`...Z`); Dashboard tự đổi sang `Asia/Ho_Chi_Minh` (`UTC+7`) khi hiển thị.
- Khi `sensor_flags.<sensor> != "ok"`, mọi giá trị đo của cảm biến đó là **`null`** (tuyệt đối không coi là `0`).
- Các gói chưa đồng bộ thời gian (`time_synced: false`) được tách riêng trong CSDL và **không xuất hiện** trong `/api/v1/readings` hay đầu vào ML.
- Kết quả sắp xếp giảm dần theo `(timestamp, node_id, boot_id, seq)`; khi còn trang tiếp theo, truyền lại giá trị `next_cursor` cùng bộ lọc ban đầu vào tham số `cursor`.

---

## 6. Chạy kiểm thử tự động

```powershell
python -m unittest discover -s backend/tests -v
python -m unittest discover -s tests -v
python contracts/check_fixtures.py
```
