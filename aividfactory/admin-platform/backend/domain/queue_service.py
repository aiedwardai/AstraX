"""QueueService：队列状态读写、进度聚合、暂停/恢复（FR-QUE）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..adapters.fs_guard import FsGuard
from ..adapters.worker import WorkerAdapter, WorkerBusy
from ..config import Settings, load_settings


class QueueService:
    def __init__(self, guard: FsGuard, worker: WorkerAdapter, settings: Settings | None = None):
        self.guard = guard
        self.worker = worker
        self.settings = settings or load_settings()

    def state_path(self, project_id: str) -> Path:
        return self.guard.resolve(f"projects/{project_id}/queue_state.json")

    def read_state(self, project_id: str) -> dict:
        return json.loads(self.state_path(project_id).read_text(encoding="utf-8"))

    def write_state(self, project_id: str, state: dict) -> None:
        self.guard.atomic_write_json(f"projects/{project_id}/queue_state.json", state)

    def view(self, project_id: str) -> dict:
        state = self.read_state(project_id)
        shots = state.get("shots", [])
        summary = {
            "total": len(shots),
            "done": sum(1 for s in shots if s.get("status") == "done"),
            "failed": sum(1 for s in shots if s.get("status") == "failed"),
            "elapsed_min": round(sum(s.get("elapsed_sec", 0) or 0 for s in shots) / 60, 1),
        }
        status = "running" if self.worker.is_running() else "idle"
        return {
            "status": status,
            "concurrency_locked": True,
            "shots": shots,
            "state_mtime": datetime.fromtimestamp(
                self.state_path(project_id).stat().st_mtime, tz=timezone.utc).isoformat(),
            "state_atomic_ok": not self.guard.has_residual_tmp(
                f"projects/{project_id}/queue_state.json"),
            "summary": summary,
        }

    async def start(self, project_id: str, preflight_ok: bool) -> dict:
        if not preflight_ok:
            raise ValueError("E_GATE_PREFLIGHT_FAILED")
        if self.worker.is_running():
            raise WorkerBusy("worker already running")
        mapping = self.guard.resolve("config/workflow_mapping.json")
        state = self.state_path(project_id)
        base = self.guard.project_dir(project_id)
        pid = await self.worker.start(project_id, state, mapping, base, self.settings.tts_url)
        self.guard.db.audit("queue.start", "project", project_id, "ok", {"pid": pid}) if hasattr(self.guard, "db") else None
        return {"pid": pid, "status": "running"}

    async def pause(self, project_id: str, action: str) -> dict:
        ok = await (self.worker.pause() if action == "pause" else self.worker.resume())
        return {"status": "paused" if action == "pause" and ok else ("running" if ok else "idle")}

    def reset_failed(self, project_id: str, shot_id: str, confirm_token: str) -> dict:
        """BR-025：重置前先备份 queue_state.json。"""
        state = self.read_state(project_id)
        shot = next(s for s in state["shots"] if s["id"] == shot_id)
        if shot.get("status") != "failed":
            raise ValueError("shot is not failed")
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        backup = self.guard.atomic_write_json(
            f"projects/{project_id}/queue_state.bak.{ts}.json", state)
        shot["status"] = "pending"
        shot.pop("last_error", None)
        self.write_state(project_id, state)
        return {"backup_path": str(backup)}
