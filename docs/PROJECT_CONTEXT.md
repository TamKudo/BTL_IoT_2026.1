# Project Context — BTL IoT Nhóm 10

> Tài liệu onboarding tóm tắt đề cương và những nội dung nhóm đã trao đổi. Giao diện phát triển nằm trong [Data API Contract](Data_API_Contract.md), còn cách chạy prototype nằm trong [DEVELOPMENT.md](DEVELOPMENT.md).

## 1. Tổng quan dự án

- **Học phần:** IoT và Ứng dụng, Trường CNTT&TT, Đại học Bách khoa Hà Nội.
- **Tên đề tài:** Hệ thống IoT nhận diện sớm nguồn phát thải trong nhà ở hộ gia đình Việt Nam bằng mạng cảm biến đa phương thức.
- **Tên tiếng Anh:** Early identification of indoor emission sources in Vietnamese households using a multi-sensor IoT network.
- **Quy mô:** Nhóm 4 thành viên, kế hoạch 12 tuần, triển khai 2–3 nút cảm biến và thu dữ liệu tại ít nhất 3 hộ gia đình.
- **Cảm biến bụi đã chọn:** Nhóm chuyển từ PMS5003 sang Nova SDS011 vì không mua được PMS5003. Firmware prototype trong repository vẫn dùng parser PMS5003. Hỗ trợ SDS011 cần được tích hợp và kiểm thử trên board.
- **Cảm biến khí đã chọn:** Nhóm chuyển từ SGP41 sang SGP40 để thu tín hiệu VOC raw và chấp nhận bỏ kênh NOx. Firmware prototype vẫn dùng trình tự đo của SGP41.
- **Trạng thái hiện tại:** Đã có đề cương, phương án phân công và prototype firmware ESP32 + HTTP/MQTT ingest + SQLite + API nhãn + detector PM2.5 + dữ liệu mô phỏng. Kiểm thử backend đã chạy trên máy phát triển, còn build firmware, phần cứng, MQTT end-to-end và dataset thực cần xác minh. Draft v1 và fixture chung sẵn sàng cho việc phát triển các module tiếp theo.

### Bài toán

Thiết bị giám sát chất lượng không khí giá rẻ thường chỉ hiển thị mức ô nhiễm mà không nhận diện nguồn phát thải. Cảm biến bụi quang học cũng có sai số phụ thuộc loại hạt. Các nguồn phát thải trong nhà ở Việt Nam có đặc điểm đa dạng; hệ thống cần kết hợp nhiều tín hiệu cảm biến và ngữ cảnh để phát hiện sự kiện, nhận diện nguồn gần thời gian thực và hỗ trợ người dùng hiểu dữ liệu chất lượng không khí.

### Mục tiêu

1. Thiết kế một mạng nút cảm biến ESP32 thu dữ liệu liên tục.
2. Thu thập và xây dựng dataset có gán nhãn từ sinh hoạt thông thường tại các hộ gia đình.
3. Phát hiện sự kiện và phân loại nguồn phát thải, đặc biệt ở giai đoạn đầu sự kiện.
4. Sử dụng LLM hỗ trợ những trường hợp mơ hồ; không sử dụng LLM để điều khiển thiết bị.
5. Cung cấp dashboard giám sát và báo cáo tuần.

## 2. Kiến trúc tổng thể

```mermaid
flowchart TD
    S[ESP32 và cảm biến] -->|MQTT| B[Backend]
    T[Telegram Bot] -->|Nhãn sự kiện| B
    B --> DB[(Time-series Database)]
    DB --> M[ML: Detection và Classification]
    M --> B
    B -->|Ca mơ hồ| L[LLM]
    L --> B
    B --> D[Dashboard và báo cáo]
    L -. Hỏi xác nhận .-> T
```

| Tầng | Vai trò |
|---|---|
| IoT | Thu và đóng gói dữ liệu cảm biến, đồng bộ thời gian, gửi MQTT |
| Backend | Tiếp nhận, kiểm tra, lưu trữ, cung cấp API, quản lý trạng thái node và nhãn |
| ML | Phát hiện sự kiện, trích xuất đặc trưng, phân loại nguồn, đánh giá mô hình |
| LLM | Hỗ trợ ca không chắc chắn và diễn đạt báo cáo từ số liệu đã tính |
| Dashboard | Hiển thị dữ liệu, sự kiện, dự đoán, độ tin cậy, trạng thái thiết bị |

## 3. Phạm vi chức năng theo đề cương

| Mã | Chức năng | Yêu cầu |
|---|---|---|
| F1 | Thu thập dữ liệu | ESP32 thu và gửi bản ghi định kỳ 1 giây, có ID, timestamp đồng bộ NTP, số thứ tự gói |
| F2 | Truyền và lưu trữ | MQTT QoS 1, LWT báo online/offline, backend lưu time-series và truy vấn lịch sử |
| F3 | Gán nhãn | Telegram Bot ghi nhận bắt đầu/kết thúc hoạt động, loại nguồn và ngữ cảnh |
| F4 | Phát hiện sự kiện | So sánh dữ liệu với mức nền để nhận diện thời điểm bắt đầu/kết thúc, tính đặc trưng |
| F5 | Phân loại | Rule-based baseline, Random Forest/XGBoost, kết quả có độ tin cậy; mô hình chạy backend |
| F6 | Xử lý mơ hồ | LLM nhận đặc trưng đã cấu trúc hóa, lịch sử phù hợp và hỗ trợ hỏi xác nhận qua Telegram |
| F7 | Báo cáo tuần | Thống kê mức ô nhiễm môi trường theo nguồn và thời gian, LLM diễn đạt nhận xét |
| F8 | Dashboard | Hiển thị dữ liệu theo thời gian, dự đoán, confidence, trạng thái node và lỗi hệ thống |

### Phần cứng

- ESP32 làm bộ điều khiển nút cảm biến.
- Nova SDS011: PM2.5 và PM10 qua UART, đơn vị µg/m³. PM1 và số đếm hạt theo kích thước nằm ngoài các kênh đo của SDS011.
- SGP40: tín hiệu VOC thô (`voc_raw`) qua I²C, tính theo ticks. Cấu hình này không có phép đo NOx.
- SCD40: CO₂, nhiệt độ và độ ẩm.
- Chu kỳ truyền gói dự kiến 1 giây; cần tuân theo chu kỳ tạo mẫu thật của từng cảm biến và ghi nhận thời điểm mẫu.

### Các lớp nguồn chính

Thắp hương; chiên xào; nấu canh/luộc; hương muỗi; hóa chất tẩy rửa; đông người/bí phòng; ô nhiễm ngoài trời tràn vào. Ngoài ra cần biểu diễn mức nền, không xác định và nhiều nguồn đồng thời. Mã lớp cụ thể nằm trong file contract.

## 4. Phân công nhóm (phương án đề xuất trong trao đổi)

| Thành viên | Module | Phạm vi |
|---|---|---|
| Tâm | IoT & Embedded | F1, phía thiết bị của F2: lắp ráp, firmware, MQTT, đồng bộ thời gian và kiểm thử node |
| Thuỷ | Backend & Data Engineering | F2, F3: MQTT broker, DB, API, Telegram Bot gán nhãn, pipeline dữ liệu |
| Thành | Machine Learning | F4, F5: xử lý dữ liệu, phát hiện sự kiện, đặc trưng, huấn luyện và đánh giá |
| Phúc | LLM & Frontend | F6, F7, F8: LLM, báo cáo, Dashboard, cảnh báo và giao diện xác nhận qua Bot |

Đây là đề xuất phân công, không phải xác nhận cuối cùng của từng thành viên. Tất cả cùng hỗ trợ thu thập dữ liệu tự nhiên, tích hợp, kiểm thử, viết báo cáo và chuẩn bị demo. Thành viên Backend cung cấp hạ tầng/API dùng chung; thành viên phụ trách LLM phối hợp với Backend để bổ sung luồng Telegram xác nhận dự đoán.

## 5. Chiến lược phát triển song song

Không triển khai tuần tự theo kiểu IoT xong mới làm backend, backend xong mới làm ML. Cả 4 module có thể bắt đầu bằng mock data/API sau khi thống nhất giao diện.

| Module | Có thể làm ngay | Phụ thuộc để hoàn thiện |
|---|---|---|
| IoT | Firmware, đọc cảm biến, mock JSON, MQTT | Linh kiện và broker để kiểm thử thật |
| Backend | DB, MQTT subscriber, REST API, Telegram Bot, dữ liệu giả lập | ESP32 gửi dữ liệu thật |
| ML | Pipeline xử lý, detection, feature extraction, model training/evaluation skeleton với dữ liệu thử | Dataset thực có nhãn để huấn luyện và chứng minh chất lượng |
| LLM & Dashboard | Mock API, UI, hiển thị dữ liệu, xử lý ca mơ hồ bằng mẫu giả lập | API, dự đoán ML và thống kê thực để tích hợp |

Đường găng dự án là thu thập được dữ liệu thực chất lượng và có gán nhãn đáng tin cậy. Mock/synthetic data chỉ dùng để kiểm thử pipeline, không dùng để tuyên bố độ chính xác ngoài thực tế.

## 6. Kế hoạch 12 tuần

| Tuần | Mục tiêu và kết quả |
|---|---|
| 1–2 | Nghiên cứu tài liệu/cảm biến, đặt linh kiện, chốt giao thức và contract; dựng MQTT, DB, Bot và pipeline với mock data |
| 3–4 | Lắp nút, hoàn thiện firmware, chạy thử độ ổn định và so khớp giữa các nút; thử thu dữ liệu tại một hộ |
| 4–8 | Thu dữ liệu tại ít nhất 3 hộ, kiểm tra chất lượng; xây dựng đặc trưng, baseline và mô hình ML song song |
| 8–10 | Đánh giá nhận diện sớm, tích hợp LLM, so sánh kết quả, hoàn thiện dashboard; cân nhắc mô hình nhẹ trên ESP32 nếu còn thời gian |
| 11–12 | Kiểm thử, viết báo cáo, chuẩn bị slide và demo trực tiếp/phát lại dữ liệu, hoàn thiện dataset ẩn danh |

## 7. Yêu cầu đánh giá Machine Learning

- Dùng PM2.5 và PM10 từ Nova SDS011 cho nhóm đặc trưng bụi (`pm1` và `particles_gt_*` đã được loại khỏi schema v1).
- Dùng VOC từ SGP40 cho nhóm đặc trưng khí (`nox_raw` và `features_v1.nox_raw_delta` đã được loại khỏi schema v1). Tập huấn luyện và đầu vào suy luận dùng 11 đặc trưng của `features_v1`, không phụ thuộc vào NOx.
- Baseline rule-based trước, sau đó Random Forest và/hoặc XGBoost để so sánh.
- Đánh giá khả năng nhận diện sớm tại 30, 60 và 120 giây kể từ thời điểm bắt đầu sự kiện.
- Macro-F1 và confusion matrix; chia tập theo sự kiện, không chia ngẫu nhiên theo từng dòng cảm biến.
- Leave-one-home-out để đánh giá khả năng tổng quát hóa sang hộ khác.
- Ablation: bỏ từng nhóm cảm biến để đánh giá đóng góp của từng nhóm.
- So sánh có/không có LLM trên những trường hợp khó, giữ nguyên kết quả ML gốc để đối chiếu.
- Chỉ dùng dữ liệu quan sát được tới mốc dự đoán, tránh leakage từ nhãn thật hoặc phần tương lai của sự kiện.
- Công bố trung thực hạn chế dataset nhỏ, chất lượng nhãn, chồng lấn nguồn và khả năng tổng quát hóa.

## 8. Quyết định giao tiếp và dữ liệu

Draft [Data API Contract v1](Data_API_Contract.md) quy định:

- Schema cho sensor reading, label session, detected event, prediction, node status và weekly report.
- MQTT topic, QoS, retain/LWT và quy tắc xử lý gói trùng/mất gói.
- REST API và giao tiếp nội bộ Backend–ML–LLM, ví dụ JSON và chuẩn lỗi.
- Mã lớp nguồn phát thải cố định và quy tắc gán nhãn.
- Checklist kiểm thử tích hợp giữa các module.

Các module dùng [fixture và schema chung](../contracts/README.md) để phát triển song song. Firmware và backend cần chuyển topic, schema và mã nhãn theo mục chuyển đổi trong contract. [Phân công thư mục](TEAM_WORKFLOW.md) xác định người phụ trách từng giao diện.

Contract v1, schema JSON, fixture, backend và pipeline ML đã thống nhất chuyển sang cấu hình **Nova SDS011 + SGP40 + SCD40**: dùng `sensor_flags.sds011`, `sensor_flags.sgp40`, `sensor_flags.scd40`, chỉ giữ `pm25`, `pm10`, `voc_raw` và 11 đặc trưng `features_v1` (đã loại bỏ `pm1`, 6 kênh `particles_gt_*`, `nox_raw` và `nox_raw_delta`). Xem [quy ước chuyển đổi](Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại).

## 9. Ràng buộc và an toàn

- Thu thập dữ liệu từ sinh hoạt thông thường, với sự đồng ý của hộ gia đình; không chủ động tạo khói, đốt vật liệu, phát tán hóa chất, đóng kín phòng hoặc tăng phơi nhiễm để lấy dữ liệu. Không yêu cầu hút thuốc hay đốt vàng mã trong nhà.
- Không lưu địa chỉ, danh tính hay thông tin riêng tư không cần thiết; ẩn danh dữ liệu trước khi công bố hoặc gửi tới LLM.
- LLM chỉ hỗ trợ nhận diện và diễn đạt kết quả, không điều khiển thiết bị hoặc đưa ra chẩn đoán y tế.
- Kết quả cảm biến giá rẻ và tích phân nồng độ theo thời gian là chỉ số môi trường tham khảo, không khẳng định liều phơi nhiễm cá nhân hoặc quan hệ nhân quả.
- Giữ dữ liệu gốc, nhãn thật và dự đoán độc lập. Không dùng dự đoán làm nhãn thật nếu chưa xác nhận.

## 10. Những quyết định còn mở

Prototype đang dùng Arduino C++/PlatformIO cho firmware, thư viện chuẩn Python cho HTTP, `paho-mqtt` cho ingest và SQLite cho lưu trữ. Repository đã có `firmware/`, `backend/`, `tests/`, `docs/`. Đây là lựa chọn của bản thử ban đầu, chưa phải quyết định công nghệ cuối cùng cho toàn hệ thống.

Chưa chốt framework frontend/backend mở rộng, có chuyển PostgreSQL/TimescaleDB hay không, MQTT broker cụ thể, nhà cung cấp LLM, triển khai, schema/nhãn theo contract, ngưỡng detector chính thức, đặc trưng và số lượng mẫu mỗi lớp. Chọn DB dựa trên kết quả pilot/khối lượng ghi và nhu cầu truy vấn; PostgreSQL/TimescaleDB vẫn là phương án đề xuất. Ngưỡng PM2.5 hiện có chỉ phục vụ kiểm thử pipeline.

Ưu tiên MVP hoàn chỉnh trên backend trước; edge ML trên ESP32 là mục tiêu mở rộng nếu đủ thời gian. Agent nên bám phạm vi đề cương, phân biệt yêu cầu bắt buộc và đề xuất, ưu tiên phương án đơn giản và dễ tích hợp phù hợp đồ án sinh viên 12 tuần.

## 11. Những điểm cần bổ sung sau rà soát repository

- **Đồng bộ phân công:** kế hoạch cũ chia A/B phụ trách hai phần firmware; cập nhật theo phương án Tâm/Thuỷ/Thành/Phúc ở mục 4. Phân công vẫn là đề xuất, chưa phải xác nhận của từng thành viên.
- **Phạm vi bàn giao:** pipeline cảm biến → ingest → DB → nhãn → detection/classification là mốc tích hợp đầu. F6/F7/F8 vẫn thuộc phạm vi đề tài, triển khai sau khi dữ liệu và baseline ổn định; chỉ edge ML là mục tiêu mở rộng.
- **Nhãn:** draft v1 quy định mã cho mức nền/nhiều nguồn, phiên nhãn và revision. API prototype hiện chỉ nhận một nhãn nguồn với thời gian bắt đầu và kết thúc.
- **Độ tin cậy dữ liệu:** chưa có queue offline bền vững, quarantine cho mẫu chưa NTP, lưu status/LWT và phục hồi detector sau restart. Cần hoàn thiện và thử mất mạng trước thu chính thức.
- **Quyền sở hữu detector:** HTTP server và MQTT worker có state RAM riêng. Một node cần một luồng ingest sở hữu detector cho tới khi có cơ chế state dùng chung.
- **Tính đúng của phép đo:** giữ riêng chu kỳ phát gói và chu kỳ sensor, raw khí và chỉ số khí, ground truth và dự đoán. Cần thêm timestamp/cờ mẫu mới và manifest dataset trước huấn luyện.
- **Đánh giá tái lập:** chốt split theo sự kiện/nhà trước tuning; theo dõi cả lỗi phát hiện, độ trễ, tỷ lệ unknown và độ phủ dữ liệu. Các mốc 30/60/120 giây chỉ dùng dữ liệu quan sát được đến thời điểm đó.

Kế hoạch chi tiết và các tiêu chí nghiệm thu đề xuất nằm trong [PLAN.md](../PLAN.md). Tài liệu hiện mô tả prototype và hướng triển khai, chưa khẳng định hệ thống đã hoàn thành F1–F8 hoặc có độ chính xác thực nghiệm.
