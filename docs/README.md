# Tài liệu BTL IoT — Nhóm 10

Thư mục tài liệu chung cho đề tài nhận diện sớm nguồn phát thải trong nhà.
Đối chiếu với mã nguồn ngày 26/11/2026.

## Đọc từ đâu

1. [Project context](PROJECT_CONTEXT.md): bài toán, F1–F8, phân công đề xuất, kế hoạch nghiên cứu và những quyết định còn mở. Được bổ sung từ context nhóm cung cấp.
2. [Data API Contract](Data_API_Contract.md): draft v1 cho MQTT, REST, dữ liệu và các giao diện nội bộ.
3. [Phân công thư mục](TEAM_WORKFLOW.md): ai phụ trách phần nào và cách bàn giao.
4. [Schema và fixture](../contracts/README.md): dữ liệu mẫu dùng chung cho firmware, backend, ML và frontend/LLM.
5. [Hướng dẫn phát triển](DEVELOPMENT.md): cách chạy prototype, API/MQTT đang có và giới hạn thực tế.
6. [Hướng dẫn chạy Backend v1 & Mosquitto](../backend/README.md), [Tài liệu 15 API v1](tai_lieu_api/README.md) và [Định dạng Export Dataset cho ML](EXPORT_FORMAT.md): bàn giao M1 (cài broker, khởi động backend/bot, mẫu response `readings` và export readings/labels).
7. [Kế hoạch triển khai](../PLAN.md): phần cứng, kế hoạch 12 tuần và tiêu chí nghiệm thu đề xuất.

## Contract dữ liệu/API

Các module dùng draft v1 và fixture chung cho cấu hình Nova SDS011 + SGP40 + SCD40. Kênh khí chỉ có VOC. Firmware prototype chạy giao diện cũ. Xem [các bước chuyển đổi](Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại) khi bắt đầu tích hợp.

## Cập nhật tài liệu

- Phân biệt rõ phần đã có trong code, phần đã kiểm thử và phần mới đề xuất. Có code firmware chưa đồng nghĩa đã build hoặc đo trên phần cứng.
- Khi thay đổi giao diện giữa module, cập nhật contract cùng ví dụ dữ liệu và hướng dẫn chạy liên quan.
- Ghi kết quả pilot/kiểm thử kèm ngày, phiên bản code và điều kiện chạy; các ngưỡng nghiệm thu trong kế hoạch hiện là mục tiêu đề xuất.
- Giữ thông tin máy cá nhân trong `local/` hoặc `*.local.md` đã được Git bỏ qua. Không đưa token, Wi-Fi thật, chat ID hay dữ liệu định danh hộ gia đình vào tài liệu chung.
