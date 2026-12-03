# AGENTS.md — Quy tắc làm việc cho AI Coding Agent (BTL IoT Nhóm 10)

Mục 1 ghi bối cảnh chung cho mọi thành viên và AI agent của dự án **Hệ thống IoT nhận diện sớm nguồn phát thải trong nhà**. Các hướng dẫn triển khai Backend & Data Engineering áp dụng cho phần backend, gồm các nhánh `thuynd/*`.

---

## 1. Bối cảnh dự án & Tài liệu nguồn (ĐỌC TRƯỚC KHI CODE)

- **Phạm vi thực tế:** Đồ án môn học, demo với **1 nút ESP32** (Nova SDS011 + SGP40 + SCD40) chạy trên 1 laptop Windows: **Python 3.12 + FastAPI + SQLite (WAL) + Mosquitto MQTT + Telegram Bot (Long Polling)**.
- **Kênh khí đã chốt:** SGP40 gửi `voc_raw` và dùng cờ `sensor_flags.sgp40`. Payload mới bỏ `nox_raw` và snapshot `features_v1` bỏ `nox_raw_delta`. Nếu SGP40 chưa có mẫu hợp lệ, giữ `voc_raw: null`. SGP41 chỉ dùng để mô tả prototype hoặc dữ liệu lịch sử.
- **Luôn đọc kỹ tài liệu gốc trước khi thiết kế hoặc viết code**, không tự suy đoán tên trường, mã lỗi hay quy tắc nghiệp vụ:
  - [docs/Data_API_Contract.md](docs/Data_API_Contract.md) & [contracts/v1.schema.json](contracts/v1.schema.json): nguồn chân lý về API, MQTT, mã lỗi và schema JSON v1.
  - [contracts/fixtures/](contracts/README.md): dữ liệu mẫu chuẩn dùng chung cho cả 4 thành viên.
  - [docs/BACKEND_ARCHITECTURE.md](docs/BACKEND_ARCHITECTURE.md) & [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md): kiến trúc backend gọn nhẹ và đặc tả 9 bảng SQLite.
  - [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md), [PLAN.md](PLAN.md), [docs/TEAM_WORKFLOW.md](docs/TEAM_WORKFLOW.md) và [tests/integration/README.md](tests/integration/README.md): cấu hình, kế hoạch, phân công và kịch bản tích hợp v1.

---

## 2. Hành động nguy hiểm & Ranh giới bắt buộc hỏi ý kiến trước

Agent **TUYỆT ĐỐI KHÔNG** tự ý thực hiện các hành động sau nếu chưa được người dùng xác nhận rõ ràng:

1. **Thao tác Git thay đổi lịch sử hoặc chia sẻ:** `git commit`, `git push`, `git merge`, `git rebase`, `git reset`, `git checkout --`, `git clean`, `git branch -D`.
2. **Xóa dữ liệu hoặc xóa tệp:** xóa file/thư mục (`rm`, `Remove-Item`), xóa database (`*.db`), xóa log thu thập hoặc ghi đè file nằm ngoài phạm vi nhiệm vụ hiện tại.
3. **Thay đổi hợp đồng chung & dependency:** sửa `contracts/v1.schema.json`, `contracts/fixtures/*`, `docs/Data_API_Contract.md`, hoặc cài/nâng cấp thư viện ngoài (`pip install ...`) khi chưa hỏi trước.
4. **Đụng vào prototype cũ:** giữ nguyên `backend/server.py`, `backend/mqtt_ingest.py`, `backend/simulate.py` và `tests/test_pipeline.py` trừ khi người dùng yêu cầu trực tiếp.
5. **Lộ bí mật hoặc thông tin riêng tư:** không bao giờ ghi token thật, mật khẩu Wi-Fi/MQTT, `chat_id` Telegram, hay thông tin định danh hộ gia đình vào mã nguồn, tài liệu, fixture hoặc test.

---

## 3. Quy trình làm việc bắt buộc (Read → Plan → Slice → Verify)

1. **Đọc kỹ & đối chiếu trước:** Đọc tài liệu liên quan và code hiện có trước khi đề xuất thay đổi. Nếu phát hiện mâu thuẫn hoặc điểm mơ hồ trong yêu cầu/contract, **dừng lại hỏi người dùng**, không âm thầm tự chọn phương án.
2. **Thiết kế & chia nhỏ công việc trước khi code:** Lập kế hoạch theo từng tuần và chia mỗi tuần thành các **chặng nhỏ độc lập** để người dùng dễ kiểm tra sau từng lượt.
3. **Giới hạn ≤ 500 dòng code chính mỗi lượt (không tính file test):**
   - Quy tắc này nhằm **chia nhỏ phạm vi công việc thành các chặng gọn, dễ review và bảo đảm chất lượng**.
   - **KHÔNG** nén dòng gượng ép, gộp nhiều lệnh vào một dòng, hay cắt bỏ bước kiểm tra/tài liệu chỉ để nhét thêm tính năng vào cùng một lượt. Nếu một tính năng vượt 500 dòng code chính, hãy tách thành 2 chặng sạch sẽ.
4. **Giữ đúng phạm vi (No Over-engineering):** Ưu tiên giải pháp rõ ràng, dễ chạy và dễ demo đúng yêu cầu đồ án; không tự ý thêm hạ tầng nặng (Docker nhiều container, PostgreSQL, message broker phức tạp, lớp trừu tượng thừa) khi chưa được yêu cầu.
5. **Báo cáo trung thực:** Phân biệt rõ phần đã code + đã chạy test xác minh, phần mới chỉ thiết kế, và các giới hạn còn tồn tại.

---

## 4. Chuẩn mã nguồn & Nguyên tắc kỹ thuật dự án

- **Tổ chức thư mục rõ ràng:** Đặt code đúng vị trí theo chức năng:
  - `backend/app/core/` (cấu hình, DB, lỗi, auth, phân trang, responses)
  - `backend/app/schemas/` (Pydantic v2 strict models chia theo domain)
  - `backend/app/services/` (logic nghiệp vụ thuần)
  - `backend/app/api/` (FastAPI routers `/api/v1` và `/internal/v1`)
  - `backend/app/workers/` (MQTT subscriber)
  - `backend/bot/` (Telegram Bot Long Polling) & `backend/reports/` (báo cáo tuần)
- **Tuân thủ tuyệt đối Contract v1:**
  - Không tự bọc thêm vỏ `{"success": true, "data": ...}` làm sai `v1.schema.json` (`additionalProperties: false`).
  - Mọi timestamp lưu trong SQLite được chuẩn hóa UTC dạng 24 ký tự `YYYY-MM-DDTHH:MM:SS.sssZ`.
  - Cảm biến lỗi/thiếu dữ liệu giữ nguyên `null`, tuyệt đối không thay bằng `0`.
  - Giữ tách biệt 4 lớp dữ liệu: cảm biến thô (`sensor_readings`), ground truth (`label_sessions`), dự đoán ML (`predictions` với `rule`/`rf`/`xgb`) và hỗ trợ LLM / xác nhận người dùng (`method='llm'`, `user_confirmation_json`).
- **Không sửa code ngoài phạm vi (Minimal Diff):** Chỉ chỉnh sửa các file liên quan trực tiếp đến chặng hiện tại; không refactor diện rộng ngoài yêu cầu.

---

## 5. Kiểm thử & Xác minh bắt buộc sau mỗi lượt code

Mỗi chặng code mới phải đi kèm unit/integration test đầy đủ (cả trường hợp đúng, biên và dữ liệu lỗi; đối chiếu output với `contracts/v1.schema.json` khi làm API).

Trước khi báo hoàn thành một lượt code, bắt buộc chạy và xác nhận **toàn bộ pass** các lệnh sau (tại thư mục gốc repo):

```powershell
python -m unittest discover -s backend/tests -v
python -m unittest discover -s tests -v
ruff check backend/app backend/tests
```

Khi có liên quan đến schema/fixture, chạy thêm:

```powershell
python contracts/check_fixtures.py
```

Không được tuyên bố kiểm thử đã pass nếu chưa chạy lại các lệnh trên sau lần chỉnh sửa cuối cùng.
