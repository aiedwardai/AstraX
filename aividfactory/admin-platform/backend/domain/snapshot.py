"""不可变快照服务（BR-012~015, A-06）。快照文件一次写入只读，历史不删。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters.fs_guard import FsGuard
from ..db import Database, utcnow


def canonical_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def flatten(obj: Any, prefix: str = "", ignore: set[str] | None = None) -> dict[str, Any]:
    """递归展开为点号键，用于字段级 diff。"""
    ignore = ignore or set()
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ignore:
                continue
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, (dict, list)):
                out.update(flatten(v, key, ignore))
            else:
                out[key] = v
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            key = f"{prefix}.{i}"
            if isinstance(v, (dict, list)):
                out.update(flatten(v, key, ignore))
            else:
                out[key] = v
    else:
        out[prefix] = obj
    return out


def diff_snapshots(v1: dict, v2: dict) -> list[dict[str, Any]]:
    """字段级 diff（FR-CFG-05 / AC-10）。"""
    a = flatten(v1, ignore={"created_at", "version", "id"})
    b = flatten(v2, ignore={"created_at", "version", "id"})
    changes = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            changes.append({"field": k, "old": a.get(k), "new": b.get(k)})
    return changes


class SnapshotService:
    def __init__(self, db: Database, guard: FsGuard):
        self.db = db
        self.guard = guard

    def save(self, project_id: str, config: dict, note: str = "") -> dict:
        row = self.db.query_one(
            "SELECT COALESCE(MAX(version),0) as v FROM snapshots WHERE project_id=?", (project_id,))
        version = int(row["v"]) + 1
        sid = f"snap_{project_id}_{version:03d}"
        h = canonical_hash(config)
        path = f"projects/{project_id}/snapshots/v{version:03d}.json"
        self.guard.atomic_write_json(path, {**config, "_snapshot_id": sid, "_version": version})
        # 设为只读（不可变，BR-012）
        target = self.guard.resolve(path, write=True)
        target.chmod(0o444)
        self.db.execute(
            "INSERT INTO snapshots(id,project_id,version,note,config_path,content_hash,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (sid, project_id, version, note, str(target), h, utcnow()),
        )
        self.db.audit("snapshot.create", "snapshot", sid, "ok", {"version": version})
        return {"id": sid, "version": version, "content_hash": h}

    def get(self, project_id: str, version: int) -> dict:
        row = self.db.query_one(
            "SELECT * FROM snapshots WHERE project_id=? AND version=?", (project_id, version))
        if not row:
            raise KeyError(f"snapshot v{version} not found")
        return dict(row)

    def diff(self, project_id: str, v1: int, v2: int) -> list[dict]:
        def load(v: int) -> dict:
            return json.loads(self.guard.resolve(self.get(project_id, v)["config_path"]).read_text(encoding="utf-8"))
        return diff_snapshots(load(v1), load(v2))

    def rollback(self, project_id: str, version: int, confirm_token: str) -> dict:
        """只切 current_snapshot_id 指针（BR-014）。"""
        snap = self.get(project_id, version)
        self.db.execute("UPDATE projects SET current_snapshot_id=?,updated_at=? WHERE id=?",
                        (snap["id"], utcnow(), project_id))
        self.db.audit("snapshot.rollback", "project", project_id, "ok",
                      {"version": version}, confirm_token)
        return {"current_snapshot_id": snap["id"], "version": version}

    def mark_referenced(self, snapshot_id: str) -> None:
        self.db.execute("UPDATE snapshots SET referenced_by_output=1 WHERE id=?", (snapshot_id,))

    def cleanup_old(self, project_id: str) -> list[int]:
        """A-06：保留最近 20 版；被成片引用的永不删。"""
        rows = self.db.query(
            "SELECT id,version,config_path FROM snapshots WHERE project_id=? AND referenced_by_output=0 "
            "ORDER BY version DESC", (project_id,))
        keep = int(self.db.get_setting("snapshot.keep_recent", 20))
        removed = []
        for r in rows[keep:]:
            self.db.execute("DELETE FROM snapshots WHERE id=?", (r["id"],))
            # 修复：原实现 SQL 未查 config_path，导致快照 JSON 文件永不删除、磁盘持续累积。
            p = Path(r["config_path"] or "") if "config_path" in r.keys() else Path("")
            if p and p.exists() and p.is_relative_to(self.guard.root):
                p.chmod(0o644)
                p.unlink()
            removed.append(r["version"])
        return removed
