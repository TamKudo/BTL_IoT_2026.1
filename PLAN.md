# Kế hoạch triển khai BTL IoT Nhóm 10

Ngày lập: 09/11/2026. Thời lượng dự kiến: 12 tuần tính từ khi nhóm bắt đầu.

Đối chiếu context và repository: 26/11/2026. Xem [context cập nhật](docs/PROJECT_CONTEXT.md)
và [hướng dẫn phát triển](docs/DEVELOPMENT.md); thời gian 12 tuần là kế hoạch tương đối,
chưa xác nhận ngày khởi đầu/kết thúc thực tế của nhóm.

Đề tài: Hệ thống IoT nhận diện sớm nguồn phát thải trong nhà ở hộ gia đình Việt Nam bằng mạng cảm biến đa phương thức.

## 1. Mục tiêu và phạm vi

Xây dựng 3 nút ESP32 thu PM2.5, PM10, VOC raw, CO₂, nhiệt độ và độ ẩm rồi truyền về backend để gán nhãn, phát hiện sự kiện, phân loại nguồn và hiển thị kết quả. Nhóm chọn Nova SDS011 cho kênh bụi do không mua được PMS5003. SGP40 thay SGP41 nên đợt thu mới bỏ kênh NOx. Làm ổn định một nút trước khi nhân thành 3 nút. Có thể bắt đầu với 2 nút theo đề cương, nhưng cần lên lịch luân chuyển nếu thu ở ít nhất 3 nhà.

Các lớp nguồn: hương, chiên xào, nấu canh/luộc, hương muỗi, hóa chất tẩy rửa, đông người/bí phòng, ô nhiễm ngoài trời tràn vào. Thêm unknown để từ chối kết luận khi thiếu bằng chứng. Cần chốt cách lưu nền và nhiều nguồn theo contract; API nhãn hiện chỉ hỗ trợ một nguồn và trường details, chưa có biểu diễn đa nguồn chuẩn hóa.

Mốc tích hợp đầu tiên là thu dữ liệu đáng tin cậy, gán nhãn, detection, baseline và RF hoặc XGBoost. F6/F7/F8 (LLM, báo cáo tuần, dashboard) vẫn thuộc phạm vi đề tài, được hoàn thiện sau khi pipeline dữ liệu/baseline ổn định để bàn giao và demo F1–F8. Suy luận mô hình trên ESP32 là mục tiêu mở rộng; phân loại chính chạy ở backend.

## 2. Hiện trạng code

Đã có prototype: firmware Arduino C++ trong PlatformIO; parser PMS5003, giao tiếp I²C SGP41/SCD40, JSON, NTP, MQTT QoS 1, LWT; backend SQLite/API, worker MQTT, lưu nhãn khoảng thời gian, detector PM2.5 và dữ liệu mô phỏng. Kiểm thử backend bao phủ luồng detector/chống trùng/nhãn và từ chối timestamp, sequence, số đo hoặc nhãn sai kiểu/phạm vi lưu trữ. Xem lệnh chạy trong [hướng dẫn phát triển](docs/DEVELOPMENT.md).

Firmware chưa được biên dịch và kiểm tra trên phần cứng. Cần chuẩn bị PlatformIO Core/toolchain trước khi build firmware. Backend chưa có phân loại 7 lớp, Telegram, dashboard, báo cáo tuần hoặc LLM. Detector hiện chỉ là prototype và trả unknown. Cần kiểm thử HTTP và MQTT end-to-end trên môi trường triển khai và mạch thật.

[Contract v1](docs/Data_API_Contract.md) và [fixture chung](contracts/README.md) đã có trong repo.
Schema, topic và mã nhãn prototype cần chuyển đổi theo contract. Khi tích hợp SDS011 và SGP40, nhóm cần chốt cờ chất lượng và cách chuyển đổi dữ liệu với các module dùng v1. Xem [quy ước chuyển đổi](docs/Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại) và [phân công thư mục](docs/TEAM_WORKFLOW.md).
HTTP server và MQTT worker giữ state detector riêng; trước mắt mỗi node chỉ đi qua một
tiến trình ingest. State chưa phục hồi sau restart; chưa có quarantine hoặc lưu LWT.

## 3. Hardware cần chuẩn bị

Ưu tiên cùng model/cùng lô cho các nút. Mua cảm biến dạng breakout/module đã có chân cắm và sơ đồ rõ ràng, tránh mua IC rời nếu nhóm chưa làm PCB hàn SMD.

| Linh kiện | Cho 1 nút | Cho 3 nút | Vai trò và lưu ý |
|---|---:|---:|---|
| ESP32 DevKit dùng ESP32-WROOM-32 | 1 | 3 | Phù hợp cấu hình esp32dev hiện tại; nếu đổi S3/C3 phải sửa board và chân |
| Nova SDS011 kèm cáp đúng đầu nối | 1 | 3 | PM2.5 và PM10 qua UART |
| Module SGP40 | 1 | 3 | VOC raw qua I²C, địa chỉ `0x59` |
| Module SCD40 | 1 | 3 | CO₂ thực, nhiệt độ, độ ẩm; không thay bằng cảm biến chỉ tính eCO₂ |
| Nguồn USB 5 V 2 A ổn định | 1 | 3 | Mức dự phòng đề xuất, không phải dòng tiêu thụ cố định; kiểm tra đường cấp nguồn thực tế |
| Cáp USB có truyền dữ liệu, đúng cổng ESP32 | 1 | 3 | Dùng nạp code và cấp nguồn khi thử |
| Breadboard và dây jumper | 1 bộ | 3 bộ | Lắp thử; chuyển sang dây/bo hàn chắc trước đợt đo dài |
| Bo đục lỗ hoặc PCB, header, terminal, dây cố định | 1 bộ | 3 bộ | Giảm lỗi tiếp xúc khi triển khai |
| Vỏ có thông khí và chân đỡ | 1 | 3 | Chừa cửa hút/xả SDS011 và đặt SCD40 xa nguồn nhiệt ESP32 |
| Nhãn mã nút và mã linh kiện | 1 bộ | 3 bộ | Quản lý node_id, serial, phiên bản và lịch sử sửa |

Thiết bị dùng chung: máy tính chạy MQTT/backend, Wi-Fi 2.4 GHz có Internet để đồng bộ NTP, đồng hồ vạn năng, dụng cụ hàn, dây nối và linh kiện dự phòng. Có thể dùng laptop hiện có; chưa cần mua Raspberry Pi nếu laptop đảm nhận được server.

Tùy chọn hữu ích: USB power meter để kiểm tra nguồn; logic analyzer cho lỗi UART/I²C; microSD module + thẻ cho thu offline dài; RTC DS3231 + pin nếu cần giữ giờ khi mất điện/Internet; SHT31/SHT4x riêng nếu cần nhiệt độ/độ ẩm ở vị trí ít chịu nhiệt tự thân. Các phần tùy chọn này cần thêm driver và kiểm thử, không nằm trong firmware hiện có.

Không cần relay/quạt điều khiển ở bản đầu vì đề cương tập trung nhận diện và khuyến nghị. Không chốt giá khi chưa có báo giá và model module cụ thể.

### Nguồn cấp và sơ đồ kết nối dự kiến

| Thiết bị/tín hiệu | ESP32 DevKit WROOM-32 dự kiến | Điều kiện |
|---|---|---|
| SGP40 SDA + SCD40 SDA | GPIO21 | I²C dùng chung, pull-up về 3.3 V |
| SGP40 SCL + SCD40 SCL | GPIO22 | Kiểm tra điện trở pull-up đã có trên hai module |
| SDS011 TX | GPIO16 / UART RX | UART 9600, 8N1, logic 3.3 V |
| SDS011 RX | GPIO17 / UART TX | Dùng khi ESP32 cần gửi lệnh |
| GND các module | GND chung | Bắt buộc khi dùng nguồn riêng |
| SDS011 nguồn | Đường 5 V đủ dòng | Đối chiếu thứ tự chân với datasheet và cáp thực tế |
| SGP40/SCD40 VIN | Theo đúng sơ đồ breakout | Chốt module trước khi đấu nguồn |

Chip SGP40 dùng nguồn 1.7–3.6 V. Kiểm tra sơ đồ breakout để chọn điện áp VIN. SCD40 chip hỗ trợ nguồn rộng hơn, nhưng cần kiểm tra cả mức I²C và dòng đỉnh. Nếu SCD40 dùng 3.3 V, bảo đảm bộ ổn áp cấp đủ dòng cho cả nó và ESP32; nếu module dùng 5 V, chỉ nối I²C trực tiếp khi module có chuyển mức phù hợp. Không kéo SDA/SCL của ESP32 lên 5 V. Không nối chồng hai nguồn 5 V vào board nếu chưa rõ mạch bảo vệ.

SCD40 cập nhật định kỳ khoảng 5 giây, không tạo một phép đo CO₂ mới mỗi giây. SDS011 phát khung UART 1 Hz khi chạy liên tục. Cần xác nhận thời gian ổn định sau khi bật hoặc đánh thức SDS011 trong đợt thử phần cứng. Với SGP40, gọi lệnh `sgp40_measure_raw_signal` theo nhịp 1 Hz và chờ mẫu theo datasheet. Theo dõi độ ổn định VOC khi mới bật để xác định lúc đánh dấu `warming_up`.

## 4. Firmware phải code những gì

| Nhóm chức năng | Công việc cụ thể | Hiện trạng | Ưu tiên |
|---|---|---|---|
| Cấu hình nút | home_id, node_id, room_id, Wi-Fi, broker, firmware_version, schema_version; cấu hình ngoài mã nguồn/NVS | Có cấu hình compile-time cơ bản | P0 |
| Khởi động và tự kiểm tra | Reset reason, kiểm tra I²C/UART, trạng thái từng sensor, nhận diện sensor lỗi; vẫn chạy khi một sensor hỏng | Còn thiếu self-test đầy đủ | P0 |
| Nova SDS011 | Parser khung UART 10 byte, kiểm tra đầu/cuối khung và checksum, giải mã PM2.5/PM10, xử lý mất đồng bộ và quá hạn | Prototype đang dùng parser PMS5003 | P0 |
| SGP40 | Đọc một giá trị VOC raw mỗi giây, kiểm tra CRC và bù nhiệt độ/độ ẩm. Ghi nhận khi phải dùng giá trị bù mặc định | Prototype dùng lệnh đo và chu trình conditioning của SGP41. Cần chuyển sang trình điều khiển SGP40 | P0 |
| SCD40 | Start periodic, data-ready, CRC, đọc mỗi lần có số mới; lưu tuổi dữ liệu, cấu hình offset/ASC có chủ đích | Có giao tiếp ban đầu | P0 |
| Lập lịch | Thu/phát 1 Hz, không bị reconnect chặn; ghi thời điểm từng phép đo và phát hiện trễ | Có vòng lặp cơ bản, còn delay | P0 |
| Đồng bộ thời gian | NTP UTC, uptime monotonic, time_quality; xử lý trước sync và khi giờ nhảy | Có NTP; chưa lưu được gói chưa sync | P0 |
| Giao thức JSON | Đơn vị, trường thiếu/null, tuổi số đo, mã chất lượng; seq tăng theo lần lấy mẫu, boot_id mới mỗi lần boot | Có schema cơ bản | P0 |
| Wi-Fi/MQTT | Reconnect có backoff, client ID duy nhất, QoS 1, theo dõi PUBACK, LWT retained, heartbeat | Có reconnect đơn giản và LWT | P0 |
| Đệm khi mất mạng | Queue có giới hạn; lưu LittleFS hoặc SD; phát lại theo ts gốc, không đổi seq; xác nhận rồi xóa | Chưa có | P0 |
| Phục hồi lỗi | Retry có giới hạn, khởi tạo lại sensor/bus, watchdog, đếm lỗi; không reboot lặp vô hạn | Chưa có đầy đủ | P0 |
| Giám sát | RSSI, free heap, reset reason, queue depth, dropped_samples, sensor error count, thời gian mẫu cuối | Chưa có | P0 |
| Bảo mật | Credentials riêng từng nút, MQTT auth/TLS, kiểm tra chứng chỉ, không commit secret | Mới bỏ config.h khỏi Git | P1 |
| Bảo trì | Cấu hình có version, factory reset, log mức độ, OTA có xác thực/rollback nếu cần | Chưa có | P1 |
| VOC Index | Tính từ VOC raw theo thuật toán Sensirion và lưu riêng giá trị raw | Chưa có; tùy mục tiêu phân tích | P1 |
| Inference trên ESP32 | Model nhỏ, chuẩn hóa giống train, đo RAM/flash/latency, version model và fallback unknown | Chưa có; sau khi có model tốt | P2 |

P0: hoàn thành trước thu chính thức. P1: hoàn thiện trước triển khai dài hạn, trong đó bảo mật phải hoàn thành trước khi mở hệ thống ra ngoài mạng lab. P2: mục tiêu mở rộng.

### Quy ước cần chốt trước khi nhân bản nút

- SDS011 xuất PM2.5 và PM10 theo µg/m³ (`pm1` và `particles_gt_*` đã loại khỏi schema v1; khi đọc log prototype cũ còn các cột này thì bỏ qua hoặc giữ `null`).
- CO₂ dùng ppm, nhiệt độ dùng °C, độ ẩm dùng %RH. `voc_raw` từ SGP40 là tín hiệu thô tính theo ticks (`nox_raw` và `features_v1.nox_raw_delta` đã loại khỏi schema v1).
- Timestamp phép đo, timestamp gửi và timestamp backend nhận là ba đại lượng khác nhau. CO₂ được lặp trong gói 1 Hz phải có tuổi số đo và cờ có mẫu mới để không giả tăng số mẫu.
- Chưa sync NTP: lưu riêng với boot_id/uptime/time_quality. Chỉ quy đổi UTC khi có cơ sở; không gán giờ nhận thành giờ đo cho dữ liệu phát lại.
- Boot ID nên dùng UUID hoặc định danh đủ dài; khóa chống trùng gồm home_id/node_id/boot_id/seq. Bản prototype mới dùng giá trị ngẫu nhiên 32 bit, cần nâng cấp.
- Queue ví dụ 300 byte/gói, 1 Hz: khoảng 1.08 MB/giờ, 25.9 MB/ngày chưa tính overhead. Đo kích thước gói thật và flash partition trước khi chọn thời gian đệm; không hứa giữ 24 giờ trong flash mặc định.

### Tách cấu trúc firmware

Giữ main.cpp chỉ điều phối. Tách các module SensorSDS011, SensorSGP40, SensorSCD40, Scheduler, TimeService, Telemetry, MqttService, OfflineBuffer, HealthMonitor và ConfigStore. FreeRTOS chỉ dùng khi cần; ưu tiên state machine không chặn và queue rõ ràng trước.

## 5. Backend và nghiên cứu phải làm song song

Luồng hệ thống: cảm biến → ESP32 → MQTT → ingest/kiểm tra dữ liệu → cơ sở dữ liệu → phát hiện sự kiện/trích đặc trưng → phân loại → dashboard, Telegram và báo cáo.

1. Chốt schema và migration, lưu raw bất biến; thêm quarantine, trạng thái LWT, mất seq, lỗi sensor và dedup bền vững. SQLite phù hợp thử sớm; trước thu chính thức quyết định PostgreSQL/TimescaleDB và kiểm thử khối lượng ghi thực.
2. Telegram: bắt đầu/kết thúc sự kiện, chọn nguồn, số lượng, cửa/quạt/hút mùi/số người, xác nhận và sửa nhãn; lưu UTC và múi giờ hiển thị Asia/Ho_Chi_Minh. Quản lý token ngoài Git.
3. Detector đa biến có mức nền theo node, ngưỡng và thời gian kết thúc có hysteresis. Phải phục hồi state sau restart và xử lý late/out-of-order data.
4. Trích đặc trưng đỉnh, độ dốc, diện tích tăng trên nền, thời lượng, tỷ lệ đỉnh PM2.5/PM10 và thay đổi VOC, CO₂, nhiệt độ, độ ẩm. Tách rõ đặc trưng online dùng được tại 30/60/120 giây với đặc trưng chỉ biết khi sự kiện kết thúc.
5. Baseline rule-based rồi RF; thử XGBoost nếu đem lại lợi ích. Lưu version pipeline, tham số, nhãn và model. Đánh giá độ tin cậy/calibration; hỗ trợ unknown và nhiều nguồn.
6. Dashboard: lịch sử/realtime, nguồn và confidence, cờ chất lượng, offline, gap, queue backlog; có chế độ phát lại dữ liệu demo.
7. LLM chỉ nhận đặc trưng đã ẩn danh khi khó phân loại, có timeout và lưu audit; không điều khiển thiết bị. Khi hỏi Telegram phải ghi câu trả lời bổ sung và tách nó khỏi ground truth đánh giá độc lập.
8. Báo cáo tuần: tích phân nồng độ theo thời gian, độ phủ dữ liệu, khoảng vượt ngưỡng đã định nghĩa, đóng góp theo nguồn dự đoán và phần unknown. Nồng độ tại nút không tự tương đương liều hít vào cá nhân hay chứng minh quan hệ nhân quả.

## 6. Kế hoạch 12 tuần

| Tuần | Hardware và firmware | Backend và dữ liệu | Điều kiện hoàn thành |
|---|---|---|---|
| 1 | Chốt module/board, BOM, sơ đồ nguồn và chân; build project hiện tại | Chốt schema, quy ước dữ liệu và nhãn | Một bản thiết kế, build log và pipeline mô phỏng tái chạy được |
| 2 | Lắp 1 nút; kiểm thử riêng từng sensor; JSON và NTP | Broker, DB, Telegram tối thiểu và replay | Đọc được dữ liệu thật lên DB với đơn vị/cờ chất lượng đúng |
| 3 | Queue, PUBACK, reconnect, timeout, watchdog; bắt đầu nhân bản | Giám sát seq, LWT, quarantine, chống trùng | Thử mất Wi-Fi/broker/cảm biến có kết quả rõ |
| 4 | Hoàn thiện 3 nút, đặt cạnh nhau, chạy 48 giờ và thu thử | QA, sửa quy trình nhãn, detector đầu tiên | Báo cáo độ phủ, lỗi, sai lệch giữa nút và quy trình thu v1 |
| 5–6 | Thu tại các nhà, kiểm tra hằng ngày | Gán nhãn, feature pipeline, rule baseline | Dữ liệu có manifest, nhãn và log điều kiện môi trường |
| 7–8 | Tiếp tục thu; khóa phiên bản firmware ổn định | RF/XGBoost; chia theo sự kiện/nhà; dashboard | Dataset v1 và baseline có thể tái lập |
| 9 | Theo dõi độ ổn định; thử model nhẹ nếu còn thời gian | Đánh giá sớm 30/60/120 giây, ablation, confidence | Bảng metric và lỗi theo lớp/nhà |
| 10 | Chốt cấu hình demo | LLM ca khó, báo cáo tuần, so sánh có/không LLM | Demo tích hợp và đánh giá độc lập |
| 11 | Đóng gói phần cứng, hướng dẫn vận hành | Báo cáo, biểu đồ, kiểm tra ẩn danh dữ liệu | Bản báo cáo và kịch bản demo hoàn chỉnh |
| 12 | Diễn tập demo trực tiếp + replay dự phòng | Hoàn thiện slide, dataset, mã và hướng dẫn | Bộ nộp tái chạy được, hạn chế được công bố rõ |

Nếu linh kiện về muộn, tiếp tục schema, ingest, bot và replay bằng dữ liệu mô phỏng; không tính dữ liệu mô phỏng vào kết quả thực nghiệm.

## 7. Phân công gợi ý cho nhóm 4 người

| Thành viên / module | Trách nhiệm chính | Bàn giao |
|---|---|---|
| Tâm — IoT & Embedded | F1 và phía thiết bị của F2: hardware, sensor, firmware, NTP, MQTT, queue và health | Nút ổn định, sơ đồ, giao thức và biên bản QA/mất mạng |
| Thuỷ — Backend & Data Engineering | F2/F3: broker, ingest, DB, API, Telegram gán nhãn, chất lượng dữ liệu | Hạ tầng/API chung, nhãn và pipeline dữ liệu tái chạy được |
| Thành — Machine Learning | F4/F5: detector, features, baseline, RF/XGBoost và đánh giá | Baseline/model, split, metrics và phân tích lỗi |
| Phúc — LLM & Frontend | F6/F7/F8: LLM ca khó, báo cáo tuần, dashboard và giao diện xác nhận qua Bot | Giao diện demo, báo cáo và so sánh có/không LLM |

Đây là phương án đề xuất từ context nhóm, chưa phải xác nhận phân công cuối cùng.
Cả nhóm cùng thu dữ liệu, rà soát nhãn, tích hợp, viết báo cáo và chuẩn bị demo.
Tâm/Thuỷ phối hợp giao diện firmware–backend; Thuỷ/Thành phối hợp dữ liệu/nhãn và
Backend–ML; Thuỷ/Phúc phối hợp API/dashboard và Telegram xác nhận dự đoán.

## 8. Thu dữ liệu và đánh giá

Thu ở ít nhất 3 nhà theo đề cương, ghi metadata về nhà/phòng/nút và ngữ cảnh nhưng dùng mã ẩn danh. Có khoảng nền trước và sau hoạt động. Ghi cả sự kiện âm tính/nền và ca nhiều nguồn, tránh chỉ chọn các đỉnh dễ nhận diện.

Chỉ ghi nhận hoạt động sinh hoạt phù hợp với quy trình an toàn đã thống nhất; không đốt vàng mã trong nhà, không yêu cầu hút thuốc hay cố tạo phơi nhiễm để lấy dữ liệu. Có sự đồng ý của hộ gia đình; không công bố địa chỉ, chat ID hoặc thông tin nhận diện cá nhân.

Mục tiêu khởi đầu đề xuất: 15–20 sự kiện hợp lệ mỗi lớp trên toàn bộ nghiên cứu, phân bố ở ít nhất 3 nhà nếu thực tế cho phép; đây là mốc lập kế hoạch, chưa đủ để bảo đảm hiệu năng. Sau pilot điều chỉnh theo số lượng, độ đa dạng và khả năng thu an toàn. Không tạo nguồn nguy hiểm chỉ để cân bằng lớp; công bố rõ lớp thiếu dữ liệu.

Nhãn “ngoài trời tràn vào” cần bằng chứng bổ sung như thời điểm mở cửa, quan sát/nguồn đo tham chiếu phù hợp; chỉ có nút trong nhà thì khả năng xác nhận nguồn này còn hạn chế. Cảm biến đặt cạnh nhau chỉ đánh giá tính nhất quán tương đối, không thay thiết bị tham chiếu để hiệu chuẩn tuyệt đối.

Không chia ngẫu nhiên các hàng 1 giây của cùng sự kiện sang train/test. Giữ toàn bộ sự kiện ở một fold; leave-one-home-out; fit scaler, chọn feature, ngưỡng và tuning chỉ trên train. Với dự đoán sớm chỉ dùng dữ liệu có sẵn đến thời điểm dự đoán, không dùng đỉnh hay thời lượng tương lai. Báo cáo mốc tính từ nhãn bắt đầu và độ trễ phát hiện thực tế.

Đánh giá: macro-F1, precision/recall từng lớp, confusion matrix; phát hiện sự kiện có false alarm và độ trễ; độ phủ dữ liệu/unknown; so sánh bỏ từng nhóm cảm biến; so sánh LLM trên cùng tập ca khó với chi phí/độ trễ. Không mặc định LLM cải thiện trước khi đo.

## 9. Kiểm thử và tiêu chí nghiệm thu đề xuất

Các ngưỡng dưới đây là mục tiêu kỹ thuật đề xuất, cần chốt sau pilot, không phải kết quả đã đạt.

| Bài thử | Cách kiểm tra | Mục tiêu |
|---|---|---|
| Build/nạp | Build sạch, nạp và boot trên đúng board | 3/3 nút khởi động được, version/ID đúng |
| Sensor riêng lẻ | Đối chiếu protocol, CRC/checksum, rút từng sensor | Sensor khác vẫn thu; báo lỗi thay vì số 0 giả |
| Nhịp thu | Chạy 1 giờ, phân tích thời gian mẫu | Mục tiêu ≥99% slot 1 giây có bản ghi; tuổi CO₂ phản ánh 5 giây |
| Chạy bền | 48 giờ cả 3 nút trong điều kiện định trước | Không reset bất thường, không rò bộ nhớ tăng dần; có báo cáo gap |
| Mất Wi-Fi/broker | Ngắt lần lượt 5 phút, 15 phút và vượt dung lượng queue | Trong dung lượng: phát lại đủ; quá dung lượng: báo chính xác dropped_samples |
| QoS 1 | Tạo giao lại, restart worker và phát lại | DB không tạo bản sao cho cùng khóa mẫu |
| NTP | Boot không Internet; khôi phục; thử chỉnh thời gian | Không giả timestamp, dữ liệu chưa sync được phân biệt |
| Điện/boot | Mất điện trong lúc ghi queue | Khôi phục được hoặc phát hiện hỏng; không im lặng mất dữ liệu |
| Nhãn | Start/stop, sửa nhãn, lệch múi giờ | Khoảng nhãn ghép đúng UTC, có lịch sử chỉnh sửa |
| Mô hình | Chạy script trên split đã khóa | Metric tái lập, không rò rỉ sự kiện/nhà |
| Demo | Live một nút + replay đã ghi | Có thể trình diễn khi Wi-Fi hoặc phần cứng gặp trục trặc |

## 10. Thứ tự việc cần làm ngay

1. Chụp/ghi model chính xác của ESP32 và breakout dự định mua; kiểm tra sơ đồ nguồn rồi chốt BOM cho 1 nút.
2. Khởi tạo PlatformIO Core/toolchain, build firmware hiện tại và xử lý dependency/API nếu có lỗi.
3. Thêm parser SDS011 và trình điều khiển SGP40. Thử riêng SDS011, SGP40 và SCD40 rồi ghép một nút để kiểm tra giai đoạn khởi động và cờ dữ liệu mới/cũ.
4. Sửa firmware thành module, hoàn thiện timestamp, queue/PUBACK và health telemetry.
5. Dựng broker/DB trên máy thật; xác nhận một bản ghi từ sensor đến DB, thử mất mạng/phát lại.
6. Hoàn thiện Telegram tối thiểu rồi chạy pilot; chỉ nhân 3 nút và thu chính thức sau khi qua mốc QA.

## 11. Nguồn kỹ thuật

- [Datasheet Sensirion SGP40](https://sensirion.com/media/documents/296373BB/6203C5DF/Sensirion_Gas_Sensors_Datasheet_SGP40.pdf) mô tả nguồn cấp, lệnh đo và cách bù nhiệt độ/độ ẩm.
- SCD4x, chu kỳ đo và đặc tính điện: https://sensirion.com/en/media/documents/E0F04247/631EF271/CD_DS_SCD40_SCD41_Datasheet_D1.pdf
- [Datasheet Nova Fitness SDS011 v1.4](https://www-sd-nf.oss-cn-beijing.aliyuncs.com/%E5%AE%98%E7%BD%91%E4%B8%8B%E8%BD%BD/SDS011%20laser%20PM2.5%20sensor%20specification-V1.4.pdf#page=6) mô tả nguồn, các chân và khung UART.

Khi chốt linh kiện phải dùng thêm schematic/datasheet của breakout cụ thể; datasheet chip không thay thế sơ đồ module.
