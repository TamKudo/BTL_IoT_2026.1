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

## Giữ mẫu khi mất mạng

- `sensor-node` ghi mẫu vào LittleFS trước khi gửi. Bộ đệm giữ tối đa 1.200 mẫu
  đang chờ (khoảng 20 phút ở 1 Hz). Khi đầy, firmware giữ các mẫu đã lưu và
  in `dropped_samples` cho mẫu mới bị bỏ, tính theo mỗi lần khởi động.
- Khi MQTT trở lại, mẫu được gửi theo thứ tự lưu. Flash được thu hồi theo
  nhóm 32 mẫu đã có PUBACK; reset có thể làm phát lại phần đầu của nhóm
  chưa thu hồi. Các mẫu phát lại giữ nguyên payload và khóa chống trùng.
  PUBACK xác nhận broker đã nhận gói; khi thu, cần giữ cả backend subscriber chạy.
- Mẫu ghi xong vẫn tồn tại qua reset/mất điện. Mẫu đang ghi tại lúc mất điện
  có thể chưa vào flash. Mẫu chưa có UTC được giữ nguyên `time_synced=false`.
  Khi khởi động, các mẫu lấy từ flash được gửi trước khi báo trạng thái boot mới.
- Firmware chỉ khởi tạo LittleFS tự động trên phân vùng trống. Nếu Serial
  báo lỗi bộ đệm, giữ nguyên flash để kiểm tra. Phát hết mẫu đang chờ trước
  khi đổi mã hộ, phòng hay nút.

Để nghiệm thu trên mạch, tạo một đoạn đo có UTC trước khi ngắt broker.
Giữ nguồn ESP32 trong 5 hoặc 15 phút, sau đó nối lại và đối chiếu
`(node_id, boot_id, seq)` trong DB. Lặp lại với reset và rút/cấp nguồn trong
lúc broker ngắt để kiểm tra mẫu đã ghi. Thử quá 20 phút và kiểm tra Serial
báo số mẫu mới bị bỏ.

Contract v1 sau khi đồng bộ với `main` dùng tên cảm biến thực tế:

- SDS011 → `pm25`, `pm10`, `sensor_flags.sds011`.
- SGP40 → `voc_raw`, `sensor_flags.sgp40`.
- SCD40 → `co2`, `temperature`, `humidity`, `scd40_sample_at`;
  `sensor_flags.scd40` biểu thị SCD40.

Firmware không gửi các trường PM1, số đếm hạt và NOx vì ba cảm biến này
không cung cấp các kênh đó. Schema và fixture v1 trong `main` đã phản ánh điều này.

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
