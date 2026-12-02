"""单镜重跑（FR-CFG-03 / FR-QUE-04 / AC-08/14）。

核心技巧（实测 2026-12-02 PASS）：把非目标镜全部置 done，run_queue 会跳过它们，
只派发目标镜；从而复用现有 build_production_dispatcher / dispatch_shot，不重写渲染逻辑。
末帧接力：从目标镜之前最近一个 done 且 last_frame_png 存在的镜解析。
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from ..adapters.fs_guard import FsGuard
from ..config import Settings, load_settings


def build_rerun_state(full_state: dict, shot_id: str, trial: bool = False) -> dict:
    """构造只含目标镜 pending 的临时 state。"""
    tmp = copy.deepcopy(full_state)
    target = None
    for s in tmp["shots"]:
        if s["id"] == shot_id:
            target = s
            s["status"] = "pending"
            s.pop("last_error", None)
        else:
            s["status"] = "done"
    if target is None:
        raise KeyError(f"shot {shot_id} not found")
    tmp["__trial"] = trial
    tmp["__target_shot_id"] = shot_id
    return tmp


def resolve_last_frame(full_state: dict, shot_id: str) -> str | None:
    """BR-009：返回目标之前最近一个 done 且末帧文件存在的 PNG。"""
    shots = full_state["shots"]
    idx = next((i for i, s in enumerate(shots) if s["id"] == shot_id), None)
    if idx is None:
        return None
    target = shots[idx]
    if not target.get("chain_prev_frame"):
        return None
    for s in reversed(shots[:idx]):
        png = s.get("last_frame_png")
        if s.get("status") == "done" and png and Path(png).exists():
            return png
    return None


def merge_rerun_result(full_state: dict, rerun_state: dict, shot_id: str) -> dict:
    """只把目标镜的结果字段 merge 回主 state，其余镜原样保留（AC-14）。"""
    result = copy.deepcopy(full_state)
    src = next(s for s in rerun_state["shots"] if s["id"] == shot_id)
    dst = next(s for s in result["shots"] if s["id"] == shot_id)
    for field in ("status", "output", "last_frame_png", "elapsed_sec", "last_error", "frames", "tts_wav"):
        if field in src:
            dst[field] = src[field]
    return result


class RerunService:
    def __init__(self, guard: FsGuard, settings: Settings | None = None):
        self.guard = guard
        self.settings = settings or load_settings()

    def prepare(self, project_id: str, shot_id: str, trial: bool = False) -> tuple[dict, str, str | None]:
        """返回 (临时 state, 临时 state 文件路径, 接力末帧路径)。"""
        state_path = self.guard.resolve(f"projects/{project_id}/queue_state.json")
        full_state = __import__("json").loads(state_path.read_text(encoding="utf-8"))
        tmp_state = build_rerun_state(full_state, shot_id, trial)
        tmp_path = self.guard.atomic_write_json(
            f"projects/{project_id}/queue_state.rerun.{shot_id}.tmp.json", tmp_state)
        last_frame = resolve_last_frame(full_state, shot_id)
        return tmp_state, str(tmp_path), last_frame

    def finalize(self, project_id: str, shot_id: str) -> dict:
        """子进程完成后把目标镜结果 merge 回主 state 并清理临时文件。"""
        main_path = self.guard.resolve(f"projects/{project_id}/queue_state.json")
        tmp_path = self.guard.resolve(f"projects/{project_id}/queue_state.rerun.{shot_id}.tmp.json")
        full_state = __import__("json").loads(main_path.read_text(encoding="utf-8"))
        rerun_state = __import__("json").loads(tmp_path.read_text(encoding="utf-8"))
        merged = merge_rerun_result(full_state, rerun_state, shot_id)
        self.guard.atomic_write_json(f"projects/{project_id}/queue_state.json", merged)
        tmp_path.unlink(missing_ok=True)
        return merged
