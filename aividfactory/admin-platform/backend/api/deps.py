"""API 依赖注入：全局单例与错误包装。"""
from __future__ import annotations

import uuid

from ..adapters.comfy import ComfyAdapter
from ..adapters.fs_guard import FsGuard
from ..adapters.llm import LLMAdapter
from ..adapters.worker import WorkerAdapter
from ..config import Settings, load_settings
from ..db import Database
from ..domain.backup import BackupService
from ..domain.cleanup_scheduler import CleanupScheduler
from ..domain.events import bus
from ..domain.gatekeeper import GateKeeper
from ..domain.preview import PreviewService
from ..domain.rerun_runner import RerunCoordinator
from ..domain.snapshot import SnapshotService

_settings = load_settings()
_db = Database(_settings)
_guard = FsGuard(_settings)
_guard.db = _db  # QueueService 审计用
_llm = LLMAdapter(_settings)
_comfy = ComfyAdapter(_settings)
_worker = WorkerAdapter(_settings)
_rerun = RerunCoordinator(_guard, _worker, bus, _settings, GateKeeper(_settings, _llm, _comfy))
_backup = BackupService(_settings, _db, _guard)
_cleanup = CleanupScheduler(_db, SnapshotService(_db, _guard), run_on_start=True)
_preview = PreviewService(_guard, _settings)


def settings() -> Settings:
    return _settings


def db() -> Database:
    return _db


def guard() -> FsGuard:
    return _guard


def llm() -> LLMAdapter:
    return _llm


def comfy() -> ComfyAdapter:
    return _comfy


def worker() -> WorkerAdapter:
    return _worker


def rerun_runner() -> RerunCoordinator:
    return _rerun


def backup() -> BackupService:
    return _backup


def cleanup() -> CleanupScheduler:
    return _cleanup


def preview() -> PreviewService:
    return _preview


def events():
    return bus


def request_id() -> str:
    return str(uuid.uuid4())


def ok(data, rid: str | None = None):
    from ..models import ApiResponse
    return ApiResponse(ok=True, data=data, request_id=rid or request_id())


def fail(code: str, message: str, detail: dict | None = None, rid: str | None = None):
    from ..models import ApiResponse, ErrorBody
    return ApiResponse(ok=False, error=ErrorBody(code=code, message=message, detail=detail or {}),
                       request_id=rid or request_id())
