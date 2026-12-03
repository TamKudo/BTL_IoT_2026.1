# Đặc tả Định dạng Export Dataset v1.0 (Bàn giao M1 → M3A → M4)

> **Người bàn giao:** Thuỷ (`backend/`) · **Người tiếp nhận:** Thành (`ml/` — loader `ML-01`, replay `ML-02`, split `ML-06`)
>
> **Script xuất dữ liệu:** [export_dataset.py](../backend/scripts/export_dataset.py)
> **Schema gốc đối chiếu:** [contracts/v1.schema.json](../contracts/v1.schema.json) (`#/$defs/reading`, `#/$defs/label`)

---

## 1. Cấu trúc gói export

Mỗi lần xuất dữ liệu theo phiên bản (ví dụ `pilot-v0.1` ở M3A hoặc `v1.0` ở M4) tạo ra 1 thư mục gồm đúng **3 file UTF-8**:

```text
exports/pilot_v0_1/
├── readings.jsonl   # Mỗi dòng là 1 JSON sensor_reading (khớp #/$defs/reading)
├── labels.json      # Mảng JSON các phiên nhãn đã hoàn tất (khớp #/$defs/label)
└── manifest.json    # Metadata phiên bản, bộ lọc, chất lượng dữ liệu, label_revisions & SHA-256
```

> **Lưu ý Git:** Không commit thư mục `exports/` chứa dữ liệu thu thực tế tại hộ gia đình lên Git công khai; chỉ chia sẻ nội bộ nhóm hoặc bản đã rà soát ẩn danh (`--strip-details`).

---

## 2. Lệnh xuất dữ liệu (CLI)

Từ thư mục gốc repo:

```powershell
# Xuất mẫu pilot từ DB hiện có (tự loại home_id='demo', unsynced, active và cancelled)
python -m backend.scripts.export_dataset --db indoor_v1.db --out exports/pilot_v0_1 --version pilot-v0.1

# Xuất khóa dataset M4 theo hộ, khoảng thời gian UTC, chỉ lấy nhãn confirmed và xóa details tự do
python -m backend.scripts.export_dataset `
  --db indoor_v1.db `
  --out exports/dataset_v1_0 `
  --version v1.0 `
  --homes H01,H02,H03 `
  --from 2026-11-26T00:00:00Z `
  --to 2026-12-03T00:00:00Z `
  --confirmed-only `
  --strip-details
```

| Tham số | Bắt buộc | Mặc định | Ý nghĩa |
|---|---|---|---|
| `--db` | Không | `DB_PATH` (`.env`) | Đường dẫn file SQLite |
| `--out` | Có | — | Thư mục đích chứa 3 file export |
| `--version` | Có | — | Nhãn phiên bản dataset (`1..64` ký tự, ví dụ `pilot-v0.1`, `v1.0`) |
| `--homes` | Không | Tất cả (trừ `demo`) | Danh sách mã hộ ẩn danh cách nhau bởi dấu phẩy (`H01,H02`) |
| `--from`, `--to` | Không | Không giới hạn | Khoảng thời gian UTC `[from, to)` (`from < to`, hậu tố `Z`) |
| `--confirmed-only` | Không | `false` | Chỉ xuất nhãn `label_quality = "confirmed"` (bỏ `uncertain`) |
| `--strip-details` | Không | `false` | Đặt toàn bộ trường `details` về `null` khi chia sẻ/công bố ẩn danh |
| `--include-demo` | Không | `false` | Cho phép xuất cả `home_id = "demo"` (chỉ dùng khi test) |

---

## 3. Quy tắc dữ liệu & chống rò rỉ (Leakage)

1. **`readings.jsonl`:**
   - **Chỉ gồm bản ghi hợp lệ đã đồng bộ giờ:** `time_synced = true` và `timestamp != null` (dạng UTC 24 ký tự `YYYY-MM-DDTHH:MM:SS.sssZ`).
   - **Thứ tự sắp xếp tăng dần** theo `(home_id, room_id, node_id, timestamp, boot_id, seq)` → Thành đọc tuần tự từng dòng là chạy replay `ML-02` đúng dòng thời gian ngay.
   - **Giá trị cảm biến thiếu/lỗi giữ nguyên `null`** kèm `sensor_flags` và `scd40_sample_at` (không tự điền `0`, không nội suy).
2. **`labels.json`:**
   - **Chỉ gồm các phiên `state = "completed"`** (`end_at > start_at`), sắp tăng dần theo `(home_id, room_id, start_at, label_id)`.
   - Phiên `active` (chưa kết thúc) và `cancelled` bị loại khỏi `labels.json` nhưng được đếm rõ trong `manifest.json` để rà soát lỗi thao tác ở M3A.
   - **Tách riêng ground truth:** tuyệt đối không trộn dự đoán `predictions` (ML/LLM) hay `user_confirmation_json` vào `labels.json`.
   - Khi ghép ground truth theo Contract 1.3: lấy các phiên `state == "completed"` và `label_quality == "confirmed"` cùng `(home_id, room_id)` có giao với khoảng sự kiện; đoạn nhiều nguồn chính chồng lấn quy về nhóm `mixed`.
3. **`manifest.json`:**
   - Chỉ dùng mã ẩn danh (`home_id`, `room_id`, `node_id`), không xuất `homes.name`, `chat_id` hay token.
   - Ghi nhận `sha256` của `readings.jsonl` và `labels.json` cùng bảng `label_revisions: {label_id: revision}` để khóa bản dữ liệu tái lập giữa Thuỷ và Thành ở M4.

---

## 4. Ví dụ dữ liệu mẫu (khớp `contracts/v1.schema.json`)

### 4.1. `readings.jsonl` (mỗi dòng 1 object)

```json
{"schema_version":"1.0","home_id":"H01","room_id":"R01","node_id":"N01","boot_id":"B001","seq":120,"uptime_ms":120000,"timestamp":"2026-11-26T01:00:00.000Z","pm1":null,"pm25":12.0,"pm10":18.0,"particles_gt_03":null,"particles_gt_05":null,"particles_gt_10":null,"particles_gt_25":null,"particles_gt_50":null,"particles_gt_100":null,"voc_raw":25000,"nox_raw":null,"co2":650.0,"temperature":25.4,"humidity":62.1,"scd40_sample_at":"2026-11-26T00:59:57.000Z","time_synced":true,"sensor_flags":{"pms5003":"ok","sgp41":"ok","scd40":"ok"},"received_at":"2026-11-26T01:00:00.120Z"}
{"schema_version":"1.0","home_id":"H01","room_id":"R01","node_id":"N01","boot_id":"B001","seq":121,"uptime_ms":121000,"timestamp":"2026-11-26T01:00:01.000Z","pm1":null,"pm25":null,"pm10":null,"particles_gt_03":null,"particles_gt_05":null,"particles_gt_10":null,"particles_gt_25":null,"particles_gt_50":null,"particles_gt_100":null,"voc_raw":null,"nox_raw":null,"co2":null,"temperature":null,"humidity":null,"scd40_sample_at":null,"time_synced":true,"sensor_flags":{"pms5003":"error","sgp41":"warming_up","scd40":"stale"},"received_at":"2026-11-26T01:00:01.120Z"}
```

### 4.2. `labels.json`

```json
[
  {
    "label_id": "L_87421a9994c94b67",
    "home_id": "H01",
    "room_id": "R01",
    "source_label": "occupied_room",
    "start_at": "2026-11-26T01:00:00.000Z",
    "end_at": "2026-11-26T01:02:00.000Z",
    "state": "completed",
    "context": {
      "window_open": true,
      "occupancy": 3
    },
    "details": null,
    "label_quality": "confirmed",
    "revision": 2
  }
]
```

### 4.3. `manifest.json`

```json
{
  "export_format_version": "1.0",
  "schema_version": "1.0",
  "dataset_version": "pilot-v0.1",
  "exported_at": "2026-11-30T16:00:00.000Z",
  "filters": {
    "homes": ["H01"],
    "exclude_demo": true,
    "from": null,
    "to": null,
    "confirmed_only": false,
    "strip_details": false
  },
  "files": {
    "readings": {"path": "readings.jsonl", "count": 2, "sha256": "<sha256_hex>"},
    "labels": {"path": "labels.json", "count": 1, "sha256": "<sha256_hex>"}
  },
  "nodes": [
    {"home_id": "H01", "room_id": "R01", "node_id": "N01", "is_reference": true}
  ],
  "readings_quality": {
    "exported_synced_count": 2,
    "excluded_unsynced_count": 1,
    "time_range_utc": {
      "min_timestamp": "2026-11-26T01:00:00.000Z",
      "max_timestamp": "2026-11-26T01:00:01.000Z"
    },
    "sensor_ok_counts": {"pms5003": 1, "sgp41": 1, "scd40": 1},
    "by_node": {
      "N01": {"exported_count": 2, "unsynced_count": 1, "missing_packets_current_boot": 0}
    }
  },
  "labels_quality": {
    "exported_completed_count": 1,
    "confirmed_count": 1,
    "uncertain_count": 0,
    "excluded_active_count": 1,
    "excluded_cancelled_count": 0,
    "excluded_uncertain_count": 0,
    "by_source_label": {"occupied_room": 1},
    "by_home": {"H01": 1},
    "label_revisions": {"L_87421a9994c94b67": 2}
  }
}
```

---

## 5. Ví dụ đọc nhanh trong `ml/` (Python chuẩn & pandas)

```python
import json
from pathlib import Path

root = Path('exports/pilot_v0_1')
manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
labels = json.loads((root / 'labels.json').read_text(encoding='utf-8'))
ground_truth = [x for x in labels if x['label_quality'] == 'confirmed']

# Đọc streaming từng dòng theo đúng thứ tự thời gian để chạy replay / detector:
with (root / 'readings.jsonl').open(encoding='utf-8') as f:
    for line in f:
        reading = json.loads(line)
        # ... đẩy vào detector / feature extractor
```

*(Hoặc bằng pandas: `df = pd.read_json("exports/pilot_v0_1/readings.jsonl", lines=True)`).*
