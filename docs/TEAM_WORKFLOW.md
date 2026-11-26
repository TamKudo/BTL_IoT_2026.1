# Phân công thư mục

Mỗi thành viên phát triển phần của mình trên một nhánh và dùng cùng bộ fixture v1. Khi đổi giao diện chung, người gửi và người nhận cùng rà soát contract và fixture trong cùng PR.

- **Tâm — `firmware/` (F1 và phía thiết bị của F2).** Đọc cảm biến, chuẩn hóa bản tin, NTP, MQTT và bộ đệm. Bàn giao telemetry/status khớp fixture, kiểm tra gói phát lại và khởi động lại.
- **Thuỷ — `backend/` (F2, F3, phần lưu trữ và thống kê F7).** Broker/ingest, DB, API và Telegram Bot. Đặt Bot trong `backend/bot/` và thống kê tuần trong `backend/reports/` khi bắt đầu viết. Bàn giao API v1 có kiểm tra quyền theo hộ, nhận đúng một bản ghi khi QoS 1 giao trùng, và tạo/kết thúc/sửa nhãn.
- **Thành — `ml/` (F4, F5).** Detector, đặc trưng, baseline, huấn luyện và đánh giá. Đọc mẫu JSON và xuất event/prediction theo contract. Khi tích hợp, Thuỷ gọi module này từ Backend và điều phối việc thay detector PM2.5 đang nằm trong `backend/server.py`.
- **Phúc — `frontend/` và `llm/` (F6, F7, F8).** Dashboard dùng REST v1. Module LLM review dự đoán mơ hồ và diễn đạt số liệu tuần do Backend tính. Khi có câu hỏi xác nhận, Phúc chuẩn bị nội dung và Thuỷ chuyển qua Bot.

`docs/` giữ tài liệu nhóm. `contracts/` giữ schema và dữ liệu tổng hợp. Thuỷ điều phối các thay đổi chung ở hai thư mục này. `tests/integration/` giữ kịch bản nối nhiều module, còn kiểm thử riêng đặt cạnh module hoặc trong thư mục test riêng của module.

## Bắt đầu trước khi tích hợp

1. Tâm đối chiếu bản tin xuất ra với fixture telemetry và status, kể cả lúc thiếu NTP hoặc lỗi sensor.
2. Thuỷ dựng ingest và API từ các request/response mẫu. Thành dùng cùng bản ghi đọc vào ML, rồi thử tạo/cập nhật event và lưu prediction theo fixture.
3. Phúc nối dashboard với response JSON mẫu, hiển thị được `null`, `unknown`, lỗi và trạng thái thiếu dữ liệu. Dùng fixture review để thử đầu vào/đầu ra LLM.
4. Tích hợp lần đầu từ một mẫu MQTT v1 tới DB và API readings. Sau đó nối event/prediction, dashboard và LLM theo thứ tự đó.

Xem [contract v1](Data_API_Contract.md), [fixture dùng chung](../contracts/README.md) và [kịch bản tích hợp](../tests/integration/README.md).
