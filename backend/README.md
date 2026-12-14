# Backend v1 — Hướng dẫn chạy Broker, Backend & Mẫu API (Bàn giao M1)

> **Phụ trách:** Thuỷ (`backend/`) — FastAPI + SQLite (WAL) + Mosquitto MQTT + Telegram Bot (Long Polling).
>
> **Tài liệu API đầy đủ (15/15 endpoint v1):** [docs/tai_lieu_api/README.md](../docs/tai_lieu_api/README.md)
> **Định dạng Export Dataset cho ML (M1/M3A/M4):** [docs/EXPORT_FORMAT.md](../docs/EXPORT_FORMAT.md)
> **Kịch bản demo theo từng terminal:** [DEMO_RUNBOOK.md](../docs/DEMO_RUNBOOK.md)
> **Kiến trúc & CSDL (8 + 1 bảng):** [BACKEND_ARCHITECTURE.md](../docs/BACKEND_ARCHITECTURE.md) · [DATABASE_SCHEMA.md](../docs/DATABASE_SCHEMA.md)

---

## 1. Cài đặt môi trường (chạy 1 lần)

Yêu cầu **Python 3.11+** (đã kiểm thử trên Python 3.12.10, Windows PowerShell). Mở terminal tại **thư mục gốc repo**:

```powershell
python -m pip install -r backend/requirements.txt -r ml/requirements.txt
Copy-Item .env.example .env
```

Mở file `.env` (file local, đã nằm trong `.gitignore`) và bật `MQTT_ENABLED=true` khi muốn Backend tự nhận gói từ Mosquitto:

```env
DB_PATH=indoor_v1.db
MQTT_ENABLED=true
MQTT_HOST=127.0.0.1
MQTT_PORT=1883
ML_PIPELINE_MODE=model
ML_MODEL_PATH=local/ml09/synthetic-h01-v0.3-rf-realtime-v1
LLM_REVIEW_MODE=mock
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

### Bước 2 — Khởi động Broker *(bắt buộc luôn bật khi chạy hệ thống)*
> **Vai trò của Mosquitto Broker:** Mosquitto là **trạm trung chuyển bắt buộc** (không chỉ để xem log). ESP32 thật hoặc `replay_demo.py` gửi (**publish**) gói lên Broker → Broker chuyển xuống **Backend** (vốn đã đăng ký **subscribe** `iot/v1/+/+/telemetry` và `/status`). Cờ `-v` chỉ giúp in log ra màn hình để dễ theo dõi.

Tại thư mục gốc repo, tạo file cấu hình `local\mosquitto-demo.conf` **1 lần** *(đã nằm trong `.gitignore`)*:

```powershell
New-Item -ItemType Directory -Force local | Out-Null
@'
listener 1883
allow_anonymous true
'@ | Set-Content local\mosquitto-demo.conf
```

Mỗi lần chạy hệ thống, bật Broker trước bằng lệnh sau *(giữ cửa sổ này mở)*:

```powershell
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\local\mosquitto-demo.conf -v
```

- Đợi thấy dòng `Opening ipv4 listen socket on port 1883` → Broker đã bật (nhận được cả `127.0.0.1` lẫn ESP32 trong LAN).
- Nếu báo `Error: Only one usage of each socket address...` (hoặc ESP32 nối LAN nhưng Backend không nhận được do trùng 2 Broker) → tắt Windows Service `Mosquitto Broker` bằng PowerShell quyền Administrator (`net stop mosquitto`) rồi chạy lại lệnh trên.
- Nếu chỉ test nội bộ trên 1 máy (không dùng ESP32 qua Wi-Fi), có thể chạy gọn `& 'C:\Program Files\mosquitto\mosquitto.exe' -v`.

### Bước 3 — Đăng ký nghe topic để quan sát gói tin (tùy chọn để debug)
Chạy ở **một cửa sổ PowerShell riêng** *(chỉ chạy sau khi Bước 2 đã bật Broker)* để xem trực tiếp mọi gói tin v1 đi qua Broker:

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

### Bước 2 — Chạy FastAPI Backend (kèm MQTT Subscriber & ML Orchestrator)

Khi dùng `ML_PIPELINE_MODE=model`, chuẩn bị artifact RF realtime một lần từ
export v0.3 và dataset ML-06 đã khóa:

```powershell
python -m ml.runtime_model --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out local/ml09/synthetic-h01-v0.3-rf-realtime-v1
```

Artifact này có pipeline riêng cho `detected_at + 30/60/120s` và kết quả cuối.
Backend kiểm tra hash, revision đặc trưng và dependency trước khi nạp; artifact
không hợp lệ sẽ báo lỗi khởi động. Nếu chưa có artifact, dùng
`ML_PIPELINE_MODE=rule` cho baseline. Xem [bàn giao ML09](../ml/ML09_RESULTS.md).

Tại thư mục gốc repo *(không dùng `--reload` khi bật MQTT `clean_session=False` để tránh tạo 2 kết nối trùng `MQTT_CLIENT_ID`)*:

```powershell
python -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

- **Health check:** `http://127.0.0.1:8000/health` → `{"ok": true}`
- **Swagger UI:** `http://127.0.0.1:8000/docs`
  - Bấm nút **Authorize** góc trên bên phải, nhập:
    - `dev-home-h01` để test toàn bộ `/api/v1/*` của hộ `H01` (Dashboard / Frontend).
    - `dev-service` để test nhóm `/internal/v1/*` (ML / LLM).
- **Bật điều phối ML realtime (`ML_PIPELINE_MODE` trong `.env`):**
  - `off` *(mặc định)*: tắt điều phối ML tự động khi nhận MQTT.
  - `rule`: tự động gắn pipeline của Thành (`ml.detector.PM25Detector` + `ml.features.extract_features` + `ml.baseline.build_rule_prediction`) qua `ThanhMlPipelineAdapter` vào hàng đợi nền không chặn MQTT; tự tạo sự kiện, dự đoán mốc `30s/60s/120s/final` và tự gọi LLM review khi `decision_status = 'uncertain'`. Nếu nhánh hiện tại chưa có đủ module `ml/` thì tự tắt an toàn (không làm sập server).
  - `model`: tải `ml.pipeline.create_pipeline()` và artifact RF realtime từ `ML_MODEL_PATH`; kiểm tra hash/revision/dependency trước khi nạp. Artifact hợp lệ phải được chuẩn bị trước theo ML09.
- **Bật LLM Review cục bộ (`LLM_REVIEW_MODE` trong `.env`):**
  - `off` *(mặc định)*: chưa gắn reviewer, `POST /internal/v1/llm/review` trả `503 SERVICE_UNAVAILABLE` và giữ nguyên ML gốc.
  - `mock`: tự động gắn `llm.mock_reviewer.mock_review` của Phúc vào `app.state.llm_reviewer` (timeout `LLM_TIMEOUT_S=10` giây, ẩn danh hóa trước khi gọi).
  - `real`: tự động tải `llm.reviewer.review` (L3 — gọi OpenAI qua `OPENAI_API_KEY` trong `.env`; nếu thiếu key hoặc lỗi mạng thì tự fallback `503` an toàn và giữ nguyên kết quả ML).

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
Cần bật sẵn **Mosquitto (Mục 2)** và **Backend (Bước 2)** *(dùng `ML_PIPELINE_MODE=model` với artifact ML09, hoặc `rule` cho baseline; `LLM_REVIEW_MODE=mock` hoặc `real` khi có key)* trước khi phát lại:

```powershell
# Kịch bản tổng hợp 3 sự kiện (250s):
python -m backend.scripts.replay_demo --scenario pilot_demo --speed 1 --send-lwt

# Kiểm tra các sự kiện ML & kết quả LLM review sau khi phát lại xong:
curl.exe -s -H "Authorization: Bearer dev-home-h01" "http://127.0.0.1:8000/api/v1/events?home_id=H01&limit=5"
# Xem chi tiết 1 sự kiện cụ thể (gồm đầy đủ dự đoán ML gốc và bản ghi LLM review):
curl.exe -s -H "Authorization: Bearer dev-home-h01" "http://127.0.0.1:8000/api/v1/events/<event_id>"

# Các kịch bản khác (frying 200s; occupied_room 130s):
python -m backend.scripts.replay_demo --scenario frying --speed 1 --send-lwt
python -m backend.scripts.replay_demo --scenario occupied_room --speed 1 --send-lwt

# Phát lại export/DB để xem ingest; tua nhanh không chứng minh dự đoán sớm:
python -m backend.scripts.replay_demo --input exports/m4/readings.jsonl --speed 2
python -m backend.scripts.replay_demo --from-db indoor_v1.db --node N01 --from 2026-12-09T16:03:00Z --to 2026-12-09T16:07:30Z --speed 5

# Xuất bản ghi replay ẩn danh đã kiểm tra để dự phòng M6 (không cần bật Broker):
python -m backend.scripts.replay_demo --from-db indoor_v1.db --node N01 --keep-timestamps --export-jsonl local/demo_backup.jsonl --dry-run
```

> **Lưu ý khi test replay từ DB thu thật:** Nếu Backend đang dùng chung `DB_PATH=indoor_v1.db`, các gói replay sẽ được ghi nối thêm vào `indoor_v1.db`. Để giữ sạch DB thu thật, đặt tạm `DB_PATH=local/replay_test.db` trong `.env` (nạp node bằng `python -m backend.scripts.seed_fixtures --db local/replay_test.db`), trong khi lệnh replay vẫn đọc nguồn từ `--from-db indoor_v1.db`.

### Bước 5 — Tính báo cáo phơi nhiễm tuần kèm khuyến nghị R1 (`weekly_calculator.py`, F7)
```powershell
# Tính báo cáo tuần (bắt đầu từ ngày Thứ Hai địa phương) và tự sinh khuyến nghị từ llm/weekly_recommender.py:
python -m backend.reports.weekly_calculator --home H01 --week-start 2026-12-07
# Nếu đang test trên DB tách riêng local/replay_test.db:
python -m backend.reports.weekly_calculator --db local/replay_test.db --home H01 --week-start 2026-12-07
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

## 5. Chạy & nạp Firmware ESP32 (`firmware/`, SDS011 + SGP40 + SCD40)

Chạy trong thư mục `firmware/` trên Windows PowerShell *(đổi `COM4` thành cổng thực tế trong Device Manager; nếu `pio` chưa có trong PATH thì thay `pio` bằng `& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe"`)*:

### Chạy không cần build lại
- **Chạy ngay không cần lệnh:** ESP32 tự chạy firmware đã nạp sẵn trong flash ngay khi cấp nguồn (cắm USB laptop hoặc sạc 5V ổn định).
- **Chỉ mở Serial Monitor xem log** *(không build, không nạp lại)*:
  ```powershell
  cd firmware
  pio device monitor -p COM4 -b 115200
  ```
- **Chỉ nạp lại bản đã build sẵn mà không biên dịch lại:**
  ```powershell
  cd firmware
  pio run -e sensor-node -t nobuild -t upload --upload-port COM4
  ```

### Build & nạp lại (khi mới sửa `firmware/src/config.h` hoặc cập nhật code)
Đóng Serial Monitor trước khi upload:

```powershell
cd firmware

# Build + nạp + mở luôn Serial Monitor trong 1 lệnh:
pio run -e sensor-node -t upload -t monitor --upload-port COM4 --monitor-port COM4

# Hoặc chạy tách từng bước:
pio run -e sensor-node
pio run -e sensor-node -t upload --upload-port COM4
pio device monitor -p COM4 -b 115200
```

> **Lưu ý khi nối ESP32 thật vào Mosquitto trên Windows:**
> - Điền Wi-Fi **2.4 GHz** (có Internet để ESP32 đồng bộ giờ NTP `time_synced: true`) và IP LAN hiện tại của laptop (`ipconfig`) vào `firmware/src/config.h`; trong `.env` của Backend vẫn giữ `MQTT_HOST=127.0.0.1`.
> - Nếu ESP32 dừng ở `MQTT connecting`, mở PowerShell quyền **Administrator** để tắt service ngầm, xóa rule chặn cũ (nếu có) và mở cổng `1883`:
>   ```powershell
>   net stop mosquitto
>   sc.exe config mosquitto start= demand
>   netsh advfirewall firewall delete rule name="mosquitto" dir=in
>   netsh advfirewall firewall add rule name="Mosquitto MQTT 1883" dir=in action=allow protocol=TCP localport=1883
>   ```

---

## 6. Mẫu Request & Response `GET /api/v1/readings` (Bàn giao M1)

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

<<<<<<< Updated upstream
## 6. Sinh dataset giả lập v0.3 cho ML

[`build_synthetic_pilot_dataset.py`](scripts/build_synthetic_pilot_dataset.py) dùng
script v3 của nhóm để sinh **dữ liệu mô phỏng hoàn toàn**, thay bộ sinh dựa trên
baseline pilot trước đây. Các khoảng tín hiệu là giả định; không phải số đo cảm
biến thật. Script giữ seed `20261213`, 6 ngày (02–07/12/2026), 3 phiên/ngày,
7 lớp nguồn và nền, có nguồn yếu/mạnh, phân bố tín hiệu chồng lấn và sensor dropout.

Chạy tại gốc repo, chọn thư mục đầu ra mới:

```powershell
python -m backend.scripts.build_synthetic_pilot_dataset --out local/synthetic-h01-v0.3-rebuilt
# Hoặc truyền đường dẫn theo cách của script gốc:
python -m backend.scripts.build_synthetic_pilot_dataset local/synthetic-h01-v0.3-copy
```

Mỗi lần sinh đủ **73.698 readings và 144 nhãn** vào `readings.jsonl`,
`labels.json`, `manifest.json`; hash SHA-256 được tính từ đúng byte ghi ra file.
Khi SCD40 khác `ok`, `co2`, `temperature`, `humidity` và `scd40_sample_at` đều
là Python `None`, được ghi thành JSON `null`. Dòng timestamp dùng
`scd[4] if fresh else None`, tránh lỗi 527 reading `stale` giữ timestamp cũ.

Script xác thực model v1 trước khi ghi và từ chối ghi đè nếu đã có file dataset
trong thư mục đích. Không cần DB pilot hoặc sklearn để sinh dữ liệu. Các tùy chọn
cũ `--source-db`, `--work-db`, `--version`, `--days`, `--seed` không còn áp dụng;
cấu hình v0.3 được giữ cố định theo script nhóm cung cấp.

=======
>>>>>>> Stashed changes
## 7. Chạy kiểm thử tự động

```powershell
python -m unittest discover -s backend/tests -v
python -m unittest discover -s tests -v
python contracts/check_fixtures.py
```
