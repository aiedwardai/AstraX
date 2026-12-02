"""FsGuard：路径白名单与只读权重保护（BR-023/024, NFR-06）。"""
from __future__ import annotations

from pathlib import Path

from ..config import Settings, load_settings


class ForbiddenPath(Exception):
    pass


class FsGuard:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self.root = self.settings.root.resolve()
        self.readonly_globs = ("h3-metal/MiniMax-H3/**", "**/*.weights")

    def resolve(self, user_path: str | Path, write: bool = False) -> Path:
        p = Path(user_path).expanduser()
        p = p if p.is_absolute() else self.root / p
        p = p.resolve()
        if not p.is_relative_to(self.root):
            raise ForbiddenPath(f"path outside whitelist: {p}")
        if write and any(p.match(g) for g in self.readonly_globs):
            raise ForbiddenPath(f"readonly path: {p}")
        return p

    def project_dir(self, project_id: str, write: bool = False) -> Path:
        return self.resolve(f"projects/{project_id}", write=write)

    def ensure_project_dirs(self, project_id: str) -> dict[str, Path]:
        base = self.project_dir(project_id, write=True)
        dirs = {
            "root": base,
            "trials": base / "trials",
            "clips": base / "clips",
            "frames": base / "frames",
            "audio": base / "audio",
            "snapshots": base / "snapshots",
        }
        for d in dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        return dirs

    def atomic_write_text(self, path: str | Path, content: str) -> Path:
        """C-10：.tmp 原子替换写入（复用 night_worker.save_state 模式）。"""
        target = self.resolve(path, write=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(target)
        return target

    def atomic_write_json(self, path: str | Path, obj: object) -> Path:
        return self.atomic_write_text(path, __import__("json").dumps(obj, indent=2, ensure_ascii=False))

    def has_residual_tmp(self, path: str | Path) -> bool:
        """AC-13：检测残留 .tmp 半写文件。"""
        target = self.resolve(path)
        return target.with_suffix(".tmp").exists()
