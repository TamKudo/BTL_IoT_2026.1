# IoT nhận diện nguồn phát thải trong nhà

Bản khởi đầu theo đề cương Nhóm 10, dùng ESP32 DevKit + PMS5003 + SGP41 + SCD40.
Chưa phải hệ thống hoàn chỉnh F1–F8. Không dùng kết quả prototype làm cảnh báo sức khỏe.

## Chạy thử ngay trên Windows

Mở terminal tại thư mục dự án:

```powershell
python backend/server.py
```

Mở terminal thứ hai:

```powershell
python backend/simulate.py
```

Xem http://127.0.0.1:8000/samples và http://127.0.0.1:8000/events.
Đây là JSON API, chưa có dashboard đồ họa. Dữ liệu demo có home_id=demo,
không được đưa vào tập dữ liệu thực. Backend dùng thư viện chuẩn Python 3.11.

```powershell
python -m unittest discover -s tests -v
```

GET /samples nhận home, node, room, start, end (Unix giây); trả tối đa 2000 dòng mới nhất.
GET /events và /labels hỗ trợ home/start/end; events còn hỗ trợ node.
POST /labels nhận JSON ví dụ:

```json
{"home_id":"home01","source":"incense","start":1794190000,"end":1794190600,"details":{"sticks":1,"window":"open","fan":false,"people":2}}
```

Nhãn nguồn: incense, frying, boiling, mosquito_coil, cleaning, crowded, outdoor, unknown.
API hiện chỉ lắng nghe localhost; chưa có xác thực cho triển khai mạng.

## Firmware

Cài extension VS Code `platformio.platformio-ide`, mở thư mục `firmware`.
Sao chép `src/config.example.h` thành `src/config.h`, sửa Wi-Fi, IP broker, mã nhà/nút/phòng.
Board mặc định là ESP32 DevKit thường (`esp32dev`); ESP32-S3/C3 phải đổi board và GPIO.
Build/upload bằng nút PlatformIO hoặc:

```powershell
pio run
pio run -t upload
pio device monitor
```

SDA=21, SCL=22 cho SGP41 (0x59) và SCD40 (0x62). PMS5003 TX nối RX16;
RX nối TX17 nếu cần. Chung GND. Đối chiếu nguồn cấp, mức logic và sơ đồ module
thực tế trước khi đấu; không suy ra nguồn cấp từ mức GPIO ESP32.
PMS5003 được giả định đang chạy active mode mặc định.

Firmware kiểm tra CRC I2C và checksum UART, xuất số đo thiếu bằng cách bỏ trường,
không thay bằng 0. SGP41 conditioning 10 chu kỳ đầu; NOx chưa có trong thời gian này.
SCD40 cập nhật khoảng 5 giây: `scd_age_ms` biểu thị tuổi số đo được lặp trong gói 1 Hz.
VOC/NOx là raw ticks, không phải ppb hay Gas Index; chưa hiệu chuẩn/hiệu chỉnh liên nút.
Khi chưa đồng bộ NTP, ts=null; backend từ chối gói này, hiện chưa có kho quarantine.
boot_id + seq dùng chống trùng khi QoS 1 giao lại. Firmware chưa có hàng đợi bền vững
khi mất mạng; cần bổ sung trước đợt thu dữ liệu dài.

## MQTT

Dùng broker MQTT 3.1.1 trong mạng thử nghiệm. Chưa kèm cài đặt broker.
Telemetry: `indoor/{home_id}/{node_id}/telemetry`; QoS 1.
Status: `indoor/{home_id}/{node_id}/status`; retained online, LWT offline.
Firmware hiện chưa cấu hình TLS/tài khoản, chỉ nên dùng broker trong mạng lab cô lập.

```powershell
python -m pip install -r backend/requirements.txt
$env:MQTT_HOST='192.168.1.10'
python backend/mqtt_ingest.py
```

Chạy MQTT worker và HTTP server từ cùng thư mục để dùng chung `indoor.db`.
Chỉ chạy một worker phát hiện sự kiện. Worker MQTT nhận telemetry; trạng thái LWT
chưa được lưu/hiển thị. Ngắt tiến trình sẽ mất trạng thái nền và sự kiện đang theo dõi;
bản này chưa phục hồi detector từ DB.

## Phần đã có và phần tiếp theo

- F1: firmware đọc ba cảm biến, JSON 1 Hz, NTP và cờ chất lượng; chưa build/hardware QA.
- F2: MQTT ingest + SQLite có chỉ mục thời gian, truy vấn, chống trùng. Chưa TimescaleDB,
  xác thực, lưu đệm offline hay giám sát mất gói.
- F3: API lưu khoảng nhãn và ngữ cảnh; chưa tích hợp Telegram.
- F4: detector tham chiếu PM2.5, EMA mức nền, ngưỡng tăng/giảm và hysteresis.
  Ngưỡng 15/5 µg/m³ là giả định thử nghiệm; chưa trích đặc trưng đa cảm biến.
  Bắt đầu sự kiện được ghi tại lúc đủ 3 mẫu vượt ngưỡng, kết thúc sau 10 mẫu thấp.
- F5: luôn unknown/confidence=0 để tránh khẳng định nguồn khi chưa có cơ sở.
  Chưa có classifier rule-based đủ bảy lớp, RF/XGBoost hoặc inference ESP32.
- F6/F7/F8: chưa có LLM, báo cáo phơi nhiễm tuần hay dashboard/giám sát cảm biến.
- Chưa có đánh giá 30/60/120 giây, macro-F1, leave-one-home-out hoặc ablation.

Bước tiếp theo: xác nhận board và wiring, build firmware, chạy thu thử liên tục,
rồi hoàn thiện Telegram, trích đặc trưng và huấn luyện trên nhãn sự kiện thực.
Chia tập theo toàn sự kiện và theo nhà để tránh rò rỉ giữa train/test.

## Extension đã kiểm tra ngày 09/11/2026

VS Code trên máy có ms-vscode.cpptools, cpptools-extension-pack, cmake-tools,
ms-python.python và Pylance. Không thấy platformio.platformio-ide,
espressif.esp-idf-extension hoặc Wokwi trong danh sách cài đặt đã kiểm tra.
Không tìm thấy lệnh pio hoặc arduino-cli trên PATH. Chưa cài thêm extension.

Lựa chọn phù hợp: PlatformIO cho bản Arduino C++ này; ESP-IDF extension nếu chuyển
sang framework native Espressif. C/C++ chỉ hỗ trợ biên tập/debug, không thay toolchain.

Cập nhật: đã cài PlatformIO IDE 3.3.4 vào VS Code ngày 09/11/2026. Thư mục dự án: C:\2026.1\BTL_IoT. Mở thư mục firmware trong VS Code để PlatformIO khởi tạo Core/toolchain khi cần.
