"""平台配置：路径、端口、保留策略。来源 platform.json + 环境变量覆盖。

实测基线（2026-12-02）：
- 本地服务 Ollama:11434 / ComfyUI:8188 / TTS:8020 / LumenX:8000 / 微调台:8899 在跑
- :3000 / :8001 / :9010 / :9011 / :9012 空闲
- LumenX :8000 全端点 401（API key 鉴权），健康探测用 TCP connect_ex
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path("~/ai-video-factory").expanduser()


@dataclass
class Settings:
    root: Path = ROOT
    data_dir: Path = field(default_factory=lambda: ROOT / "admin-platform" / "backend")
    ui_port: int = 9010
    api_port: int = 9011
    comfy_url: str = "http://127.0.0.1:8188"
    llm_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3:14b"
    tts_url: str = "http://127.0.0.1:8020/synthesize"
    lumenx_port: int = 8000
    tuner_port: int = 8899
    web_port: int = 3000
    # 生产硬约束（C-01~C-11）
    max_video_concurrency: int = 1
    min_free_gb: float = 40.0          # 整片启动内存红线（C-01）
    min_free_gb_single: float = 12.0   # 单镜重跑内存阈值（实测 FastH3 峰值吃 ~15GB，FIX-06）
    min_disk_gb: float = 40.0          # 磁盘阈值（独立于内存，修复原误用 min_free_gb）
    max_retries: int = 2
    snapshot_keep_recent: int = 20
    valid_frame_buckets: tuple[int, ...] = (49, 73, 97, 121)
    fps: int = 24
    blackdetect_sec: float = 1.5
    black_pix_th: float = 0.10
    # 探测端点（实测 200；LumenX 用 TCP 探测，见 FIX-01）
    health_paths: dict[str, str] = field(default_factory=lambda: {
        "ollama": "/api/tags",
        "comfyui": "/system_stats",
        "tts": "/health",
        "tuner": "/",
        # "lumenx": TCP connect_ex(:8000) — 全端点 401
        # "web": TCP connect_ex(:3000)
    })
    audit_actions: tuple[str, ...] = field(default_factory=lambda: (
        "project.create", "project.delete", "script.generate", "snapshot.create",
        "snapshot.rollback", "snapshot.delete", "queue.start", "queue.pause",
        "shot.rerun", "shot.reset", "ops.purge", "service.stop", "output.archive",
        "backup.create", "backup.restore",
    ))

    @classmethod
    def load(cls, config_path: Path | None = None) -> "Settings":
        path = config_path or (ROOT / "admin-platform" / "config" / "platform.json")
        data: dict = {}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        s = cls()
        for key, value in data.items():
            if hasattr(s, key):
                setattr(s, key, value)
        # 环境变量覆盖（FR-SYS-01）
        s.ui_port = int(os.getenv("ADMIN_UI_PORT", s.ui_port))
        s.api_port = int(os.getenv("ADMIN_API_PORT", s.api_port))
        s.min_free_gb = float(os.getenv("ADMIN_MIN_FREE_GB", s.min_free_gb))
        s.min_free_gb_single = float(os.getenv("ADMIN_MIN_FREE_GB_SINGLE", s.min_free_gb_single))
        s.min_disk_gb = float(os.getenv("ADMIN_MIN_DISK_GB", s.min_disk_gb))
        # 路径隔离：冒烟测试/多实例可指向临时目录，避免污染生产数据
        if os.getenv("ADMIN_ROOT"):
            s.root = Path(os.environ["ADMIN_ROOT"]).expanduser()
        if os.getenv("ADMIN_DATA_DIR"):
            s.data_dir = Path(os.environ["ADMIN_DATA_DIR"]).expanduser()
        return s

    def project_dir(self, project_id: str) -> Path:
        return self.root / "projects" / project_id

    def db_path(self) -> Path:
        return self.data_dir / "platform.db"


def load_settings(config_path: Path | None = None) -> Settings:
    return Settings.load(config_path)
