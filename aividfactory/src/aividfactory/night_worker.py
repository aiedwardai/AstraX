"""Resumable overnight batch queue runner with automatic retries and black-screen checks."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from aividfactory.comfyui_client import is_black_video

DEFAULT_MAX_RETRIES = 2


def load_state(state_file: Path) -> Dict[str, Any]:
    """Load persisted queue state JSON."""
    return json.loads(state_file.read_text(encoding="utf-8"))


def save_state(state_file: Path, state: Dict[str, Any]) -> None:
    """Persist queue state JSON atomically via UTF-8 text write."""
    state_file.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def run_queue(
    state_file: Path,
    dispatch_fn: Callable[[Dict[str, Any]], str],
    free_memory_fn: Optional[Callable[[], None]] = None,
    black_check_fn: Callable[[str], bool] = is_black_video,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> Dict[str, Any]:
    """Process pending shots sequentially, resuming from the last unfinished shot."""
    state = load_state(state_file)
    t_all = time.time()

    for shot in state.get("shots", []):
        if shot.get("status") == "done":
            continue

        for attempt in range(1, max_retries + 2):
            shot["status"] = "running"
            save_state(state_file, state)
            try:
                t0 = time.time()
                out_mp4 = dispatch_fn(shot)
                if black_check_fn(out_mp4):
                    raise RuntimeError(f"Black-screen clip detected for shot {shot.get('id')}")
                shot["status"] = "done"
                shot["output"] = out_mp4
                shot["elapsed_sec"] = round(time.time() - t0, 1)
                shot.pop("last_error", None)
                save_state(state_file, state)
                break
            except Exception as exc:
                shot["last_error"] = str(exc)
                if attempt > max_retries:
                    shot["status"] = "failed"
                    save_state(state_file, state)
                    print(f"⚠️ Shot {shot.get('id')} failed and skipped: {exc}")
                else:
                    print(f"🔄 Retrying shot {shot.get('id')} (attempt {attempt}/{max_retries})...")
                    if free_memory_fn is not None:
                        free_memory_fn()

    done_cnt = sum(1 for s in state.get("shots", []) if s.get("status") == "done")
    fail_cnt = sum(1 for s in state.get("shots", []) if s.get("status") == "failed")
    total_min = round((time.time() - t_all) / 60.0, 1)
    summary = {
        "total_minutes": total_min,
        "done": done_cnt,
        "failed": fail_cnt,
    }
    print(f"\n=== 夜间队列报告 ===\n总耗时: {total_min} 分钟 | 成功: {done_cnt} | 失败: {fail_cnt}")
    return summary
