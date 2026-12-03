# Dashboard

Phúc phụ trách dashboard. Dùng [fixture API](../contracts/fixtures/rest_api.json) và response chi tiết trong [fixture event](../contracts/fixtures/event_flow.json) để làm lịch sử, trạng thái node, dự đoán và báo cáo tuần. Hiển thị giá trị `null` là chưa có dữ liệu và đổi UTC sang giờ Việt Nam khi hiển thị.

MVP lấy dữ liệu bằng polling từ `/api/v1`. Chi tiết endpoint, lọc, phân trang và trạng thái lỗi nằm trong [contract](../docs/Data_API_Contract.md).

## Xem giao diện

Từ thư mục gốc repo, chạy:

```powershell
python -m http.server 5173 --directory frontend
```

Mở `http://127.0.0.1:5173`. Trang tự thử kết nối backend v1 tại
`http://127.0.0.1:8000` bằng token đang ở ô nhập. Nếu token hoặc địa chỉ khác,
nhập lại rồi bấm **Kết nối dữ liệu thật**. Trang đọc node `N01` mỗi 2 giây,
hiện PM2.5/PM10 từ SDS011, CO₂/độ ẩm từ SCD40, thời điểm mẫu SCD40 và hai biểu đồ gần đây. SCD40 tạo mẫu mới
khoảng 5 giây/lần; các gói MQTT ở giữa có thể lặp lại cùng số đo. Nhãn
**Mẫu cũ** xuất hiện nếu thời điểm mẫu cách hiện tại hơn 15 giây.
Chỉ bấm **Xem dữ liệu mẫu** khi cần xem giao diện minh họa; số liệu đó không
phải dữ liệu thời gian thực.
Backend cho phép origin `http://127.0.0.1:5173` trong cấu hình CORS mặc định.
Token do người dùng nhập chỉ giữ trong bộ nhớ của tab, không lưu vào localStorage.
Ở môi trường phát triển, ô token được điền sẵn mã mẫu `dev-home-h01` từ
`.env.example`; thay mã này khi dùng dữ liệu thật hoặc triển khai ra mạng khác.
Để chạy backend trên máy này, dùng `.\backend\run-dev.cmd` từ thư mục gốc.
