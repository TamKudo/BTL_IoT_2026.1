# Schema và fixture v1

[Data API Contract](../docs/Data_API_Contract.md) mô tả giao diện và hành vi. `v1.schema.json` chứa các kiểu JSON dùng chung trong `$defs`, gồm telemetry/status, dữ liệu API và payload nội bộ. Các quy tắc liên bản ghi như chống trùng, quyền theo hộ, thứ tự thời gian và ID liên quan được kiểm thử ở ranh giới module.

Phần cứng thực tế là SDS011 + SGP40 + SCD40. Schema/fixture v1 giữ các khóa lịch sử `sensor_flags.pms5003` và `sensor_flags.sgp41` để tương thích; firmware dùng chúng cho SDS011 và SGP40. Mẫu thực tế có `pm1`, `particles_gt_*`, `nox_raw` bằng `null`. Fixture hiện có là dữ liệu giả lập của thiết kế cũ, không đại diện cho số đo của ba cảm biến đang lắp. Xem [contract](../docs/Data_API_Contract.md) và [bối cảnh dự án](../docs/PROJECT_CONTEXT.md).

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
