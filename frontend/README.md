# Dashboard

Phúc phụ trách dashboard. Dùng [fixture API](../contracts/fixtures/rest_api.json) và response chi tiết trong [fixture event](../contracts/fixtures/event_flow.json) để làm lịch sử, trạng thái node, dự đoán và báo cáo tuần. Hiển thị giá trị `null` là chưa có dữ liệu và đổi UTC sang giờ Việt Nam khi hiển thị.

MVP lấy dữ liệu bằng polling từ `/api/v1`. Chi tiết endpoint, lọc, phân trang và trạng thái lỗi nằm trong [contract](../docs/Data_API_Contract.md).
