# Tài liệu API Backend v1 (Nhóm 10)

> **Trạng thái đối chiếu mã nguồn:** Đã hoàn thiện và kiểm thử xong **17 endpoint** (15 endpoint chuẩn Contract v1 + 2 endpoint xác nhận câu hỏi LLM `POST/GET /api/v1/predictions/{prediction_id}/confirmation`).

---

## 1. Mục lục tài liệu

| Nhóm API | File chi tiết | Danh sách endpoint đã làm |
|---|---|---|
| **Hệ thống, Nodes & Readings** | [nodes_readings_api.md](nodes_readings_api.md) | `GET /health`, `GET /api/v1/nodes`, `GET /api/v1/nodes/{node_id}/status`, `GET /api/v1/nodes/{node_id}/latest`, `GET /api/v1/readings` |
| **Gán nhãn (Labels — F3)** | [labels_api.md](labels_api.md) | `POST /api/v1/labels`, `PATCH /api/v1/labels/{label_id}`, `GET /api/v1/labels` |
| **Sự kiện, Báo cáo tuần, Xác nhận LLM & Internal ML/LLM (F4–F8)** | [events_reports_api.md](events_reports_api.md) | `GET /api/v1/events`, `GET /api/v1/events/{event_id}`, `GET /api/v1/reports/weekly`, `POST /api/v1/predictions/{prediction_id}/confirmation`, `GET /api/v1/predictions/{prediction_id}/confirmation`, `POST /internal/v1/events`, `PATCH /internal/v1/events/{event_id}`, `POST /internal/v1/events/{event_id}/predictions`, `POST /internal/v1/llm/review` |

---

## 2. Quy ước chung cho Frontend & Bot

- **Base URL (local demo):** `http://127.0.0.1:8000` (Swagger UI tại `http://127.0.0.1:8000/docs`).
- **Định dạng dữ liệu:** JSON UTF-8, `snake_case`, không bọc thêm vỏ `{"data": ...}`.
- **Thời gian (Timestamp):** Gửi và nhận theo **ISO 8601 UTC** có hậu tố `Z` (Backend lưu chuẩn hóa 24 ký tự `YYYY-MM-DDTHH:MM:SS.sssZ`). Frontend tự đổi sang giờ Việt Nam (`Asia/Ho_Chi_Minh`) khi hiển thị.
- **Giá trị cảm biến thiếu/lỗi:** Trả `null` (không bao giờ thay bằng `0`).

### Xác thực & CORS (mức demo BTL)
- Mọi endpoint `/api/v1/*` và `/internal/v1/*` bắt buộc gửi header:
  ```http
  Authorization: Bearer <token>
  ```
- **Frontend (Phúc):** Cấu hình token hộ demo `H01` trong file `.env` của frontend (ví dụ `VITE_API_TOKEN`) và tự động gắn vào header `Authorization: Bearer <token>` trong `fetch`/`axios` interceptor cho mọi request. Backend đã mở sẵn CORS cho `http://localhost:3000`, `http://127.0.0.1:3000`, `http://localhost:5173`, `http://127.0.0.1:5173` (cấu hình qua `CORS_ORIGINS` trong `.env`).
- **Telegram Bot (Thuỷ):** Tự động gắn Bot token đọc từ `.env` của backend; người dùng Telegram không cần nhập token.
- **ML / LLM Worker (Nội bộ):** Gọi `/internal/v1/*` bằng token vai trò `service` hoặc `admin` (ví dụ `dev-service` trong `.env` local); token `user`/`bot` bị chặn với **`403 FORBIDDEN`**.
- **Phân quyền theo hộ:** Token hộ `H01` chỉ xem/ghi được dữ liệu thuộc `H01`. Truy cập `home_id`, `node_id`, `label_id` hoặc `event_id` thuộc hộ khác sẽ bị chặn với **`403 FORBIDDEN`**.

### Phân trang & Lọc thời gian
- Mọi endpoint danh sách nhận `limit` (mặc định `100`, tối đa `500`) và `cursor` (lấy từ `next_cursor` của trang trước; không được đổi bộ lọc khi dùng lại `cursor` cũ).
- Dạng response danh sách:
  ```json
  {"items": [...], "next_cursor": null}
  ```
- Lọc thời gian dùng `from` (bao gồm) và `to` (loại trừ). Khi có đủ cả hai mốc, bắt buộc `from < to`.

### Định dạng lỗi chuẩn hóa
Mọi lỗi (kể cả lỗi validate tham số của FastAPI) đều trả cùng cấu trúc:
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Mô tả lỗi ngắn gọn"
  }
}
```
| HTTP | Mã lỗi (`code`) | Khi nào xảy ra |
|---:|---|---|
| `400` | `VALIDATION_ERROR` | Sai kiểu dữ liệu, thiếu trường bắt buộc, `limit` ngoài `1..500`, `from >= to`, `cursor` sai hoặc đổi filter. |
| `401` | `UNAUTHENTICATED` | Thiếu header `Authorization`, sai định dạng `Bearer`, hoặc token không tồn tại. |
| `403` | `FORBIDDEN` | Token không có quyền truy cập vào `home_id` / tài nguyên được yêu cầu. |
| `404` | `NOT_FOUND` / `NO_READING` / `NO_REPORT` | Không tìm thấy route/node/label/event, nút chưa có bản ghi (`NO_READING`), hoặc chưa có báo cáo tuần (`NO_REPORT`). |
| `409` | `CONFLICT` | Lệch `revision` khi sửa nhãn, chuyển trạng thái nhãn không hợp lệ, hoặc dùng lại `Idempotency-Key` với payload khác. |
| `500` | `INTERNAL_ERROR` | Lỗi hệ thống không mong đợi. |
| `503` | `SERVICE_UNAVAILABLE` | CSDL hoặc dịch vụ phụ trợ không sẵn sàng. |
