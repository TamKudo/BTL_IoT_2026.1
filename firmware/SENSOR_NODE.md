# Bản thử ba cảm biến trên ESP32

Environment PlatformIO: `sensor-node`. Đấu dây đã xác nhận:

| Cảm biến | ESP32 |
|---|---|
| SCD40 + SGP40 SDA | D21 |
| SCD40 + SGP40 SCL | D22 |
| SDS011 TX | D16 (ESP32 RX2) |
| SDS011 RX | D17 (ESP32 TX2) |

SDS011 dùng nguồn 5V; SCD40 và SGP40 dùng nguồn 3V3, cùng GND với ESP32.
**Trước khi nối SDS011 TX vào D16, đo mức HIGH hoặc dùng chuyển mức/chia áp
5V→3,3V.** Tài liệu giao thức Nova ghi UART 5V TTL; không giả định đầu vào
ESP32 chịu được 5V. Rút nguồn khi đổi dây.

Firmware đọc SDS011 (PM2.5/PM10, UART 9600, kiểm tra checksum), SGP40
(VOC raw, I²C 0x59, kiểm tra CRC) và SCD40 (CO₂/nhiệt độ/độ ẩm, I²C 0x62).
Serial Monitor ở 115200 baud in từng số đo. Khi có cấu hình Wi-Fi và MQTT,
firmware gửi telemetry v1 khoảng 1 Hz và status/LWT QoS 1.

Contract v1 vẫn dùng tên phần cứng cũ. Theo lựa chọn cho lượt thử này:

- SDS011 → `pm25`, `pm10`; `pm1` và `particles_gt_*` là `null`;
  `sensor_flags.pms5003` biểu thị trạng thái SDS011.
- SGP40 → `voc_raw`; `nox_raw=null`; `sensor_flags.sgp41` biểu thị SGP40.
- SCD40 → `co2`, `temperature`, `humidity`, `scd40_sample_at`;
  `sensor_flags.scd40` biểu thị SCD40.

Đây là ánh xạ tạm để thử với backend v1; cần nhóm thống nhất và cập nhật
contract/schema/fixture trước khi coi đây là dữ liệu chuẩn để huấn luyện.

Firmware in `SCD40` cho kênh CO₂; địa chỉ `0x62` và
`sensor_flags.scd40` cũng là kênh SCD40 thực tế. Khi log báo lỗi ở `0x62`, không
được coi dữ liệu SCD40 cũ trong SQLite là mẫu mới.

`firmware/src/config.h` là tệp cục bộ không đưa vào Git. Điền Wi-Fi 2,4 GHz,
địa chỉ LAN broker, MQTT username/password nếu broker yêu cầu. Bản hiện tại
còn giá trị Wi-Fi mẫu; khi đó firmware chỉ in Serial, không kết nối MQTT.
Để nạp sau khi kiểm tra mức điện áp:

```powershell
cd firmware
& 'C:\Users\minht\.platformio\penv\Scripts\pio.exe' run -e sensor-node -t upload --upload-port COM5
& 'C:\Users\minht\.platformio\penv\Scripts\pio.exe' device monitor -p COM5 -b 115200
```

Tài liệu giao thức: [SDS011 của Nova](https://cdn.sparkfun.com/assets/parts/1/2/2/7/5/Laser_Dust_Sensor_Control_Protocol_V1.3.pdf),
[SGP40 của Sensirion](https://sensirion.com/media/documents/296373BB/6203C5DF/Sensirion_Gas_Sensors_Datasheet_SGP40.pdf).
