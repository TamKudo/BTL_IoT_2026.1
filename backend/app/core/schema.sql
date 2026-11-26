-- SQLite WAL schema v1: 8 core tables (Contract 1.5) + 1 idempotency helper.

CREATE TABLE IF NOT EXISTS homes (
  home_id TEXT PRIMARY KEY CHECK (length(home_id) BETWEEN 1 AND 64),
  name TEXT,
  timezone TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
  node_id TEXT PRIMARY KEY CHECK (length(node_id) BETWEEN 1 AND 64),
  home_id TEXT NOT NULL REFERENCES homes(home_id),
  room_id TEXT NOT NULL CHECK (length(room_id) BETWEEN 1 AND 64),
  is_reference INTEGER NOT NULL DEFAULT 1 CHECK (is_reference IN (0, 1)),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nodes_home ON nodes(home_id, node_id);

CREATE TABLE IF NOT EXISTS sensor_readings (
  node_id TEXT NOT NULL REFERENCES nodes(node_id),
  boot_id TEXT NOT NULL CHECK (length(boot_id) BETWEEN 1 AND 64),
  seq INTEGER NOT NULL CHECK (seq >= 0),
  home_id TEXT NOT NULL REFERENCES homes(home_id),
  room_id TEXT NOT NULL CHECK (length(room_id) BETWEEN 1 AND 64),
  schema_version TEXT NOT NULL,
  uptime_ms INTEGER NOT NULL CHECK (uptime_ms >= 0),
  timestamp TEXT,
  pm1 REAL CHECK (pm1 IS NULL OR pm1 >= 0),
  pm25 REAL CHECK (pm25 IS NULL OR pm25 >= 0),
  pm10 REAL CHECK (pm10 IS NULL OR pm10 >= 0),
  particles_gt_03 INTEGER CHECK (particles_gt_03 IS NULL OR particles_gt_03 >= 0),
  particles_gt_05 INTEGER CHECK (particles_gt_05 IS NULL OR particles_gt_05 >= 0),
  particles_gt_10 INTEGER CHECK (particles_gt_10 IS NULL OR particles_gt_10 >= 0),
  particles_gt_25 INTEGER CHECK (particles_gt_25 IS NULL OR particles_gt_25 >= 0),
  particles_gt_50 INTEGER CHECK (particles_gt_50 IS NULL OR particles_gt_50 >= 0),
  particles_gt_100 INTEGER CHECK (particles_gt_100 IS NULL OR particles_gt_100 >= 0),
  voc_raw INTEGER CHECK (voc_raw IS NULL OR voc_raw >= 0),
  nox_raw INTEGER CHECK (nox_raw IS NULL OR nox_raw >= 0),
  co2 REAL CHECK (co2 IS NULL OR co2 >= 0),
  temperature REAL,
  humidity REAL CHECK (humidity IS NULL OR (humidity >= 0 AND humidity <= 100)),
  scd40_sample_at TEXT,
  time_synced INTEGER NOT NULL CHECK (time_synced IN (0, 1)),
  sensor_flags_json TEXT NOT NULL,
  received_at TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  PRIMARY KEY (node_id, boot_id, seq),
  CHECK (
    (time_synced = 1 AND timestamp IS NOT NULL)
    OR (time_synced = 0 AND timestamp IS NULL AND scd40_sample_at IS NULL)
  ),
  CHECK (scd40_sample_at IS NULL OR timestamp IS NULL OR scd40_sample_at <= timestamp)
);
CREATE INDEX IF NOT EXISTS idx_readings_cursor
  ON sensor_readings(time_synced, timestamp DESC, node_id DESC, boot_id DESC, seq DESC);
CREATE INDEX IF NOT EXISTS idx_readings_node_latest
  ON sensor_readings(node_id, time_synced, timestamp DESC, boot_id DESC, seq DESC);
CREATE INDEX IF NOT EXISTS idx_readings_home_room_time
  ON sensor_readings(home_id, room_id, time_synced, timestamp DESC);

CREATE TABLE IF NOT EXISTS node_status (
  node_id TEXT PRIMARY KEY REFERENCES nodes(node_id),
  home_id TEXT NOT NULL REFERENCES homes(home_id),
  room_id TEXT NOT NULL CHECK (length(room_id) BETWEEN 1 AND 64),
  boot_id TEXT,
  status_state TEXT NOT NULL DEFAULT 'offline'
    CHECK (status_state IN ('offline', 'awaiting_confirm', 'online_pending', 'online_confirmed')),
  last_seen_at TEXT,
  last_status_at TEXT,
  max_seq INTEGER NOT NULL DEFAULT -1,
  received_count INTEGER NOT NULL DEFAULT 0 CHECK (received_count >= 0),
  missing_packets INTEGER NOT NULL DEFAULT 0 CHECK (missing_packets >= 0),
  sensor_flags_json TEXT,
  known_boot_ids_json TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS label_sessions (
  label_id TEXT PRIMARY KEY CHECK (length(label_id) BETWEEN 1 AND 64),
  home_id TEXT NOT NULL REFERENCES homes(home_id),
  room_id TEXT NOT NULL CHECK (length(room_id) BETWEEN 1 AND 64),
  source_label TEXT NOT NULL CHECK (source_label IN (
    'incense', 'frying', 'boiling', 'mosquito_incense', 'cleaning',
    'occupied_room', 'outdoor_inflow', 'background', 'unknown', 'mixed'
  )),
  start_at TEXT NOT NULL,
  end_at TEXT,
  state TEXT NOT NULL CHECK (state IN ('active', 'completed', 'cancelled')),
  context_json TEXT NOT NULL,
  details TEXT,
  label_quality TEXT NOT NULL DEFAULT 'confirmed'
    CHECK (label_quality IN ('confirmed', 'uncertain')),
  revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
  history_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK (
    (state = 'active' AND end_at IS NULL)
    OR (state = 'completed' AND end_at IS NOT NULL AND end_at > start_at)
    OR (state = 'cancelled' AND (end_at IS NULL OR end_at > start_at))
  )
);
CREATE INDEX IF NOT EXISTS idx_labels_query
  ON label_sessions(home_id, room_id, start_at DESC, label_id DESC);

CREATE TABLE IF NOT EXISTS detected_events (
  event_id TEXT PRIMARY KEY CHECK (length(event_id) BETWEEN 1 AND 64),
  home_id TEXT NOT NULL REFERENCES homes(home_id),
  room_id TEXT NOT NULL CHECK (length(room_id) BETWEEN 1 AND 64),
  node_id TEXT NOT NULL REFERENCES nodes(node_id),
  start_at TEXT NOT NULL,
  detected_at TEXT NOT NULL,
  end_at TEXT,
  status TEXT NOT NULL DEFAULT 'ongoing' CHECK (status IN ('ongoing', 'closed')),
  feature_version TEXT NOT NULL DEFAULT 'features_v1',
  features_json TEXT,
  features_as_of TEXT,
  label_ids_json TEXT NOT NULL DEFAULT '[]',
  latest_prediction_id TEXT,
  latest_source_label TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK (detected_at >= start_at),
  CHECK (
    (status = 'ongoing' AND end_at IS NULL)
    OR (status = 'closed' AND end_at IS NOT NULL AND end_at >= detected_at)
  )
);
CREATE INDEX IF NOT EXISTS idx_events_query
  ON detected_events(home_id, room_id, start_at DESC, event_id DESC);
CREATE INDEX IF NOT EXISTS idx_events_source
  ON detected_events(latest_source_label, start_at DESC, event_id DESC);

CREATE TABLE IF NOT EXISTS predictions (
  seq_order INTEGER PRIMARY KEY AUTOINCREMENT,
  prediction_id TEXT NOT NULL UNIQUE CHECK (length(prediction_id) BETWEEN 1 AND 64),
  event_id TEXT NOT NULL REFERENCES detected_events(event_id),
  window_s INTEGER CHECK (window_s IS NULL OR window_s IN (30, 60, 120)),
  as_of TEXT NOT NULL,
  feature_version TEXT NOT NULL DEFAULT 'features_v1',
  features_json TEXT NOT NULL,
  source_label TEXT NOT NULL CHECK (source_label IN (
    'incense', 'frying', 'boiling', 'mosquito_incense', 'cleaning',
    'occupied_room', 'outdoor_inflow', 'background', 'unknown', 'mixed'
  )),
  confidence REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
  model_version TEXT NOT NULL CHECK (length(model_version) BETWEEN 1 AND 64),
  method TEXT NOT NULL CHECK (method IN ('rule', 'rf', 'xgb', 'llm')),
  decision_status TEXT NOT NULL CHECK (decision_status IN ('accepted', 'uncertain', 'mixed')),
  review_of_prediction_id TEXT REFERENCES predictions(prediction_id),
  explanation TEXT,
  follow_up_question TEXT,
  user_confirmation_json TEXT,
  created_at TEXT NOT NULL,
  CHECK (
    (method = 'llm' AND review_of_prediction_id IS NOT NULL AND confidence IS NULL AND explanation IS NOT NULL)
    OR (method != 'llm' AND review_of_prediction_id IS NULL)
  )
);
CREATE INDEX IF NOT EXISTS idx_predictions_event
  ON predictions(event_id, as_of ASC, seq_order ASC);

CREATE TABLE IF NOT EXISTS weekly_reports (
  home_id TEXT NOT NULL REFERENCES homes(home_id),
  room_scope TEXT NOT NULL,
  week_start TEXT NOT NULL,
  room_id TEXT,
  week_end TEXT NOT NULL,
  generated_at TEXT NOT NULL,
  coverage_ratio REAL CHECK (coverage_ratio IS NULL OR (coverage_ratio >= 0 AND coverage_ratio <= 1)),
  by_source_json TEXT NOT NULL,
  unclassified_duration_s REAL NOT NULL CHECK (unclassified_duration_s >= 0),
  recommendations_json TEXT NOT NULL,
  PRIMARY KEY (home_id, room_scope, week_start),
  CHECK (week_end > week_start),
  CHECK (
    (room_id IS NULL AND room_scope = '__ALL__')
    OR (room_id IS NOT NULL AND room_scope = room_id)
  )
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
  caller_id TEXT NOT NULL,
  route_key TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  response_body_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (caller_id, route_key, idempotency_key)
);
