# ESP32 + SCD4x trên Wokwi

Dự án: https://wokwi.com/projects/482198099836229633

Nhấn Play, đợi biên dịch, xem Serial Monitor. Chương trình quét I2C,
khởi động đo định kỳ và đọc CO2, nhiệt độ, độ ẩm khoảng mỗi 5 giây.
Nhấn chip SCD4x SIMULATED để chỉnh ba giá trị. Đặt CRC error = 1 để thử
nhánh từ chối dữ liệu sai CRC; trả về 0 để khôi phục.

| ESP32 | Cảm biến | Hàng breadboard | Màu |
|---|---|---|---|
| GND | GND | 20, a–e | Đen |
| 3V3 | VCC | 21, a–e | Đỏ |
| D22 | SCL | 22, a–e | Cam |
| D21 | SDA | 23, a–e | Xanh lá |

Hai đầu dây ở cột a và e của cùng hàng thông điện trong breadboard.
Sơ đồ đặt linh kiện ngoài breadboard để dễ đọc tên chân. Khi lắp thật có thể
cắm chân linh kiện đã hàn lên breadboard và dùng dây đực–đực nối các nhóm lỗ.
Số hàng mô phỏng là ví dụ, không phải số hàng bắt buộc trên mạch thật.

## Giới hạn

- Chip custom mô phỏng một phần giao thức SCD4x; không phải linh kiện
  SCD40 chính thức của Wokwi. Dữ liệu giả lập, không phải số đo phòng.
- Hỗ trợ 0x62, stop/start periodic, data-ready, read measurement, CRC-8,
  thời gian mẫu 5 giây. Không mô phỏng hiệu chuẩn hay toàn bộ lệnh.
- VCC/GND thể hiện để hướng dẫn đấu dây; mô hình không kiểm tra nguồn,
  dòng điện, điện áp sai, đứt dây nguồn hoặc độ chính xác vật lý.
- Chưa nối Wi-Fi/MQTT, PMS5003 hoặc SGP41 trong ví dụ này.
- Wokwi lưu công khai; không nhập mật khẩu hoặc cấu hình riêng vào dự án.

Các tệp ở đây là phiên bản dễ đọc của cùng mô hình trên web.
Firmware chính không bị thay đổi; ví dụ chỉ cần thư viện Wire có sẵn.
