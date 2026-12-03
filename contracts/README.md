# Schema và fixture v1

[Data API Contract](../docs/Data_API_Contract.md) mô tả giao diện và hành vi. `v1.schema.json` chứa các kiểu JSON dùng chung trong `$defs`, gồm telemetry/status, dữ liệu API và payload nội bộ. Các quy tắc liên bản ghi như chống trùng, quyền theo hộ, thứ tự thời gian và ID liên quan được kiểm thử ở ranh giới module.

<<<<<<< HEAD
Schema và fixture v1 hiện mô tả cấu hình PMS5003 và SGP41. Phần cứng nhóm đã chọn dùng Nova SDS011 cho PM2.5 và PM10, và SGP40 cho VOC raw. Dữ liệu SGP40 giữ `nox_raw: null` khi qua cấu trúc v1. Các fixture có số đo NOx giả lập vẫn đại diện cho cấu hình SGP41. Xem [quy ước chuyển đổi](../docs/Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại) về cờ chất lượng khi tích hợp.
=======
Schema và fixture v1 dùng cấu hình phần cứng **Nova SDS011 + SGP41 + SCD40** (chỉ giữ hai kênh bụi `pm25`, `pm10` và cờ chất lượng `sensor_flags.sds011`; đã loại bỏ `pm1` và 6 trường số đếm hạt của PMS5003). Xem [bối cảnh dự án](../docs/PROJECT_CONTEXT.md#8-quyết-định-giao-tiếp-và-dữ-liệu).
>>>>>>> origin/main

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
