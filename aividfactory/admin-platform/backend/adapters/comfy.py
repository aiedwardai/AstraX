"""ComfyAdapter：直接复用 src/aividfactory/comfyui_client.py，不重写推理逻辑。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import requests

from ..config import Settings, load_settings
from .base import AdapterError, ProbeResult

# 复用现有源码（PYTHONPATH 指向仓库 src/）
_SRC = Path(__file__).resolve().parents[3] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from aividfactory.comfyui_client import (  # noqa: E402
    comfy_free_memory,
    download_history_media,
    extract_last_frame,
    is_black_video,
    submit_and_wait,
    upload_image_to_comfy,
    build_fasth3_payload,
    build_ref2va_payload,
)


class ComfyAdapter:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self.url = self.settings.comfy_url

    def health(self) -> ProbeResult:
        try:
            r = requests.get(f"{self.url}/system_stats", timeout=4)
            return ProbeResult(r.status_code == 200, f"HTTP {r.status_code}")
        except Exception as e:
            return ProbeResult(False, f"{type(e).__name__}: {e}")

    def free(self, settle_seconds: float = 3.0) -> bool:
        """BR-003 / FR-OPS-03：POST /free 清场。"""
        try:
            comfy_free_memory(self.url, settle_seconds=settle_seconds)
            return True
        except Exception:
            return False

    def is_black(self, mp4: str) -> bool:
        return is_black_video(mp4, threshold_sec=self.settings.blackdetect_sec,
                              pix_th=self.settings.black_pix_th)

    def extract_last_frame(self, mp4: str, out_png: str) -> str:
        return extract_last_frame(mp4, out_png)

    def build_payload(self, shot: dict, route: Any, frames: int, seed: int,
                      ref_image_names: list[str], fps: int) -> dict:
        """复用现有 payload 构造，按 workflow_key 分流。"""
        from aividfactory.mold_router import resolve_shot_route
        r = route or resolve_shot_route(shot.get("mold", "kids"), shot.get("render_type", "h3_ref2va"))
        if r.workflow_key == "video_ref2va":
            return build_ref2va_payload(
                self._load_workflow(r.workflow_key),
                self._node_map(r.workflow_key),
                prompt=shot.get("prompt", ""),
                ref_image_names=ref_image_names,
                frames=frames, seed=seed, fps=fps,
            )
        return build_fasth3_payload(
            self._load_workflow(r.workflow_key), self._node_map(r.workflow_key),
            prompt=shot.get("prompt", ""), frames=frames, seed=seed, fps=fps,
        )

    def _load_workflow(self, workflow_key: str) -> dict:
        import json
        mapping = json.loads((self.settings.root / "config" / "workflow_mapping.json").read_text(encoding="utf-8"))
        return json.loads(Path(mapping[workflow_key]).read_text(encoding="utf-8"))

    def _node_map(self, workflow_key: str) -> dict:
        import json
        mapping = json.loads((self.settings.root / "config" / "workflow_mapping.json").read_text(encoding="utf-8"))
        return mapping.get("node_map", {}).get(workflow_key, {"prompt_node_id": "10"})

    def submit_wait(self, payload: dict) -> Any:
        return submit_and_wait(self.url, payload)

    def download(self, history: Any, out_mp4: str) -> str:
        return download_history_media(self.url, history, out_mp4)

    def upload_image(self, local_path: str) -> str:
        return upload_image_to_comfy(self.url, local_path)
