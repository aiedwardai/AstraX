"""Pydantic 模型：镜像现有 episode.json / queue_state.json 结构（不改结构 NFR-08）。

实测 2026-12-02 关键事实：
- episode.json 的 characters 是 list，queue_state.json 的 characters 是 dict（id 为键）——两个模型不可混用
- MOLD_ROUTES 恰 4 组合，帧档位 ∈ [49,73,97,121]
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MOLDS = ("science", "drama", "kids")
RENDER_TYPES = ("motion_graphic", "h3_video", "h3_ref2va")
VALID_FRAME_BUCKETS = (49, 73, 97, 121)
# 实测 MOLD_ROUTES 的 4 个合法组合
VALID_ROUTES: dict[str, tuple[str, ...]] = {
    "science": ("motion_graphic", "h3_video"),
    "drama": ("h3_ref2va",),
    "kids": ("h3_ref2va",),
}
SHOT_STATUSES = ("pending", "running", "done", "failed")
ID_RE = re.compile(r"^[a-z0-9_]+$")
SHOT_ID_RE = re.compile(r"^shot_\d+$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- episode.json 镜像 ----------
class Character(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    voice_id: str = "Vivian"
    ref_images: list[str] = Field(default_factory=list)


class ShotSpec(StrictModel):
    id: str = Field(pattern=r"^shot_\d+$")
    render_type: Literal["motion_graphic", "h3_video", "h3_ref2va"]
    character_ids: list[str] = Field(default_factory=list)
    prompt: str = Field(min_length=1)
    dialogue: str = ""
    seed: int = 42
    chain_prev_frame: bool = False
    composition: str = "ScienceCard"
    props: dict[str, Any] = Field(default_factory=dict)


class EpisodeSpec(StrictModel):
    episode_id: str = Field(pattern=r"^[a-z0-9_]+$")
    mold: Literal["science", "drama", "kids"]
    fps: int = 24
    resolution: str = "1920x1080"
    characters: list[Character] = Field(default_factory=list)   # list（不是 dict）
    shots: list[ShotSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def check_mold_route(self) -> "EpisodeSpec":
        allowed = VALID_ROUTES[self.mold]
        ids = {c.id for c in self.characters}
        for shot in self.shots:
            if shot.render_type not in allowed:
                raise ValueError(
                    f"mold/render_type mismatch: {self.mold}/{shot.render_type}; allowed={allowed}"
                )
            if shot.character_ids:
                missing = [cid for cid in shot.character_ids if cid not in ids]
                if missing:
                    raise ValueError(f"shot {shot.id} references unknown characters: {missing}")
        if self.mold == "science" and self.characters:
            raise ValueError("science mold must not have characters (BR-016)")
        return self


# ---------- queue_state.json 镜像 ----------
class ShotState(ShotSpec):
    status: Literal["pending", "running", "done", "failed"] = "pending"
    output: str | None = None
    last_frame_png: str | None = None
    elapsed_sec: float | None = None
    last_error: str | None = None
    tts_wav: str | None = None
    frames: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_frames(self) -> "ShotState":
        if self.frames is not None and self.frames not in VALID_FRAME_BUCKETS:
            raise ValueError(f"frames must be in {VALID_FRAME_BUCKETS}, got {self.frames}")
        return self


class QueueState(StrictModel):
    episode_id: str
    mold: Literal["science", "drama", "kids"]
    fps: int = 24
    characters: dict[str, Character] = Field(default_factory=dict)  # dict（不是 list）
    shots: list[ShotState] = Field(default_factory=list)

    @classmethod
    def from_episode(cls, ep: EpisodeSpec) -> "QueueState":
        return cls(
            episode_id=ep.episode_id,
            mold=ep.mold,
            fps=ep.fps,
            characters={c.id: c for c in ep.characters},
            shots=[ShotState(**s.model_dump()) for s in ep.shots],
        )


# ---------- 请求模型 ----------
class ProjectCreate(StrictModel):
    name: str = Field(min_length=1)
    mold: Literal["science", "drama", "kids"]
    story_text: str = Field(min_length=1)


class ScriptUpdate(StrictModel):
    shots: list[ShotSpec]


class ScriptGenerate(StrictModel):
    story_text: str = Field(min_length=1)


class SnapshotCreate(StrictModel):
    note: str = ""


class SnapshotRollback(StrictModel):
    version: int = Field(ge=1)
    confirm_token: str = Field(min_length=1)


class QueueStart(StrictModel):
    skip_preflight: bool = False
    confirm_token: str | None = None

    @model_validator(mode="after")
    def check_skip(self) -> "QueueStart":
        if self.skip_preflight and not self.confirm_token:
            raise ValueError("skip_preflight requires confirm_token")
        return self


class QueuePause(StrictModel):
    action: Literal["pause", "resume"]


class ShotRerun(StrictModel):
    trial: bool = False
    note: str = ""


class ShotReset(StrictModel):
    confirm_token: str = Field(min_length=1)


class ConfigForm(StrictModel):
    """配置模板台表单字段（FR-CFG-01）。"""
    narration: str = ""
    voice_id: str = "Vivian"
    colors: dict[str, str] = Field(default_factory=dict)
    bgm: str = ""
    hold_frames: int = 0
    loudness_lufs: float = -16.0


class TrialRenderRequest(StrictModel):
    shot_id: str
    config: ConfigForm


class OutputArchive(StrictModel):
    archive: bool = True


class OpsPurge(StrictModel):
    target: Literal["llm", "comfy", "all"]
    confirm_token: str = Field(min_length=1)


# ---------- 响应模型 ----------
class ErrorBody(BaseModel):
    code: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)


class ApiResponse(BaseModel):
    ok: bool
    data: Any | None = None
    error: ErrorBody | None = None
    request_id: str


class FieldDiff(BaseModel):
    field: str
    old: Any = None
    new: Any = None
    kind: str = ""


class HealthVO(BaseModel):
    service: str
    port: int
    status: Literal["up", "down", "degraded"]
    latency_ms: int | None = None
    version: str | None = None
    detail: str = ""


class ProjectVO(BaseModel):
    id: str
    name: str
    mold: str
    stage: int
    stage_label: str
    gate_pass: bool | None = None
    episode_id: str | None = None
    current_snapshot_version: int | None = None
    shot_total: int = 0
    shot_done: int = 0
    shot_failed: int = 0
    updated_at: str


class QueueVO(BaseModel):
    status: Literal["running", "paused", "idle"] = "idle"
    concurrency_locked: bool = True
    shots: list[ShotState] = Field(default_factory=list)
    state_mtime: str | None = None
    state_atomic_ok: bool = True
    summary: dict[str, Any] = Field(default_factory=dict)


class SnapshotVO(BaseModel):
    id: str
    version: int
    note: str | None = None
    content_hash: str
    created_at: str


class OutputVO(BaseModel):
    id: str
    project_id: str
    snapshot_id: str
    file_path: str
    duration_sec: float | None = None
    resolution: str | None = None
    fps: int | None = None
    qc_pass: bool = False
    qc_badges: dict[str, bool] = Field(default_factory=dict)
    archived: bool = False
    created_at: str


class Paged(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int


class BackupCreate(StrictModel):
    note: str = ""


class BackupRestore(StrictModel):
    confirm_token: str = Field(min_length=1)
