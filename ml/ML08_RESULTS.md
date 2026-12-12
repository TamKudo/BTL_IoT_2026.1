# ML-08 · Kết quả nhận diện sớm

Ngày chạy: **12/12/2026**. Bản hiện hành: **synthetic-h01-v0.3**,
evaluation `ml08-v1`, RF `rf-early-v1`, baseline `rule-v2`, đặc trưng
`features_v1`. Đây là đánh giá offline trên dữ liệu giả lập một hộ.

## Lệnh tái chạy và artifact

Dùng Python hệ thống có dependency backend và `ml/requirements.txt`;
`.venv` hiện chưa có scikit-learn/NumPy.

```powershell
python -m ml.evaluate --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out local/ml08/synthetic-h01-v0.3-rf-early-v1-r2
```

- [Report đầy đủ](../local/ml08/synthetic-h01-v0.3-rf-early-v1-r2/report.json).
- [Record từng nhãn/mốc](../local/ml08/synthetic-h01-v0.3-rf-early-v1-r2/test_predictions.jsonl).
- [Pipeline đã fit](../local/ml08/synthetic-h01-v0.3-rf-early-v1-r2/model.joblib).
- [Dataset ML-06](../local/ml06/synthetic-h01-v0.3/dataset.json).

Lệnh chấp nhận chạy lại giống hệt; khi thay dữ liệu/code, chọn thư mục mới.
Artifact ghi hash code, export, dataset, model và phiên bản thư viện.

Dataset metadata SHA-256: `c6fa06a699c55ca75eeeee0a395194d8b77d753150f0493d79c3780aeaf2583f`.

Samples SHA-256: `4b9df9d70315c8c25022f427694c5e34104df083a6b4d3bf7497dd000c969d3b`.

## Phương pháp và mẫu số

Giữ train theo 02–05/12/2026 và test theo 06–07/12/2026 từ ML-06.
Train có 62 event đủ điều kiện, nhưng tại mỗi mốc chỉ dùng event có snapshot.
Test gồm **42 phiên nhãn nguồn đã xác nhận, 6 phiên/lớp**, kể cả phiên detector
không phát hiện. Sáu phiên nền test phục vụ audit báo giả, không phải lớp RF.

Mốc đánh giá là `label.start_at + 30/60/120 giây`. Snapshot chỉ dùng dữ liệu
sẵn có tới mốc đó. Fit RF và tiền xử lý riêng từng mốc bằng train tương ứng;
không dùng snapshot cuối hoặc RF cuối event của ML-07. RF gồm 200 cây,
`min_samples_leaf=2`, `max_features='sqrt'`, `class_weight='balanced'`,
seed 42, `n_jobs=1`. Cột toàn null ở train bị bỏ; trung vị và chỉ báo thiếu chỉ
fit trên train. Snapshot gốc vẫn giữ null.

Macro-F1 chính trung bình đủ bảy lớp. `unknown` và `no_prediction` đều tính
là lỗi ở lớp thật và giữ thành hai cột riêng trong ma trận. Tỷ lệ của cả hai dùng
mẫu số 42 phiên test. `available_macro_f1` là chỉ số phụ tính trên ca có
prediction, vẫn trung bình đủ bảy lớp; không thay macro-F1 chính bằng chỉ số phụ.

Khi chưa phát hiện, không có event đủ điều kiện hoặc event đã đóng, không có
prediction tại mốc đó. Không mang prediction cuối sang mốc sau. Record JSONL
là dữ liệu offline: đồng hồ nhãn thật và `no_prediction` không phải payload
`predictionCreate` để gửi vào API realtime.

## Tổng hợp theo mốc

| Mốc (s) | Event train có snapshot | F1 baseline | F1 RF | Chưa prediction | Unknown baseline | Unknown RF |
| --- | --- | --- | --- | --- | --- | --- |
| 30 | 48 | 0,1143 | 0,3078 | 12/42 (28,57%) | 26/42 (61,90%) | 0/42 |
| 60 | 58 | 0,2095 | 0,5113 | 9/42 (21,43%) | 26/42 (61,90%) | 0/42 |
| 120 | 55 | 0,3714 | 0,5464 | 9/42 (21,43%) | 21/42 (50,00%) | 0/42 |

| Mốc (s) | Trạng thái test | F1 baseline trên ca có prediction | F1 RF trên ca có prediction |
| --- | --- | --- | --- |
| 30 | available=30; no_eligible_event=8; not_detected=4 | 0,1429 | 0,3316 |
| 60 | available=33; no_eligible_event=8; not_detected=1 | 0,2857 | 0,6371 |
| 120 | available=33; event_closed=1; no_eligible_event=8 | 0,5000 | 0,5991 |

Ở 120 giây có 34 phiên đã được detector phát hiện nhưng chỉ 33 phiên còn
snapshot sớm hợp lệ: một event đã đóng. Vì vậy có 9 ca chưa có prediction,
trong khi số chưa được phát hiện ở mốc này là 8.

## Theo lớp và hộ

Mỗi lớp test có 6 phiên. Precision/recall/F1 từng lớp đầy đủ nằm trong report.

| Lớp | Train 30/60/120 s | F1 baseline 30/60/120 s | F1 RF 30/60/120 s | Chưa prediction 30/60/120 s |
| --- | --- | --- | --- | --- |
| `boiling` | 1 / 2 / 2 | 0,0000 / 0,0000 / 0,5000 | 0,0000 / 0,2857 / 0,0000 | 4 / 4 / 4 |
| `cleaning` | 1 / 2 / 1 | 0,8000 / 0,8000 / 0,8000 | 0,5000 / 0,5000 / 0,2857 | 2 / 2 / 2 |
| `frying` | 12 / 12 / 11 | 0,0000 / 0,0000 / 0,5000 | 0,4000 / 0,7692 / 0,6667 | 0 / 0 / 0 |
| `incense` | 12 / 12 / 12 | 0,0000 / 0,0000 / 0,0000 | 0,5455 / 0,7692 / 0,7273 | 0 / 0 / 0 |
| `mosquito_incense` | 12 / 12 / 12 | 0,0000 / 0,0000 / 0,0000 | 0,1538 / 0,0000 / 0,5455 | 0 / 0 / 1 |
| `occupied_room` | 0 / 8 / 10 | 0,0000 / 0,6667 / 0,8000 | 0,0000 / 0,6667 / 0,8000 | 6 / 3 / 2 |
| `outdoor_inflow` | 10 / 10 / 7 | 0,0000 / 0,0000 / 0,0000 | 0,5556 / 0,5882 / 0,8000 | 0 / 0 / 0 |

| Hộ | Mốc (s) | Phiên test | F1 baseline | F1 RF |
| --- | --- | --- | --- | --- |
| H01 | 30 | 42 | 0,1143 | 0,3078 |
| H01 | 60 | 42 | 0,2095 | 0,5113 |
| H01 | 120 | 42 | 0,3714 | 0,5464 |

Có lớp chỉ có 1–3 event train ở một mốc; `occupied_room` không có mẫu train
khả dụng tại 30 giây. Không diễn giải F1 thấp chỉ từ lỗi classifier khi detector
chưa tạo snapshot. Danh sách lớp thiếu ở từng mốc nằm trong `models` của report.

## Detector: bỏ sót, báo giả và độ trễ

Ghép một-một trong cùng hộ/phòng khi khoảng event và nhãn giao nhau. Xét nhãn
theo thứ tự bắt đầu; chọn event chưa ghép có `detected_at` gần giờ nhãn bắt đầu
nhất. Một event dài không được tính là phát hiện hai phiên nhãn.

| Lớp | Phiên test | Phát hiện | Bỏ sót | Trung vị độ trễ (s) |
| --- | --- | --- | --- | --- |
| boiling | 6 | 2 | 4 | 16,502 |
| cleaning | 6 | 4 | 2 | 19,000 |
| frying | 6 | 6 | 0 | 11,000 |
| incense | 6 | 6 | 0 | 10,502 |
| mosquito_incense | 6 | 6 | 0 | 11,000 |
| occupied_room | 6 | 4 | 2 | 50,000 |
| outdoor_inflow | 6 | 6 | 0 | 15,500 |
| Tổng | 42 | 34 | 8 | 14,000 |

| Mốc (s) | Đã phát hiện và sẵn có | Chưa phát hiện/sẵn có |
| --- | --- | --- |
| 30 | 30 | 12 |
| 60 | 33 | 9 |
| 120 | 34 | 8 |

Độ trễ từ giờ nhãn bắt đầu tới `detected_at` trên 34 phiên phát hiện:
trung bình **18,206 s**, trung vị **14,000 s**,
P95 **47,300 s**, khoảng **7,004–73,000 s**.
Độ trễ tới lúc event sẵn có tại backend: trung vị
**14,226 s**, P95 **47,441 s**.
Giữ độ trễ có dấu; có 0 phát hiện trước giờ nhãn.
Thống kê trễ không bao gồm 8 phiên bỏ sót.

Báo giả: **0 event trong 6 phiên nền test đã xác nhận**.
Có 0 event test không chấm điểm. Chỉ chấm báo giả
trong nền có nhãn; event chưa có nhãn hoặc nhãn mơ hồ giữ riêng trong
`unscored_event_keys`, không tự xem là nền. Kết quả này không chứng minh tỷ lệ
báo giả ngoài thực tế bằng 0.

## Ablation đặc trưng

Giữ detector, split và cửa sổ khả dụng; bỏ nhóm đặc trưng khỏi classifier rồi
fit lại train. PM gồm năm đặc trưng PM và `valid_sample_ratio`; VOC gồm
`voc_raw_delta`; SCD40 gồm CO₂, nhiệt độ, độ ẩm. Giữ `duration_s` ở mọi biến thể.

| Biến thể RF | Macro-F1 30 s | Macro-F1 60 s | Macro-F1 120 s |
| --- | --- | --- | --- |
| rf | 0,3078 | 0,5113 | 0,5464 |
| rf_without_pm | 0,3299 | 0,5187 | 0,6220 |
| rf_without_voc | 0,2476 | 0,4101 | 0,4627 |
| rf_without_scd40 | 0,4104 | 0,4039 | 0,4741 |

Bỏ PM có F1 cao hơn tại 120 giây, bỏ SCD40 có F1 cao hơn tại 30 giây trên split
này. Đây là phân tích thăm dò trên dữ liệu nhỏ và synthetic; không dùng kết quả
test để đổi mô hình chính hoặc kết luận cảm biến không có ích. Ablation này chưa
đo ảnh hưởng của việc tắt cảm biến lên detector.

## Ma trận nhầm lẫn

Hàng là nhãn thật, cột là dự đoán. B = boiling, C = cleaning, F = frying,
I = incense, M = mosquito_incense, O = occupied_room, T = outdoor_inflow,
U = unknown, N = no_prediction. Mỗi hàng có 6 phiên test.

### rule · 30 giây

| Thật / Dự đoán | B | C | F | I | M | O | T | U | N |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 4 |
| C | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| F | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| I | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| M | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| O | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| T | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |

### rf · 30 giây

| Thật / Dự đoán | B | C | F | I | M | O | T | U | N |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 4 |
| C | 0 | 2 | 1 | 0 | 0 | 0 | 1 | 0 | 2 |
| F | 0 | 0 | 2 | 0 | 3 | 0 | 1 | 0 | 0 |
| I | 0 | 0 | 0 | 3 | 2 | 0 | 1 | 0 | 0 |
| M | 0 | 0 | 1 | 2 | 1 | 0 | 2 | 0 | 0 |
| O | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| T | 0 | 0 | 0 | 0 | 1 | 0 | 5 | 0 | 0 |

### rule · 60 giây

| Thật / Dự đoán | B | C | F | I | M | O | T | U | N |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 4 |
| C | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| F | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| I | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| M | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| O | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 3 |
| T | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |

### rf · 60 giây

| Thật / Dự đoán | B | C | F | I | M | O | T | U | N |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 4 |
| C | 0 | 2 | 0 | 0 | 0 | 0 | 2 | 0 | 2 |
| F | 0 | 0 | 5 | 0 | 1 | 0 | 0 | 0 | 0 |
| I | 0 | 0 | 0 | 5 | 0 | 0 | 1 | 0 | 0 |
| M | 0 | 0 | 1 | 2 | 0 | 0 | 3 | 0 | 0 |
| O | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 3 |
| T | 0 | 0 | 0 | 0 | 1 | 0 | 5 | 0 | 0 |

### rule · 120 giây

| Thật / Dự đoán | B | C | F | I | M | O | T | U | N |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| C | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| F | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 4 | 0 |
| I | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| M | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 1 |
| O | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 2 |
| T | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |

### rf · 120 giây

| Thật / Dự đoán | B | C | F | I | M | O | T | U | N |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 4 |
| C | 0 | 1 | 1 | 0 | 1 | 0 | 1 | 0 | 2 |
| F | 0 | 0 | 5 | 0 | 1 | 0 | 0 | 0 | 0 |
| I | 0 | 0 | 0 | 4 | 0 | 0 | 2 | 0 | 0 |
| M | 0 | 0 | 1 | 1 | 3 | 0 | 0 | 0 | 1 |
| O | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 2 |
| T | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 | 0 |

## Giới hạn và kiểm tra

LOHO: **skipped**, vì export chỉ có H01. CLI có nhánh fit từng hộ giữ lại khi
có ít nhất hai hộ; nhánh này đã kiểm thử bằng fixture hai hộ. Chưa có kết quả
tổng quát hóa thực nghiệm sang hộ khác.

Các số liệu phản ánh dữ liệu giả lập một hộ và split ngày hiện tại. Thiếu mẫu
train ở một số lớp, nhất là boiling/cleaning và occupied_room tại 30 giây.
Chưa hiệu chỉnh xác suất hoặc chọn ngưỡng chấp nhận. Không so trực tiếp F1
ML-07 và ML-08: ML-07 dùng 34 event phát hiện ở cuối; ML-08 dùng đủ 42 phiên
nhãn và dữ liệu tới mốc sớm. LOHO/ablation là các phép thử riêng, không dùng
tuning trên test chính. Classifier realtime đã được nối trong
[ML-09](ML09_RESULTS.md), dùng artifact riêng theo đồng hồ `detected_at`.

Đã kiểm thử: giữ đủ mẫu số khi bỏ sót; tách unknown/chưa dự đoán; mốc nhãn;
độ trễ có giờ nhận; đóng event; báo giả trên nền đã xác nhận; ghép một-một;
không học từ snapshot cuối/test; ablation; LOHO tách hộ; kiểm tra export/hash;
nạp lại model và chạy lại CLI. Kiểm tra toàn repo được ghi nhận khi bàn giao.
