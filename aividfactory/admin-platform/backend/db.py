"""SQLite 连接管理、schema 初始化与事务封装。

实测 2026-12-02：WAL / foreign_keys=ON / RESTRICT / UNIQUE / CHECK / CASCADE 全部通过。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import Settings, load_settings

SCHEMA_VERSION = 1
_local = threading.local()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


class Database:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self.path = self.settings.db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
        conn = self.connect()
        try:
            conn.executescript(schema)
            version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
            if version is None or version > SCHEMA_VERSION:
                raise RuntimeError(f"unsupported schema version: {version}")
        finally:
            conn.close()

    def connect(self) -> sqlite3.Connection:
        return connect(self.path)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        conn = self.connect()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def query_one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        conn = self.connect()
        try:
            return conn.execute(sql, params).fetchone()
        finally:
            conn.close()

    def execute(self, sql: str, params: tuple = ()) -> int:
        conn = self.connect()
        try:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()

    # ---- 审计日志（NFR-07） ----
    def audit(self, action: str, target_type: str, target_id: str | None,
              result: str, detail: dict | None = None, confirm_token: str | None = None) -> None:
        if action not in self.settings.audit_actions:
            raise ValueError(f"unknown audit action: {action}")
        self.execute(
            "INSERT INTO audit_log(ts,actor,action,target_type,target_id,result,detail_json,confirm_token) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (utcnow(), "admin", action, target_type, target_id, result,
             json.dumps(detail or {}, ensure_ascii=False), confirm_token),
        )

    # ---- 设置 ----
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.query_one("SELECT value_json FROM app_settings WHERE key=?", (key,))
        return json.loads(row["value_json"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO app_settings(key,value_json,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (key, json.dumps(value, ensure_ascii=False), utcnow()),
        )
