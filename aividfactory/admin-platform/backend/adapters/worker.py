"""WorkerAdapter：night_worker.py 子进程管理 + 互斥锁 + SIGSTOP 暂停。

实测 2026-12-02：SIGSTOP/SIGCONT 对 caffeinate 包裹的进程树有效（FIX-02），
本模块据此实现 pause/resume，不改 night_worker.py 源码。
"""
from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

from ..config import Settings, load_settings


class WorkerBusy(Exception):
    """E_QUEUE_BUSY：已有 worker 运行（C-02）。"""


class WorkerAdapter:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self._lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._paused = False

    def is_running(self) -> bool:
        if self._proc is None:
            return False
        return self._proc.returncode is None

    async def start(self, project_id: str, state_file: Path, mapping: Path,
                    output_dir: Path, tts_url: str | None = None) -> int:
        if self.is_running():
            raise WorkerBusy("worker already running")
        async with self._lock:
            src = Path(__file__).resolve().parents[3] / "src"
            env = dict(os.environ)
            env["PYTHONPATH"] = str(src) + os.pathsep + env.get("PYTHONPATH", "")
            cmd = [
                "caffeinate", "-i", "-m", "python3", "-m", "aividfactory.night_worker",
                "--state", str(state_file),
                "--mapping", str(mapping),
                "--comfy-url", self.settings.comfy_url,
                "--output-dir", str(output_dir),
                "--max-retries", str(self.settings.max_retries),
            ]
            if tts_url:
                cmd.extend(["--tts-url", tts_url])
            self._proc = await asyncio.create_subprocess_exec(
                *cmd, env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            self._paused = False
            return self._proc.pid

    async def pause(self) -> bool:
        """FIX-02：SIGSTOP 冻结 caffeinate 进程树。"""
        if not self.is_running() or self._paused:
            return False
        self._proc.send_signal(signal.SIGSTOP)
        self._paused = True
        return True

    async def resume(self) -> bool:
        if not self.is_running() or not self._paused:
            return False
        self._proc.send_signal(signal.SIGCONT)
        self._paused = False
        return True

    async def stop(self, timeout: float = 10.0) -> bool:
        if not self.is_running():
            return False
        if self._paused:
            await self.resume()
        self._proc.terminate()
        try:
            await asyncio.wait_for(self._proc.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            self._proc.kill()
            await self._proc.wait()
            return False

    async def read_line(self) -> str | None:
        if self._proc is None or self._proc.stdout is None:
            return None
        line = await self._proc.stdout.readline()
        return line.decode("utf-8", errors="replace").strip() if line else None
