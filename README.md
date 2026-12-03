# Hệ thống IoT nhận diện nguồn phát thải trong nhà

Demo một ESP32, ba cảm biến **SDS011 + SGP40 + SCD40**, Mosquitto MQTT, FastAPI, SQLite, Telegram Bot và dashboard tĩnh. Làm việc trong PowerShell tại thư mục gốc repo. Firmware đang dùng environment PlatformIO `sensor-node`; `esp32dev` là prototype cũ.

## Sơ đồ và dữ liệu

| Cảm biến | Kết nối ESP32 | Dữ liệu |
|---|---|---|
| SDS011 | TX → D16 (RX2), RX → D17 (TX2), nguồn 5V, GND chung | PM2.5, PM10 |
| SGP40 | SDA → D21, SCL → D22, nguồn 3V3, GND chung | VOC raw, I²C 0x59 |
| SCD40 | SDA → D21, SCL → D22, nguồn 3V3, GND chung | CO₂, nhiệt độ, độ ẩm, I²C 0x62 |

Trước khi nối SDS011 TX vào D16, xác nhận mức HIGH tại D16 không vượt 3,3V hoặc dùng chuyển mức/chia áp. Rút nguồn khi đổi dây. SGP40 và SCD40 dùng chung bus vì địa chỉ I²C khác nhau.

**Tương thích contract v1:** khóa `sensor_flags.pms5003` biểu thị SDS011 và `sensor_flags.sgp41` biểu thị SGP40. Với phần cứng này, `pm1`, toàn bộ `particles_gt_*` và `nox_raw` là `null`. Xem [Data API Contract](docs/Data_API_Contract.md). Fixture trong `contracts/fixtures` là dữ liệu giả lập cũ, không phải mẫu cảm biến thực.

## Chuẩn bị lần đầu

Cần Python 3.12, PlatformIO CLI, Mosquitto và Windows PowerShell. Nếu `python` trỏ nhầm Python MSYS2, dùng `py -3.12`. Các lệnh dưới đây giả định đang ở thư mục gốc.

```powershell
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path firmware\src\config.h)) { Copy-Item firmware\src\config.example.h firmware\src\config.h }
```

Điền Wi-Fi **2,4 GHz** và IP LAN của laptop vào `firmware/src/config.h`; điền cấu hình backend vào `.env`. Đặt `MQTT_ENABLED=true`, `MQTT_HOST` trùng địa chỉ broker, `DB_PATH=indoor_v1.db`. Điền token Telegram cục bộ khi dùng bot. Không đưa mật khẩu, token hoặc chat ID vào Git hay chat.

Nếu đã có `local\backend-venv\Scripts\python.exe` trên máy demo, có thể dùng Python đó thay `.venv\Scripts\python.exe` trong các lệnh tiếp theo.

## Chạy hệ thống

Mỗi khối trong một cửa sổ PowerShell riêng, tại thư mục gốc. ESP32 phải dùng cùng mạng LAN với laptop; `ipconfig` cho biết IP LAN. Mosquitto mặc định thường chỉ nghe localhost, nên ESP32 cần một listener LAN. Ví dụ cấu hình broker cục bộ cho mạng thử nghiệm:

```powershell
New-Item -ItemType Directory -Force local | Out-Null
@'
listener 1883
allow_anonymous true
'@ | Set-Content local\mosquitto-demo.conf
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\local\mosquitto-demo.conf -v
```

Chỉ dùng cấu hình anonymous trong LAN thử nghiệm tin cậy. Nếu cổng 1883 đã được service Mosquitto chiếm, dùng service đã cấu hình LAN hoặc dừng service theo hướng dẫn quản trị Windows. Đặt cùng IP broker trong `.env` và `firmware/src/config.h`; nếu bị chặn, mở TCP 1883 trong Windows Firewall.

Backend:

```powershell
& .\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

Dashboard:

```powershell
& .\.venv\Scripts\python.exe -m http.server 5173 --directory frontend
```

Telegram Bot (chỉ chạy sau khi đã điền `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_HOMES_JSON`, `BACKEND_BOT_TOKEN` trong `.env`):

```powershell
$env:PYTHONIOENCODING='utf-8'
& .\.venv\Scripts\python.exe -u -m backend.bot.main
```

Mở `http://127.0.0.1:5173`, nhập API URL `http://127.0.0.1:8000` và bearer token có quyền xem nhà `H01`. API docs: `http://127.0.0.1:8000/docs`. Xem gói MQTT bằng `& 'C:\Program Files\mosquitto\mosquitto_sub.exe' -h <IP_LAN> -t 'iot/v1/#' -v` trong terminal riêng.

## Build, nạp và đọc cảm biến

Đổi `COM5` theo cổng thật trong Device Manager. Đóng Serial Monitor trước khi nạp. PlatformIO tự tải thư viện/toolchain đã khai báo trong `firmware/platformio.ini`.

```powershell
cd firmware
pio run -e sensor-node
pio run -e sensor-node -t upload --upload-port COM5
pio device monitor -p COM5 -b 115200
```

Quay lại repo bằng `cd ..`. Trên máy demo nếu `pio` chưa có trong PATH, dùng `& 'C:\Users\minht\.platformio\penv\Scripts\pio.exe'` thay `pio`. Có thể đọc log giới hạn 15 giây từ thư mục gốc:

```powershell
& 'C:\Users\minht\.platformio\penv\Scripts\python.exe' firmware\scripts\read_serial.py COM5 15
```

Log `SDS011 PM2.5/PM10` là số đo bụi. SGP40 cần ACK ở `0x59`; SCD40 cần phản hồi ở `0x62`. Log firmware hiện ghi `SCD40` cho kênh CO₂. `not responding` nghĩa là chưa có mẫu mới từ cảm biến đó; kiểm tra nguồn 3V3, GND chung, SDA/D21, SCL/D22 và tiếp xúc chân trước khi dùng dữ liệu.

## Kiểm tra luồng và kiểm thử

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
& .\.venv\Scripts\python.exe contracts/check_fixtures.py
ruff check backend/app backend/tests
```

`ruff` cần có trong PATH. Dữ liệu fixture chỉ để thử API; nếu cần nạp mẫu, dùng DB riêng để không lẫn dữ liệu thật:

```powershell
& .\.venv\Scripts\python.exe -m backend.scripts.seed_fixtures --db local\fixture-demo.db
```

Tài liệu chi tiết: [backend](backend/README.md), [firmware](firmware/SENSOR_NODE.md), [frontend](frontend/README.md), [kiến trúc](docs/BACKEND_ARCHITECTURE.md), [schema DB](docs/DATABASE_SCHEMA.md).
