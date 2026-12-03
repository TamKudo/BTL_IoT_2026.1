# Machine Learning

Thành phụ trách phát hiện sự kiện, trích đặc trưng, phân loại và đánh giá. Bắt đầu bằng đọc mẫu từ `contracts/fixtures/telemetry.json`, chỉ dùng bản ghi có timestamp hợp lệ theo contract. Dùng `event_flow.json` làm mẫu đầu ra trước khi nối Backend.

Giữ pipeline tính đặc trưng dùng chung cho huấn luyện và suy luận. Tách dữ liệu theo sự kiện/hộ và đánh giá sớm từ thời điểm bắt đầu theo nhãn. Mốc vận hành realtime tính từ `detected_at`. Xem [contract](../docs/Data_API_Contract.md).

Nhóm đã chọn Nova SDS011 cho hai kênh PM2.5 và PM10. Xây dựng đặc trưng bụi từ hai kênh này. Với readings từ SDS011, `pm1` và `particles_gt_*` là `null` nếu các trường đó còn xuất hiện trong dữ liệu. Fixture chung và bộ replay giả lập hiện dùng cờ cảm biến PMS5003 của [contract v1](../contracts/README.md).

SGP40 chỉ cung cấp `voc_raw`. Bỏ NOx khỏi tập đặc trưng dùng để huấn luyện và suy luận cho cấu hình mới. Khi đọc hoặc xuất theo v1, giữ `nox_raw` và `nox_raw_delta` là `null` cho dữ liệu SGP40. Giá trị NOx trong fixture là mẫu giả lập của cấu hình SGP41.

## ML-01 · Đọc và làm sạch readings

Chạy từ thư mục gốc bằng Python 3.11 trở lên, chỉ dùng thư viện chuẩn:

```powershell
python -m ml.readings
```

Kết quả trên fixture chung: **5 gói telemetry = 3 bản ghi hợp lệ cho replay + 1 gói trùng + 1 gói chưa có giờ**. Hai bản tin `status_online`/`status_lwt` được bỏ qua riêng, không tính là readings. Node `N01` có 3 bản ghi đầu ra; không có xung đột payload trong fixture.

Xuất dữ liệu đã làm sạch để dùng cho bước ML tiếp theo:

```powershell
python -m ml.readings --input contracts/fixtures/telemetry.json --output local/ml01_readings.json
```

File đầu ra chứa `summary` (bộ đếm), `by_node` (danh sách readings theo `node_id`) và `conflicts` (cùng khóa nhưng khác payload, giữ cả bản đầu và bản bị bỏ để đối chiếu). `local/` đã được Git bỏ qua. Không thay đổi fixture gốc.

Quy tắc xử lý trong [readings.py](readings.py):

- Đọc object ánh xạ tên kịch bản sang payload; phân biệt status bằng trường `online` và không có `seq`.
- Chống trùng theo đúng `(node_id, boot_id, seq)`, giữ bản đầu theo thứ tự đầu vào **trước khi sắp thời gian**. Node ID là duy nhất toàn hệ thống theo contract; reboot đổi `boot_id` nên có thể dùng lại `seq`.
- Các gói giao lại đều tính vào `duplicates`; gói cùng khóa khác payload còn được ghi vào `conflicts`. Số chưa có giờ chỉ đếm ở lần đầu của mỗi khóa. Vì vậy `total_readings = valid_readings + duplicates + without_timestamp`.
- Loại gói có `timestamp=null` hoặc thiếu timestamp khỏi đầu vào ML. Không suy ra giờ từ `received_at`, uptime hay gói sau. Timestamp sai định dạng/ngày giờ, khóa mẫu sai hoặc có timestamp nhưng `time_synced` khác `true` sẽ báo lỗi và dừng.
- Trong mỗi node, replay tăng dần theo `(timestamp, boot_id, seq)`. So sánh timestamp sau khi parse UTC để xử lý đúng cả dạng giây và mili giây. Giữ nguyên timestamp gốc trong đầu ra.
- Giữ `null` và số 0 thật; trường đo vắng mặt được điền `null`. Không nội suy, điền 0 hay loại cả dòng vì sensor lỗi. `sensor_unavailable` vẫn là một bản ghi có giờ hợp lệ, với các số đo `null`. Giữ `sensor_flags` và `scd40_sample_at` để bước sau xử lý chất lượng/tuổi mẫu.

`valid_readings` là số dòng duy nhất có giờ dùng cho replay, không có nghĩa mọi sensor đều có số đo hợp lệ. `clean_readings()` nhận iterable telemetry v1 để tái sử dụng khi tích hợp; kiểm tra khóa mẫu và thời gian, không thay thế bước xác thực toàn bộ schema ở Backend. ML-01 chỉ xử lý replay offline; chính sách bỏ mẫu realtime đến muộn sẽ nằm ở detector khi tích hợp.

```python
from ml.readings import load_fixture

result = load_fixture()
for node_id, readings in result.by_node.items():
    for reading in readings:
        pass  # Chuyển từng reading theo thời gian vào pipeline ML của node.
```

Kiểm thử ML-01 cùng các kiểm thử backend hiện có:

```powershell
python -m unittest discover -s tests -v
```

Fixture là dữ liệu tổng hợp để kiểm thử pipeline, không dùng làm kết quả huấn luyện/đánh giá thực nghiệm.
