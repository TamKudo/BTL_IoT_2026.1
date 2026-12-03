# Kịch bản tích hợp v1

Thêm kiểm thử tự động ở đây khi các interface v1 có code. Payload chuẩn lấy từ [contracts/fixtures](../../contracts/README.md).

1. Phát telemetry chuẩn qua MQTT hai lần. Kiểm tra API trả đúng một reading. Phát gói hợp lệ chưa có UTC và kiểm tra được lưu riêng, còn readings/ML bỏ qua gói này.
2. Gửi status online, sau đó nhận LWT offline. Xác nhận API hiển thị thay đổi trạng thái đúng node.
3. Tạo nhãn, kết thúc phiên, rồi sửa nhãn với revision mới. PATCH với revision cũ phải trả 409. Kiểm tra truy vấn theo khoảng và quyền theo hộ.
4. Tạo event và prediction với cùng khóa retry hai lần. Kiểm tra chỉ có một bản ghi và ID trả về giữ nguyên. Tích hợp review và xác nhận API giữ cả kết quả ML và LLM.
5. Nối dashboard với responses thật. Kiểm tra trạng thái thiếu mẫu, confidence null và báo cáo tuần thiếu dữ liệu.
6. Phát gói telemetry SGP40 chuẩn (`sensor_flags.sgp40`, có `voc_raw`, không có `nox_raw`). Kiểm tra backend lưu và trả đúng `voc_raw`, từ chối gói cũ chứa `sensor_flags.sgp41`/`nox_raw`/`nox_raw_delta`, và pipeline ML xử lý đúng 11 đặc trưng của `features_v1` không có NOx.
