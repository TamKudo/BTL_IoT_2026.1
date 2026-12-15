// Lỗi API theo định dạng chuẩn {"error": {"code", "message"}} của contract v1.
export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

const FRIENDLY_MESSAGES = {
  NETWORK_ERROR: 'Không kết nối được Backend. Kiểm tra dịch vụ uvicorn đã chạy chưa.',
  UNAUTHENTICATED: 'Thiếu hoặc sai token. Kiểm tra VITE_API_TOKEN.',
  FORBIDDEN: 'Token không có quyền xem hộ này.',
  NO_READING: 'Nút chưa có bản ghi nào.',
  NO_REPORT: 'Chưa có báo cáo cho tuần này.',
  NOT_FOUND: 'Không tìm thấy dữ liệu.',
  SERVICE_UNAVAILABLE: 'Dịch vụ tạm thời chưa sẵn sàng.',
};

export function friendlyError(error) {
  if (error instanceof ApiError) return FRIENDLY_MESSAGES[error.code] ?? error.message;
  return 'Lỗi không xác định.';
}
