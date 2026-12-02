"""PreviewService：配置预览帧渲染与缓存（FR-CFG-01）。

策略（避免高频配置改动反复占 GPU）：
1. 按 content_hash(config) 命名缓存 PNG；命中直接返回。
2. 未命中：优先从项目已有成片/试渲染产物抽首帧（ffmpeg，零 GPU 成本）。
3. 无成片时可显式 render=True 走真实 ComfyUI 渲染最小档位（49 帧）后抽帧。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..adapters.fs_guard import FsGuard
from ..config import Settings, load_settings
from .snapshot import canonical_hash


class PreviewService:
    def __init__(self, guard: FsGuard, settings: Settings | None = None):
        self.guard = guard
        self.settings = settings or load_settings()

    def _cache_dir(self, project_id: str) -> Path:
        return self.guard.project_dir(project_id) / "preview"

    def get(self, project_id: str, config: dict[str, Any]) -> dict[str, Any]:
        key = canonical_hash(config)
        cache = self._cache_dir(project_id)
        png = cache / f"{key}.png"
        if png.exists():
            return {"cache_key": key, "cached": True, "preview_path": str(png),
                    "source": "cache"}
        # 未命中：从已有媒体抽帧
        src = self._find_source_media(project_id)
        if src:
            cache.mkdir(parents=True, exist_ok=True)
            try:
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src),
                                "-frames:v", "1", str(png)], check=True, timeout=30)
                return {"cache_key": key, "cached": False, "preview_path": str(png),
                        "source": "existing_media", "from": str(src.name)}
            except Exception as exc:
                return {"cache_key": key, "cached": False, "preview_path": None,
                        "source": "extract_failed", "error": str(exc)[:120]}
        return {"cache_key": key, "cached": False, "preview_path": None,
                "source": "no_media"}

    def _find_source_media(self, project_id: str) -> Path | None:
        base = self.guard.project_dir(project_id)
        candidates = [base / "trials" / "clips", base / "clips",
                      base / "out_batch" / "clips"]
        for d in candidates:
            if not d.exists():
                continue
            mp4s = sorted(d.glob("*.mp4"))
            if mp4s:
                return mp4s[0]
        return None

    def save_rendered(self, project_id: str, config: dict[str, Any], mp4: Path) -> dict[str, Any]:
        """真实渲染完成后调用：抽帧并写入缓存。"""
        key = canonical_hash(config)
        cache = self._cache_dir(project_id)
        cache.mkdir(parents=True, exist_ok=True)
        png = cache / f"{key}.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp4),
                        "-frames:v", "1", str(png)], check=True, timeout=30)
        return {"cache_key": key, "cached": True, "preview_path": str(png), "source": "rendered"}
