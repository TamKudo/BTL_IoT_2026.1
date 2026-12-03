# Kiểm tra SCD40 trên ESP32 DevKit

Nối `VCC -> 3V3`, `GND -> GND`, `SDA -> GPIO21`, `SCL -> GPIO22`.
Chỉ dùng mức I²C 3,3 V với ESP32. Cấu hình này dành cho board `esp32dev`.

Mở thư mục `firmware` trong VS Code có PlatformIO IDE, chọn environment
`scd40-test`, rồi Upload và mở Serial Monitor ở 115200 baud. Hoặc chạy:

```powershell
cd firmware
pio run -e scd40-test -t upload
pio device monitor -b 115200
```

Nếu có nhiều cổng COM, thêm `--upload-port COMx` vào lệnh upload và
`-p COMx` vào lệnh monitor. Sau khoảng 5 giây sẽ thấy CO₂ (ppm), nhiệt độ
(°C), độ ẩm (%RH); các mẫu tiếp theo xuất hiện khoảng mỗi 5 giây.
Thông báo `not responding` thường do nguồn, SDA/SCL, cổng board hoặc dây nối.

Environment này chỉ kiểm tra SCD40 qua Serial, không cần `config.h`, Wi-Fi,
MQTT, PMS5003 hay SGP41. Firmware tích hợp vẫn ở environment `esp32dev`.
