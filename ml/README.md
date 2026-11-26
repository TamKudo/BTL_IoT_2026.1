# Machine Learning

Thành phụ trách phát hiện sự kiện, trích đặc trưng, phân loại và đánh giá. Bắt đầu bằng đọc mẫu từ `contracts/fixtures/telemetry.json`, chỉ dùng bản ghi có timestamp hợp lệ theo contract. Dùng `event_flow.json` làm mẫu đầu ra trước khi nối Backend.

Giữ pipeline tính đặc trưng dùng chung cho huấn luyện và suy luận. Tách dữ liệu theo sự kiện/hộ và đánh giá sớm từ thời điểm bắt đầu theo nhãn. Mốc vận hành realtime tính từ `detected_at`. Xem [contract](../docs/Data_API_Contract.md).
