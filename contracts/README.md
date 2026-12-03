# Schema và fixture v1

[Data API Contract](../docs/Data_API_Contract.md) mô tả giao diện và hành vi. `v1.schema.json` chứa các kiểu JSON dùng chung trong `$defs`, gồm telemetry/status, dữ liệu API và payload nội bộ. Các quy tắc liên bản ghi như chống trùng, quyền theo hộ, thứ tự thời gian và ID liên quan được kiểm thử ở ranh giới module.

Schema và fixture v1 dùng cấu hình **Nova SDS011 + SGP40 + SCD40**. Kênh bụi gồm `pm25` và `pm10`. Kênh khí gồm `voc_raw` và dùng cờ `sensor_flags.sgp40`. Payload mới bỏ `nox_raw` và `nox_raw_delta`. Xem [quy ước chuyển đổi](../docs/Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại).

- [telemetry.json](fixtures/telemetry.json) có mẫu chuẩn, lỗi/đang khởi động/quá hạn, chưa NTP, gói giao trùng và reboot. Bản ghi `duplicate` cố ý giống `valid`.
- [rest_api.json](fixtures/rest_api.json) có mẫu response dùng cho dashboard, request/response tạo và sửa nhãn, và response lỗi.
- [event_flow.json](fixtures/event_flow.json) có request/response theo thứ tự tạo event, cập nhật, lưu ML prediction, review, lưu LLM prediction và đọc event cuối cùng.

Mỗi file fixture là một object tra cứu theo tên kịch bản. Khi publish MQTT hoặc trả HTTP, lấy giá trị tại khóa cần thử. Các fixture hoàn toàn tổng hợp và chỉ dùng phát triển/kiểm thử.

Sau khi chỉnh schema hoặc dữ liệu mẫu, chạy kiểm tra từ thư mục gốc bằng Python 3.11 trở lên.

```powershell
python -m pip install jsonschema
python contracts/check_fixtures.py
```

`jsonschema` chỉ dùng cho lệnh kiểm tra fixture.
