# LLM review và diễn đạt báo cáo

Phúc phụ trách giao diện review được Backend gọi và phần diễn đạt số liệu tuần. Dùng `llm_review_request` và `llm_review_response` trong [fixture](../contracts/fixtures/event_flow.json) để phát triển bằng phản hồi giả lập. Khi nối thật, Backend ghép kết quả về đúng prediction gốc, chịu trách nhiệm lưu và chuyển câu hỏi qua Bot.

Giữ số liệu do Backend tính và chỉ dùng ngữ cảnh đã ẩn danh theo [contract](../docs/Data_API_Contract.md).
