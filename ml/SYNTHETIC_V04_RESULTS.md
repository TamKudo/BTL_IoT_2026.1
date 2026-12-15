# Synthetic v0.4 — dữ liệu, huấn luyện và kiểm tra

Bộ mới dựa trên script v0.3 người dùng cung cấp. Script đính kèm vẫn khai báo
v0.3 và còn giữ `scd40_sample_at` khi SCD40 stale; không dùng nguyên trạng rồi
chỉ đổi tên. Generator v0.4 nằm tại
[build_synthetic_v04_dataset.py](../backend/scripts/build_synthetic_v04_dataset.py).
Dữ liệu này hoàn toàn mô phỏng, không phải phép đo hay ground truth thu tại hộ.

## Thiết kế đã khóa trước khi chạy RF

- Seed `20261215`, 12 ngày 01–12/12/2026, ba phiên/ngày, một hộ H01/N01/R01.
- Mỗi phiên có bảy nguồn và một khoảng nền: 36 nhãn cho mỗi nguồn và 36 nhãn nền.
- Mỗi nguồn có 27 trường hợp tín hiệu mạnh và 9 trường hợp yếu. Tẩy rửa/nấu luộc
  mạnh có thể kèm tăng bụi; trường hợp yếu vẫn có thể không được detector bắt.
- Thời lượng các lớp nguồn cùng phân bố 180–300 giây; khoảng cách giữa các hoạt
  động là 360 giây. Không dùng thời lượng riêng để mã hóa nhãn lớp.
- Giữ trôi nền, nhiễu, nhiễu động không nhãn, jitter, mẫu SCD40 lặp khoảng 5 giây,
  warmup và dropout. Cảm biến không ok giữ null, gồm cả `scd40_sample_at`.
- PM10 được mô phỏng bằng đóng góp từng nguồn với tỷ lệ bụi có khoảng chồng lấn,
  thay cho một tỷ lệ cố định suốt phiên. Tất cả khoảng biên độ và tỷ lệ này là
  giả định chưa được kiểm chứng bằng phép đo thực tế.
- Không dùng RF, kết quả test hoặc yêu cầu phải có bảy ca accepted để điều chỉnh
  tham số generator. Readings không chứa source_label, context hoặc đáp án.

## Export và dataset ML06

[Export](../exports/synthetic-h01-v0.4/manifest.json) gồm ba file:
`readings.jsonl`, `labels.json`, `manifest.json`; hash và cấu hình mô phỏng có
trong manifest. Nhãn confirmed là nhãn biết từ quá trình sinh, không phải xác
nhận bởi người dùng thật. Các file dữ liệu và model trong exports/local bị Git bỏ qua.

| Mục | Kết quả |
|---|---:|
| Readings | 171.330 |
| Phiên nhãn | 288 = 252 nguồn + 36 nền |
| Phiên thu | 36 |
| Khoảng thời gian UTC | 01/12 07:06:04.123Z – 12/12 12:57:44.682Z |
| Event train đủ điều kiện | 179 |
| Event test đủ điều kiện | 37 |
| Snapshot ML06 | 864 |
| Phiên nguồn chưa ghép được event | 36/252 |
| Event không có nhãn | 1, giữ riêng ngoài train |

[Dataset dùng để train](../local/ml06/synthetic-h01-v0.4-r1/dataset.json) chia
theo ngày Việt Nam: train 01–10/12, test 11–12/12. Nhãn/sự kiện cùng split;
không đưa context hay xác nhận người dùng vào đặc trưng. Snapshot và tiền xử lý
dùng quy tắc hiện có, không sửa detector để làm tăng số ca phát hiện.

| Nguồn | Event train | Event test |
|---|---:|---:|
| boiling | 22 | 5 |
| cleaning | 23 | 4 |
| frying | 29 | 5 |
| incense | 29 | 5 |
| mosquito_incense | 27 | 6 |
| occupied_room | 27 | 6 |
| outdoor_inflow | 22 | 6 |

Các mốc sớm ML06 theo giờ bắt đầu nhãn. Tại 120 giây, train có 23 snapshot
cleaning, thay vì thiếu hoàn toàn như v0.3. Occupied_room ở 30 giây từ nhãn
vẫn chỉ có hai event train đã được phát hiện: tăng số phiên không loại bỏ độ trễ
vật lý của tín hiệu CO2 và detector.

## Kết quả offline, chưa có dữ liệu thật

Giữ tham số RF 200 cây/seed 42 và preprocessing chỉ fit trên train.

| Đánh giá | Mẫu số | Macro-F1 rule | Macro-F1 RF |
|---|---:|---:|---:|
| Cuối event ML07 | 37 event đủ điều kiện | 0,4524 | 0,8600 |
| 30 giây từ nhãn ML08 | 42 phiên nguồn test | 0,1122 | 0,6400 |
| 60 giây từ nhãn ML08 | 42 phiên nguồn test | 0,3135 | 0,7931 |
| 120 giây từ nhãn ML08 | 42 phiên nguồn test | 0,4048 | 0,8351 |

Detector phát hiện 37/42 phiên test, bỏ sót 5; không có báo giả trong các khoảng
nền test được gán nhãn. Các phiên không có prediction vẫn được tính trong ML08.
LOHO bỏ qua vì chỉ có một hộ. Không so trực tiếp các con số này với v0.3 để
kết luận mô hình tốt hơn trên thực tế: chính phân bố mô phỏng đã thay đổi.

- [Report ML07](../local/ml07/synthetic-h01-v0.4-rf-final-v1/report.json).
- [Report ML08](../local/ml08/synthetic-h01-v0.4-rf-early-v1/report.json), gồm theo lớp/hộ,
  confusion matrices, detector và ablation; không dùng ablation để chọn lại model chính.
- [Artifact realtime v2](../local/ml09/synthetic-h01-v0.4-rf-realtime-v2/report.json)
  được fit riêng theo `detected_at + 30/60/120` và cuối, chỉ dùng train. Điểm RF
  và chính sách chấp nhận giữ nguyên; metric ML08 không phải metric của artifact này.

Artifact realtime có 178 event train ở mỗi mốc 30/60/120 giây và 179 event cuối.
Cả bốn classifier đều có đủ bảy lớp; riêng cleaning có 23 event ở mỗi mốc.
Đã kiểm tra model loader và backend factory nạp artifact này thành công.

## Lệnh tái tạo

Thư mục đầu ra phải mới. Nếu đã có dữ liệu khác, chọn đường dẫn khác thay vì
ghi đè bộ đã khóa. Generator cuối đã được tái sinh độc lập và đối chiếu readings,
labels trùng từng byte; manifest chứa hash source generator cuối.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.scripts.build_synthetic_v04_dataset --out exports/synthetic-h01-v0.4
.\.venv\Scripts\python.exe -X utf8 -m ml.dataset --input exports/synthetic-h01-v0.4 --out local/ml06/synthetic-h01-v0.4-r1 --kind synthetic --test-groups 2
.\.venv\Scripts\python.exe -X utf8 -m ml.train --input local/ml06/synthetic-h01-v0.4-r1 --out local/ml07/synthetic-h01-v0.4-rf-final-v1
.\.venv\Scripts\python.exe -X utf8 -m ml.evaluate --input local/ml06/synthetic-h01-v0.4-r1 --export exports/synthetic-h01-v0.4 --out local/ml08/synthetic-h01-v0.4-rf-early-v1
.\.venv\Scripts\python.exe -X utf8 -m ml.runtime_model --input local/ml06/synthetic-h01-v0.4-r1 --export exports/synthetic-h01-v0.4 --out local/ml09/synthetic-h01-v0.4-rf-realtime-v2
```

Backend chưa được chuyển sang artifact v0.4 trong lượt tạo dữ liệu này.
Nếu sử dụng, đặt `ML_MODEL_PATH=local/ml09/synthetic-h01-v0.4-rf-realtime-v2`
trong `.env`, bỏ biến môi trường cũ cùng tên nếu có, rồi khởi động lại backend.

## Kiểm tra

106 test backend và 155 test Python chung pass; Ruff và ba fixture chung pass.
Sáu test mới kiểm tra độc lập việc sinh lặp, hash, schema, null, cadence SCD40,
cân bằng mạnh/yếu, thời lượng và từ chối ghi đè cả export còn dở. Generator v0.3
và các báo cáo v0.3 được giữ nguyên. Chưa dùng bộ này để tuyên bố khả năng nhận
diện trên cảm biến thật hoặc bảo đảm mọi ca demo đều accepted.
