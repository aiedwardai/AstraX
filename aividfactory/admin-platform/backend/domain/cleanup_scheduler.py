"""SnapshotCleanupScheduler：快照自动清理（A-06）。

后台守护线程按间隔（默认 1 小时）遍历所有未删项目，调用 SnapshotService.cleanup_old
清理超限快照；启动时可触发一次。被成片引用的快照永不删除（cleanup_old 保证）。
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from ..db import Database, utcnow
from .snapshot import SnapshotService


class CleanupScheduler:
    def __init__(self, db: Database, snapshots: SnapshotService,
                 interval_sec: int = 3600, run_on_start: bool = True):
        self.db = db
        self.snapshots = snapshots
        self.interval_sec = interval_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_run: str | None = None
        self._last_result: dict[str, Any] = {}
        if run_on_start:
            self.run_once()

    def run_once(self) -> dict[str, Any]:
        """立即清理一轮，返回每个项目删除的版本号。"""
        projects = self.db.query("SELECT id FROM projects WHERE deleted_at IS NULL")
        result: dict[str, Any] = {}
        for p in projects:
            try:
                removed = self.snapshots.cleanup_old(p["id"])
                if removed:
                    result[p["id"]] = removed
                    self.db.audit("snapshot.delete", "project", p["id"], "ok",
                                  {"versions": removed})
            except Exception as exc:
                result[p["id"]] = {"error": str(exc)}
        self._last_run = utcnow()
        self._last_result = result
        return result

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        def loop() -> None:
            while not self._stop.wait(self.interval_sec):
                try:
                    self.run_once()
                except Exception:
                    pass  # 守护线程不因单次失败退出
        self._thread = threading.Thread(target=loop, name="snapshot-cleanup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict[str, Any]:
        return {"interval_sec": self.interval_sec, "last_run": self._last_run,
                "last_result": self._last_result,
                "thread_alive": bool(self._thread and self._thread.is_alive())}
