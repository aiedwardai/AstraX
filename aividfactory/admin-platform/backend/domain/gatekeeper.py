"""GateKeeper：启动前巡检（BR-020 / AC-16）与清场（FR-OPS-03）。

实测修正 FIX-01：LumenX :8000 全端点 401，健康探测改用 TCP connect_ex。
"""
from __future__ import annotations

import re
import socket
import subprocess
from dataclasses import dataclass

from ..adapters.base import ProbeResult
from ..adapters.comfy import ComfyAdapter
from ..adapters.llm import LLMAdapter
from ..config import Settings, load_settings


@dataclass
class Check:
    name: str
    status: str  # PASS | PARTIAL | FAIL
    detail: str


def tcp_probe(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        return s.connect_ex((host, port)) == 0


class GateKeeper:
    def __init__(self, settings: Settings | None = None,
                 llm: LLMAdapter | None = None, comfy: ComfyAdapter | None = None):
        self.settings = settings or load_settings()
        self.llm = llm or LLMAdapter(self.settings)
        self.comfy = comfy or ComfyAdapter(self.settings)

    def free_memory_gb(self) -> float:
        # 对齐项目验收口径：可用内存 = Pages free + Pages inactive（两者均可回收）。
        # vm_stat 数值形如 "459972." 需正则提取整数部分；page size 必须动态读取——
        # Apple Silicon 为 16384B，硬编码 4096 会把 26GB 低估成 6GB（FIX-05）。
        out = subprocess.check_output(["vm_stat"], text=True)
        pm = re.search(r"page size of (\d+) bytes", out)
        page_size = int(pm.group(1)) if pm else 4096
        ps = re.search(r"Pages free:\s*(\d+)", out)
        pi = re.search(r"Pages inactive:\s*(\d+)", out)
        free = int(ps.group(1)) if ps else 0
        inactive = int(pi.group(1)) if pi else 0
        return (free + inactive) * page_size / (1024 ** 3)

    def disk_free_gb(self) -> float:
        st = __import__("os").statvfs(str(self.settings.root))
        return st.f_bavail * st.f_frsize / (1024 ** 3)

    def health_checks(self) -> list[Check]:
        checks = []
        for name, probe, path in [
            ("ollama", self.llm.health, self.settings.health_paths["ollama"]),
            ("comfyui", self.comfy.health, self.settings.health_paths["comfyui"]),
        ]:
            r: ProbeResult = probe()
            checks.append(Check(name, "PASS" if r.ok else "FAIL", r.detail))
        # TTS / 微调台：HTTP 200（实测）
        for name, port, path in [
            ("tts", 8020, self.settings.health_paths["tts"]),
            ("tuner", self.settings.tuner_port, self.settings.health_paths["tuner"]),
        ]:
            ok = self._http_ok(port, path)
            checks.append(Check(name, "PASS" if ok else "FAIL", f"HTTP on :{port}{path}"))
        # LumenX / Web：TCP（FIX-01 401）
        for name, port in [("lumenx", self.settings.lumenx_port), ("web", self.settings.web_port)]:
            ok = tcp_probe(port)
            checks.append(Check(name, "PASS" if ok else "FAIL", f"TCP :{port}"))
        return checks

    def _http_ok(self, port: int, path: str) -> bool:
        import requests
        try:
            r = requests.get(f"http://127.0.0.1:{port}{path}", timeout=4)
            return r.status_code == 200
        except Exception:
            return False

    def preflight(self, single_shot: bool = False) -> tuple[bool, list[Check]]:
        """BR-020：5 服务健康 + 磁盘阈值 + 内存阈值。

        single_shot=True 时用单镜阈值（FIX-06）：整片启动需 40GB 红线，
        单镜重跑实测在 26GB 可用下即可跑通，12GB 是安全下限。
        磁盘阈值独立为 min_disk_gb（修复原误用内存阈值）。
        """
        checks = self.health_checks()
        if single_shot:
            # 单镜渲染只依赖 ComfyUI（FIX-07）：Web/LumenX/微调台空闲不应阻塞重跑。
            checks = [c for c in checks if c.name == "comfyui"]
        disk = self.disk_free_gb()
        checks.append(Check("disk", "PASS" if disk >= self.settings.min_disk_gb else "FAIL",
                            f"free={disk:.1f}GB (min {self.settings.min_disk_gb})"))
        mem = self.free_memory_gb()
        threshold = self.settings.min_free_gb_single if single_shot else self.settings.min_free_gb
        checks.append(Check("memory", "PASS" if mem >= threshold else "PARTIAL",
                            f"free={mem:.1f}GB (min {threshold} {'single' if single_shot else 'full'})"))
        overall = all(c.status == "PASS" for c in checks)
        return overall, checks

    def purge(self, target: str = "all") -> dict:
        """FR-OPS-03 / AC-20：清场并校验。"""
        steps = []
        if target in ("llm", "all"):
            r = self.llm.unload()
            steps.append({"name": "llm_unload", "ok": r.ok, "detail": r.detail})
        if target in ("comfy", "all"):
            ok = self.comfy.free()
            steps.append({"name": "comfy_free", "ok": ok, "detail": ""})
        mem_after = self.free_memory_gb()
        passed = all(s["ok"] for s in steps) and mem_after >= self.settings.min_free_gb
        return {"pass": passed, "steps": steps, "mem_after_gb": round(mem_after, 2)}
