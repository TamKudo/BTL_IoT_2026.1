# ESP32 tự gửi SCD40 qua MQTT

Environment PlatformIO: `scd40-mqtt`. Đây là firmware cho ESP32 DevKit với
SCD40 trên SDA=GPIO21, SCL=GPIO22. Firmware tạo gói telemetry v1 mỗi giây,
đọc mẫu SCD40 mới khoảng 5 giây/lần, đồng bộ UTC bằng NTP, và gửi status
online/offline (LWT) tới `iot/v1/H01/N01/...`. Hai cảm biến chưa lắp có cờ
`error` và giá trị `null`. Contract dùng khóa `scd40` cho cảm biến này.

## Cấu hình trước khi nạp

1. Sửa `firmware/src/config.h` (được Git bỏ qua): điền `WIFI_SSID`,
   `WIFI_PASSWORD`, `MQTT_HOST` là IP LAN của máy chạy broker (hiện máy này
   có `192.168.1.92`). Kiểm tra IP lại khi đổi mạng.
2. Đảm bảo ESP32 và máy chạy broker dùng cùng Wi-Fi/LAN. Broker phải nghe
   trên địa chỉ LAN, không chỉ `127.0.0.1`. Nếu broker yêu cầu tài khoản,
   điền `MQTT_USERNAME` và `MQTT_PASSWORD` trong cùng file, đồng thời đặt
   `MQTT_USERNAME`/`MQTT_PASSWORD` cho backend trong `.env`.
3. Với Mosquitto, cấu hình listener LAN và tài khoản riêng cho node, giới hạn
   publish ở `iot/v1/H01/N01/telemetry` và `/status`. Chỉ mở cổng 1883 trên
   mạng tin cậy. Không đưa mật khẩu vào Git hoặc ảnh chụp màn hình.
4. Backend cần `MQTT_ENABLED=true` và node `H01/N01/R01` đã đăng ký trong DB.

```powershell
cd firmware
& 'C:\Users\minht\.platformio\penv\Scripts\pio.exe' run -e scd40-mqtt -t upload --upload-port COM5
& 'C:\Users\minht\.platformio\penv\Scripts\pio.exe' device monitor -p COM5 -b 115200
```

Nếu `config.h` vẫn chứa Wi-Fi hoặc broker mẫu, firmware chỉ đọc SCD40 và
in hướng dẫn cấu hình trên Serial; nó không thử kết nối. Khi chạy đúng,
Serial sẽ in `WiFi connected`, `MQTT connected`, `ntp=1` và các dòng
`MQTT seq=...`. Backend và dashboard sẽ cập nhật `N01` sau khi nhận gói.
Khi chưa có NTP, firmware gửi `time_synced=false`; backend lưu riêng nhưng
chưa đưa mẫu vào API readings.

Firmware này chỉ dùng SCD40. Environment `esp32dev` cũ vẫn là prototype
PMS5003/SGP41/SCD40 với payload đời trước; không dùng nó cho backend v1.
