"""BackupService：整库 + 项目配置备份/恢复（FR-SYS-03）。

备份内容：
- platform.db（用 sqlite3.backup() 在线一致性快照，含 WAL）
- projects/<id>/{episode.json, queue_state.json, queue_state.*.bak.json}
- 快照配置 snapshots/*.json

恢复：先备份当前状态为 pre_restore_<ts>，再用备份覆盖；危险操作需 CONFIRM token。
"""
from __future__ import annotations

import shutil
import sqlite3
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters.fs_guard import FsGuard
from ..config import Settings, load_settings
from ..db import Database


class BackupService:
    def __init__(self, settings: Settings | None = None, db: Database | None = None,
                 guard: FsGuard | None = None):
        self.settings = settings or load_settings()
        self.db = db or Database(self.settings)
        self.guard = guard or FsGuard(self.settings)
        self.backup_root = self.settings.data_dir / "backups"

    def _ts(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def list(self) -> list[dict[str, Any]]:
        if not self.backup_root.exists():
            return []
        out = []
        for d in sorted(self.backup_root.iterdir(), reverse=True):
            if not d.is_dir() or not (d / "manifest.json").exists():
                continue
            import json
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
            out.append({"id": d.name, **m, "size_mb": round(
                sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) / 1024 ** 2, 2)})
        return out

    def create(self, note: str = "") -> dict[str, Any]:
        import uuid
        ts = self._ts()
        bid = f"backup_{ts}_{uuid.uuid4().hex[:6]}"  # 秒级时间戳+随机后缀，防同秒冲突
        dest = self.backup_root / bid
        dest.mkdir(parents=True, exist_ok=False)
        # 1. SQLite 在线一致性快照
        src = sqlite3.connect(str(self.db.path))
        dst = sqlite3.connect(str(dest / "platform.db"))
        try:
            src.backup(dst)
        finally:
            src.close(); dst.close()
        # 2. 项目配置与快照配置（只拷 json，不拷大体积媒体）
        copied = 0
        root = self.settings.root
        projects = root / "projects"
        if projects.exists():
            for proj in projects.iterdir():
                if not proj.is_dir():
                    continue
                for pattern in ("episode.json", "queue_state.json", "queue_state.bak.*.json"):
                    for f in proj.glob(pattern):
                        rel = f.relative_to(root)
                        target = dest / "tree" / rel
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, target)
                        copied += 1
        # 3. manifest
        import json
        manifest = {"id": bid, "created_at": datetime.now(timezone.utc).isoformat(),
                    "note": note, "schema_version": 1,
                    "db": "platform.db", "config_files": copied}
        (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
        return {"id": bid, "created_at": manifest["created_at"], "config_files": copied}

    def _verify(self, bid: str) -> Path:
        d = self.backup_root / bid
        if not (d / "platform.db").exists() or not (d / "manifest.json").exists():
            raise ValueError("E_BACKUP_INVALID: missing db or manifest")
        conn = sqlite3.connect(str(d / "platform.db"))
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
        if ok != "ok":
            raise ValueError(f"E_BACKUP_CORRUPT: {ok}")
        return d

    def restore(self, bid: str, confirm_token: str) -> dict[str, Any]:
        if confirm_token != "CONFIRM":
            raise ValueError("E_CONFIRM_REQUIRED")
        d = self._verify(bid)
        # 恢复前先自备份当前状态
        current = self.create(note=f"pre_restore_{bid}")
        # 1. 恢复 DB（先移除 WAL/SHM，避免旧日志污染）
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.db.path) + suffix)
            p.unlink(missing_ok=True)
        shutil.copy2(d / "platform.db", self.db.path)
        # 2. 恢复项目配置（覆盖同名文件）
        tree = d / "tree"
        restored = 0
        if tree.exists():
            for f in tree.rglob("*.json"):
                rel = f.relative_to(tree)
                target = self.settings.root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                restored += 1
        return {"restored_from": bid, "pre_restore_backup": current["id"],
                "config_files": restored, "note": "重启后端以加载新 DB 连接"}
