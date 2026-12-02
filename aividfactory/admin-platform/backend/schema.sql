-- AIVidFactory Admin Platform · SQLite schema v1
-- 实测 2026-12-02：WAL 模式、外键 RESTRICT/CASCADE、CHECK、UNIQUE 全部验证通过。
-- 设计原则：SQLite 只存元数据与指针；生产真相仍在 episode.json / queue_state.json / 快照文件。

PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;

CREATE TABLE IF NOT EXISTS schema_version (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL,
  note TEXT
);

CREATE TABLE IF NOT EXISTS projects (
  id                  TEXT PRIMARY KEY,
  name                TEXT NOT NULL,
  mold                TEXT NOT NULL CHECK (mold IN ('science','drama','kids')),
  stage               INTEGER NOT NULL DEFAULT 1 CHECK (stage BETWEEN 1 AND 4),
  stage_gate_result   TEXT,
  episode_path        TEXT NOT NULL,
  queue_state_path    TEXT NOT NULL,
  current_snapshot_id TEXT,
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL,
  deleted_at          TEXT,  -- FIX: 详设建议的软删列，实施采纳
  FOREIGN KEY (current_snapshot_id) REFERENCES snapshots(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_projects_mold ON projects(mold);
CREATE INDEX IF NOT EXISTS idx_projects_stage ON projects(stage);
CREATE INDEX IF NOT EXISTS idx_projects_updated ON projects(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_projects_deleted ON projects(deleted_at);

CREATE TABLE IF NOT EXISTS snapshots (
  id           TEXT PRIMARY KEY,
  project_id   TEXT NOT NULL,
  version      INTEGER NOT NULL,
  note         TEXT,
  config_path  TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  referenced_by_output INTEGER NOT NULL DEFAULT 0 CHECK (referenced_by_output IN (0,1)),
  created_at   TEXT NOT NULL,
  UNIQUE (project_id, version),
  FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_snapshots_project ON snapshots(project_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_snapshots_ref ON snapshots(referenced_by_output);

CREATE TABLE IF NOT EXISTS outputs (
  id             TEXT PRIMARY KEY,
  project_id     TEXT NOT NULL,
  snapshot_id    TEXT NOT NULL,
  file_path      TEXT NOT NULL UNIQUE,
  duration_sec   REAL,
  resolution     TEXT,
  fps            INTEGER,
  qc_pass        INTEGER NOT NULL DEFAULT 0 CHECK (qc_pass IN (0,1)),
  qc_report_path TEXT,
  archived       INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  created_at     TEXT NOT NULL,
  FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
  FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_outputs_project ON outputs(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_outputs_snapshot ON outputs(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_outputs_archived ON outputs(archived);

CREATE TABLE IF NOT EXISTS audit_log (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            TEXT NOT NULL,
  actor         TEXT NOT NULL DEFAULT 'admin',
  action        TEXT NOT NULL,
  target_type   TEXT NOT NULL,
  target_id     TEXT,
  result        TEXT NOT NULL CHECK (result IN ('ok','denied','error')),
  detail_json   TEXT,
  confirm_token TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log(target_type, target_id);

CREATE TABLE IF NOT EXISTS app_settings (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT OR IGNORE INTO schema_version(version, applied_at, note)
VALUES (1, datetime('now'), 'initial schema: projects/snapshots/outputs/audit_log/app_settings (+deleted_at)');

INSERT OR IGNORE INTO app_settings(key, value_json, updated_at) VALUES
  ('snapshot.keep_recent', '20', datetime('now')),
  ('paths.root', '"./runtime"', datetime('now')),  -- 相对路径占位；实际根目录由 ADMIN_ROOT 环境变量注入
  ('ports.api', '9011', datetime('now')),
  ('ports.web', '9010', datetime('now')),
  ('queue.max_retries', '2', datetime('now')),
  ('gate.min_free_gb', '40', datetime('now'));
