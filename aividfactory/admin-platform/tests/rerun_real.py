"""真实镜头单镜重跑验证（选项 ②，2026-12-02）。

复用平台 RerunService.prepare + WorkerAdapter.start 拉起真实 night_worker，
调用真实 ComfyUI :8188 渲染 s02（science/h3_video/FastH3, 96 帧）。
所有产物写入隔离 trials/，不覆盖生产成片；主 state 位于 /tmp 隔离目录。
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import Settings
from backend.adapters.fs_guard import FsGuard
from backend.adapters.worker import WorkerAdapter
from backend.domain.rerun import RerunService

ROOT = Path("/tmp/aividfactory-rerun-real/root").resolve()
TRIALS = Path("/tmp/aividfactory-rerun-real/trials")
PID = "RR1"
SHOT = "s02"
LOG = Path("/tmp/aividfactory-rerun-real/worker.log")


async def main() -> None:
    settings = Settings(root=ROOT, data_dir=ROOT / "data")
    guard = FsGuard(settings)
    svc = RerunService(guard, settings)

    tmp_state, tmp_path, last = svc.prepare(PID, SHOT, trial=True)
    target = next(s for s in tmp_state["shots"] if s["id"] == SHOT)
    print(f"[PREPARE] temp_state={tmp_path}")
    print(f"[PREPARE] statuses={[(s['id'], s['status']) for s in tmp_state['shots']]}")
    print(f"[PREPARE] target frames={target.get('frames')} last_frame={last}")

    mapping = Path.home() / "ai-video-factory/workflows/workflow_mapping.json"
    worker = WorkerAdapter(settings)
    t0 = time.time()
    pid = await worker.start(PID, Path(tmp_path), mapping, TRIALS)
    print(f"[WORKER] pid={pid} started, streaming logs to {LOG}")

    lines = 0
    with LOG.open("w", encoding="utf-8") as log:
        while True:
            if not worker.is_running():
                break
            try:
                line = await asyncio.wait_for(worker.read_line(), timeout=240)
            except asyncio.TimeoutError:
                print("[WORKER] TIMEOUT 240s, stopping")
                await worker.stop()
                break
            if line is None:
                break
            log.write(line + "\n")
            log.flush()
            lines += 1
            if any(k in line for k in ("Shot", "queue", "报告", "failed", "Error", "⚠", "🔄", "===", "total_minutes")):
                print(f"[LOG] {line[:160]}")

    elapsed = time.time() - t0
    print(f"[WORKER] finished in {elapsed:.1f}s, log lines={lines}")

    merged = svc.finalize(PID, SHOT)
    result = next(s for s in merged["shots"] if s["id"] == SHOT)
    print(f"[RESULT] status={result.get('status')} elapsed={result.get('elapsed_sec')}s error={result.get('last_error')}")

    out = TRIALS / "clips" / f"{SHOT}.mp4"
    png = TRIALS / "frames" / f"{SHOT}_last.png"
    print(f"[OUTPUT] mp4={out.exists()} size={out.stat().st_size if out.exists() else 0}B")
    print(f"[OUTPUT] last_png={png.exists()} size={png.stat().st_size if png.exists() else 0}B")
    print(f"[OUTPUT] temp cleaned={not Path(tmp_path).exists()}")
    print("[DONE]")


if __name__ == "__main__":
    asyncio.run(main())
