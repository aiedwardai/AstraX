"""RerunCoordinator：一键单镜重跑的后台编排（FR-CFG-03 / FR-QUE-04）。

把 prepare → 单镜门禁 → ComfyUI 清场 → worker 拉起 → 日志流 → finalize 回填
串成一个 asyncio 后台任务，通过 EventBus 推送进度，前端「重跑」按钮可一键执行。

并发安全（TS-05）：整个流程持一把 asyncio.Lock，与主队列共享 WorkerAdapter
的 is_running 检查，保证任一时刻只有一个 worker 写 queue_state.json。
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters.fs_guard import FsGuard
from ..adapters.worker import WorkerAdapter, WorkerBusy
from ..config import Settings, load_settings
from .events import EventBus
from .gatekeeper import GateKeeper
from .rerun import RerunService


@dataclass
class RerunTask:
    task_id: str
    project_id: str
    shot_id: str
    trial: bool
    status: str = "queued"          # queued/running/done/failed
    pid: int | None = None
    elapsed_sec: float | None = None
    error: str | None = None
    log_tail: list[str] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    finished_at: str | None = None

    def view(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id, "project_id": self.project_id, "shot_id": self.shot_id,
            "trial": self.trial, "status": self.status, "pid": self.pid,
            "elapsed_sec": self.elapsed_sec, "error": self.error,
            "log_tail": self.log_tail[-20:], "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


class RerunCoordinator:
    def __init__(self, guard: FsGuard, worker: WorkerAdapter, bus: EventBus,
                 settings: Settings | None = None, gatekeeper: GateKeeper | None = None):
        self.guard = guard
        self.worker = worker
        self.bus = bus
        self.settings = settings or load_settings()
        self.gatekeeper = gatekeeper or GateKeeper(self.settings)
        self.svc = RerunService(guard, self.settings)
        self._tasks: dict[str, RerunTask] = {}
        self._lock = asyncio.Lock()

    def get(self, task_id: str) -> RerunTask | None:
        return self._tasks.get(task_id)

    def list_tasks(self, project_id: str | None = None) -> list[dict[str, Any]]:
        tasks = [t for t in self._tasks.values()
                 if project_id is None or t.project_id == project_id]
        return [t.view() for t in sorted(tasks, key=lambda x: x.started_at, reverse=True)]

    def _publish(self, event_type: str, task: RerunTask, **extra: Any) -> None:
        self.bus.publish(event_type, {"task_id": task.task_id, "project_id": task.project_id,
                                      "shot_id": task.shot_id, "status": task.status, **extra},
                         task.project_id)

    async def submit(self, project_id: str, shot_id: str, trial: bool = False) -> RerunTask:
        """提交重跑任务，立即返回（后台执行）。并发冲突抛 WorkerBusy。"""
        if self._lock.locked() or self.worker.is_running():
            raise WorkerBusy("worker already running or rerun in progress")
        task = RerunTask(task_id=str(uuid.uuid4()), project_id=project_id,
                         shot_id=shot_id, trial=trial)
        self._tasks[task.task_id] = task
        asyncio.create_task(self._run(task))
        return task

    async def _run(self, task: RerunTask) -> None:
        async with self._lock:
            task.status = "running"
            self._publish("rerun.started", task)
            try:
                # 1. 单镜门禁（低阈值）+ 清场
                ok, checks = self.gatekeeper.preflight(single_shot=True)
                if not ok:
                    blocked = [f"{c.name}:{c.detail}" for c in checks if c.status != "PASS"]
                    raise RuntimeError("E_GATE_SINGLE_FAILED: " + "; ".join(blocked))
                self.gatekeeper.purge("comfy")  # 单镜前释放 ComfyUI 显存

                # 2. 构造临时 state（只目标镜 pending）
                _, tmp_path, last = self.svc.prepare(task.project_id, task.shot_id, task.trial)
                task.log_tail.append(f"temp_state={Path(tmp_path).name} from_last_frame={bool(last)}")

                # 3. 拉起真实 worker（output_dir 隔离到 trials/ 或项目根）
                base = self.guard.project_dir(task.project_id)
                output_dir = base / "trials" if task.trial else base
                output_dir.mkdir(parents=True, exist_ok=True)
                mapping = self.guard.resolve("config/workflow_mapping.json")
                if not mapping.exists():
                    mapping = Path.home() / "ai-video-factory/workflows/workflow_mapping.json"
                task.pid = await self.worker.start(task.project_id, Path(tmp_path), mapping, output_dir)
                self._publish("rerun.progress", task, message="worker started", pid=task.pid)

                # 4. 流式读日志 + SSE 进度（带超时保护，worker 结束即退出）
                while self.worker.is_running():
                    try:
                        line = await asyncio.wait_for(self.worker.read_line(), timeout=5)
                    except asyncio.TimeoutError:
                        continue  # worker 仍活着但暂无输出，继续等
                    if line is None:
                        break
                    if line.strip():
                        task.log_tail.append(line.strip())
                        if any(k in line for k in ("Shot", "报告", "failed", "Error", "⚠", "🔄")):
                            self._publish("rerun.progress", task, message=line.strip()[:200])

                # 5. 回填主 state + 清理临时文件
                merged = self.svc.finalize(task.project_id, task.shot_id)
                result = next(s for s in merged["shots"] if s["id"] == task.shot_id)
                task.elapsed_sec = result.get("elapsed_sec")
                if result.get("status") != "done" or result.get("last_error"):
                    raise RuntimeError(result.get("last_error") or "shot not done")
                task.status = "done"
                self._publish("rerun.completed", task, output=result.get("output"),
                              elapsed_sec=task.elapsed_sec)
            except Exception as exc:
                task.status = "failed"
                task.error = str(exc)
                self._publish("rerun.failed", task, error=task.error)
            finally:
                task.finished_at = datetime.now(timezone.utc).isoformat()
