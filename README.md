# Hệ thống IoT nhận diện nguồn phát thải trong nhà

Demo một ESP32 với **SDS011 + SGP40 + SCD40**, Mosquitto MQTT, FastAPI, SQLite, Telegram Bot và dashboard React/Vite. Contract v1 hiện dùng tên cảm biến thật: `sensor_flags.sds011`, `sgp40`, `scd40`; SDS011 gửi PM2.5/PM10, SGP40 gửi VOC raw, SCD40 gửi CO₂/nhiệt độ/độ ẩm. Xem [contract](docs/Data_API_Contract.md) và [tài liệu firmware](firmware/SENSOR_NODE.md).

## Chuẩn bị trên Windows PowerShell

Chạy tại thư mục gốc repo. Cần Python 3.12, Node.js 20.19+ hoặc 22.12+, PlatformIO CLI và Mosquitto.

```powershell
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path firmware\src\config.h)) { Copy-Item firmware\src\config.example.h firmware\src\config.h }
cd frontend
& 'C:\Program Files\nodejs\npm.cmd' ci
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
cd ..
```

Trên máy demo có thể dùng `local\backend-venv\Scripts\python.exe` thay cho `.venv\Scripts\python.exe`. Điền Wi-Fi **2,4 GHz** và IP LAN của laptop vào `firmware/src/config.h`; điền `MQTT_ENABLED=true`, `MQTT_HOST`, `DB_PATH=indoor_v1.db` cùng token cục bộ vào `.env`. Trong `frontend/.env.local`, đặt `VITE_USE_MOCK=false`, `VITE_API_BASE_URL=http://127.0.0.1:8000` và `VITE_API_TOKEN` bằng token có quyền xem nhà `H01`. Không commit mật khẩu, token hoặc chat ID.

## Chạy hệ thống

Mỗi khối sau dùng một terminal PowerShell riêng, tại thư mục gốc.

**1. Broker MQTT (nghe cả `127.0.0.1` lẫn IP LAN).** Tạo file cấu hình `local\mosquitto-demo.conf` một lần rồi bật Broker *(giữ cửa sổ này mở)*; ví dụ sau chỉ dùng trong mạng thử nghiệm tin cậy:

```powershell
# Chạy 1 lần nếu chưa có local\mosquitto-demo.conf:
New-Item -ItemType Directory -Force local | Out-Null
@'
listener 1883
allow_anonymous true
'@ | Set-Content local\mosquitto-demo.conf

# Lệnh bật Broker mỗi lần chạy hệ thống (tại thư mục gốc repo):
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\local\mosquitto-demo.conf -v
```

Nếu dùng bản Mosquitto di động trong `local\mosquitto`, thay bằng `& .\local\mosquitto\mosquitto.exe -c .\local\mosquitto-demo.conf -v`. Nếu báo trùng cổng `1883` với Windows Service, tắt service bằng `net stop mosquitto` (PowerShell Admin) trước khi chạy lại. Khi nối ESP32, đảm bảo ESP32 và laptop cùng LAN, mở TCP 1883 trên Windows Firewall và đặt `MQTT_HOST` trong `firmware/src/config.h` bằng IP LAN (`ipconfig`).

**2. Backend nhận MQTT và lưu SQLite:**

```powershell
& .\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

**3. Dashboard React/Vite:**

```powershell
cd frontend
& 'C:\Program Files\nodejs\npm.cmd' run dev
```

Mở `http://localhost:5173`. Trang Tổng quan hiện PM2.5/PM10, CO₂, nhiệt độ, độ ẩm, cờ cảm biến và xu hướng CO₂/độ ẩm. Giao diện lấy dữ liệu từ backend theo chu kỳ cấu hình `VITE_POLL_MS`; SCD40 có mẫu mới khoảng mỗi 5 giây. Xem [hướng dẫn frontend](frontend/README.md).

**4. Telegram Bot** (nếu đã cấu hình token trong `.env`):

```powershell
$env:PYTHONIOENCODING='utf-8'
& .\.venv\Scripts\python.exe -u -m backend.bot.main
```

## Build, nạp và đọc ESP32

Đấu SDS011 TX → D16, RX → D17, nguồn 5V; SGP40 và SCD40 cùng SDA → D21, SCL → D22, nguồn 3V3; tất cả chung GND. Trước khi nối SDS011 TX, xác nhận mức HIGH tại D16 không vượt 3,3V hoặc dùng chuyển mức. Rút nguồn khi đổi dây.

```powershell
cd firmware
pio run -e sensor-node
pio run -e sensor-node -t upload --upload-port COM5
pio device monitor -p COM5 -b 115200
```

Đổi COM5 thành cổng thực. Đóng Serial Monitor trước khi upload. Trên máy demo nếu `pio` chưa có trong PATH, dùng `& 'C:\Users\minht\.platformio\penv\Scripts\pio.exe'` thay cho `pio`.

## Kiểm thử

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
& .\.venv\Scripts\python.exe contracts/check_fixtures.py
& .\.venv\Scripts\ruff.exe check backend/app backend/tests
cd frontend
& 'C:\Program Files\nodejs\npm.cmd' test
& 'C:\Program Files\nodejs\npm.cmd' run build
```

Chi tiết backend: [backend/README.md](backend/README.md). Tài liệu kiến trúc: [docs/BACKEND_ARCHITECTURE.md](docs/BACKEND_ARCHITECTURE.md).
