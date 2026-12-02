"""API 路由汇总：22 端点骨架，均返回统一 ApiResponse。

本轮只写实现骨架，不启动服务；依赖 fastapi 待安装。
端点与 02-接口与适配器.md §2 一一对应。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Query, Request

from ..adapters.fs_guard import FsGuard, ForbiddenPath
from ..adapters.worker import WorkerBusy
from ..domain.events import bus
from ..domain.fsm import STAGES, can_transition
from ..domain.gatekeeper import GateKeeper
from ..domain.queue_service import QueueService
from ..domain.rerun import RerunService
from ..domain.snapshot import SnapshotService
from ..models import (
    BackupCreate, BackupRestore, OpsPurge, OutputArchive, ProjectCreate, QueuePause, QueueStart,
    ScriptGenerate, ScriptUpdate, ShotRerun, ShotReset, SnapshotCreate,
    SnapshotRollback, TrialRenderRequest,
)
from . import deps

router = APIRouter(prefix="/api")


def _queue_service() -> QueueService:
    return QueueService(deps.guard(), deps.worker(), deps.settings())


def _snapshot_service() -> SnapshotService:
    return SnapshotService(deps.db(), deps.guard())


def _gatekeeper() -> GateKeeper:
    return GateKeeper(deps.settings(), deps.llm(), deps.comfy())


# ---------- 项目 FR-PROJ ----------
@router.post("/projects")
def create_project(req: ProjectCreate):
    from ..db import utcnow
    import uuid
    pid = str(uuid.uuid4())
    # science 模具跳过阶段 2（BR-016，FIX 实测确认）
    stage = 2 if req.mold == "science" else 1
    episode = deps.llm().generate_script(req.story_text, req.mold)
    dirs = deps.guard().ensure_project_dirs(pid)
    ep_path = deps.guard().atomic_write_json(f"projects/{pid}/episode.json", episode)
    from ..models import EpisodeSpec, QueueState
    qs = QueueState.from_episode(EpisodeSpec(**episode))
    deps.guard().atomic_write_json(f"projects/{pid}/queue_state.json", qs.model_dump())
    deps.db().execute(
        "INSERT INTO projects(id,name,mold,stage,episode_path,queue_state_path,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (pid, req.name, req.mold, stage, str(ep_path), str(dirs["root"] / "queue_state.json"),
         utcnow(), utcnow()),
    )
    deps.db().audit("project.create", "project", pid, "ok", {"mold": req.mold})
    bus.publish("stage.changed", {"project_id": pid, "from_stage": 0, "to_stage": stage}, pid)
    return deps.ok({"id": pid, "mold": req.mold, "stage": stage})


@router.get("/projects")
def list_projects(mold: str | None = None, stage: int | None = None, q: str | None = None,
                  page: int = 1, page_size: int = 20, sort: str = "-updated_at"):
    sql, params = "SELECT * FROM projects WHERE deleted_at IS NULL", []
    if mold:
        sql += " AND mold=?"; params.append(mold)
    if stage:
        sql += " AND stage=?"; params.append(stage)
    if q:
        sql += " AND name LIKE ?"; params.append(f"%{q}%")
    total = deps.db().query_one(f"SELECT COUNT(*) as c FROM ({sql})", tuple(params))["c"]
    sql += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
    rows = deps.db().query(sql, tuple(params) + (page_size, (page - 1) * page_size))
    items = []
    for r in rows:
        qs = _queue_service()
        try:
            v = qs.view(r["id"])
            summary = v["summary"]
        except Exception:
            summary = {"total": 0, "done": 0, "failed": 0}
        items.append({
            "id": r["id"], "name": r["name"], "mold": r["mold"], "stage": r["stage"],
            "stage_label": STAGES.get(r["stage"], ""), "updated_at": r["updated_at"],
            **summary,
        })
    return deps.ok({"items": items, "total": total, "page": page, "page_size": page_size})


@router.get("/projects/{pid}")
def get_project(pid: str):
    r = deps.db().query_one("SELECT * FROM projects WHERE id=? AND deleted_at IS NULL", (pid,))
    if not r:
        return deps.fail("E_NOT_FOUND", "project not found")
    view = _queue_service().view(pid)
    snap = deps.db().query_one(
        "SELECT version FROM snapshots WHERE id=?", (r["current_snapshot_id"],)) if r["current_snapshot_id"] else None
    return deps.ok({
        "id": pid, "name": r["name"], "mold": r["mold"], "stage": r["stage"],
        "stage_label": STAGES.get(r["stage"], ""), "stage_gate_result": r["stage_gate_result"],
        "episode_id": view["shots"] and json.loads(
            deps.guard().resolve(f"projects/{pid}/episode.json").read_text()).get("episode_id"),
        "current_snapshot_version": snap["version"] if snap else None,
        **view,
    })


@router.delete("/projects/{pid}")
def delete_project(pid: str):
    # 软删（采纳详设建议 deleted_at 列）
    from ..db import utcnow
    deps.db().execute("UPDATE projects SET deleted_at=?,updated_at=? WHERE id=?", (utcnow(), utcnow(), pid))
    deps.db().audit("project.delete", "project", pid, "ok")
    return deps.ok({"id": pid, "deleted": True})


# ---------- 剧本 FR-SCR ----------
@router.post("/projects/{pid}/script:generate")
def generate_script(pid: str, req: ScriptGenerate):
    data = deps.llm().generate_script(req.story_text, "drama")  # mold 由项目决定，见下覆盖
    row = deps.db().query_one("SELECT mold FROM projects WHERE id=?", (pid,))
    data["mold"] = row["mold"]
    deps.guard().atomic_write_json(f"projects/{pid}/episode.json", data)
    verified = deps.llm().verify_empty()
    return deps.ok({"shots": data["shots"], "unload_verified": verified.ok, "ps_empty": verified.ok})


@router.patch("/projects/{pid}/script")
def update_script(pid: str, req: ScriptUpdate):
    ep = json.loads(deps.guard().resolve(f"projects/{pid}/episode.json").read_text(encoding="utf-8"))
    ep["shots"] = [s.model_dump(exclude_none=True) for s in req.shots]
    deps.guard().atomic_write_json(f"projects/{pid}/episode.json", ep)
    return deps.ok({"shots": len(ep["shots"])})


# ---------- 配置与快照 FR-CFG ----------
@router.post("/projects/{pid}/config:preview")
def preview(pid: str, config: dict[str, Any] = Body(default_factory=dict)):
    """预览帧：按 config hash 缓存，命中直接返回；未命中从已有成片抽帧。"""
    return deps.ok(deps.preview().get(pid, config))


@router.post("/projects/{pid}/config:trial-render")
async def trial_render(pid: str, req: TrialRenderRequest):
    svc = RerunService(deps.guard(), deps.settings())
    _, tmp_path, last = svc.prepare(pid, req.shot_id, trial=True)
    return deps.ok({"temp_state": tmp_path, "trial_dir": f"projects/{pid}/trials",
                    "from_last_frame": bool(last)})


@router.post("/projects/{pid}/snapshots")
def save_snapshot(pid: str, req: SnapshotCreate):
    config = json.loads(deps.guard().resolve(f"projects/{pid}/episode.json").read_text(encoding="utf-8"))
    result = _snapshot_service().save(pid, config, req.note)
    bus.publish("snapshot.created", {"project_id": pid, **result}, pid)
    return deps.ok(result)


@router.get("/projects/{pid}/snapshots")
def list_snapshots(pid: str):
    rows = deps.db().query(
        "SELECT id,version,note,content_hash,referenced_by_output,created_at FROM snapshots "
        "WHERE project_id=? ORDER BY version DESC", (pid,))
    return deps.ok([dict(r) for r in rows])


@router.get("/projects/{pid}/snapshots:diff")
def diff_snapshots(pid: str, from_version: int = Query(...), to_version: int = Query(...)):
    return deps.ok({"changes": _snapshot_service().diff(pid, from_version, to_version)})


@router.post("/projects/{pid}/snapshots:rollback")
def rollback(pid: str, req: SnapshotRollback):
    result = _snapshot_service().rollback(pid, req.version, req.confirm_token)
    return deps.ok(result)


# ---------- 队列 FR-QUE ----------
@router.post("/projects/{pid}/queue:start")
async def queue_start(pid: str, req: QueueStart):
    gk = _gatekeeper()
    preflight_ok, checks = gk.preflight()
    if not preflight_ok and not req.skip_preflight:
        return deps.fail("E_GATE_PREFLIGHT_FAILED", "preflight failed",
                         {"checks": [{"name": c.name, "status": c.status, "detail": c.detail} for c in checks]})
    try:
        result = await _queue_service().start(pid, preflight_ok or req.skip_preflight)
        bus.publish("stage.changed", {"project_id": pid, "to_stage": 3}, pid)
        return deps.ok(result)
    except WorkerBusy:
        return deps.fail("E_QUEUE_BUSY", "worker already running")


@router.post("/projects/{pid}/queue:pause")
async def queue_pause(pid: str, req: QueuePause):
    result = await _queue_service().pause(pid, req.action)
    return deps.ok(result)


@router.get("/projects/{pid}/queue")
def queue_view(pid: str):
    return deps.ok(_queue_service().view(pid))


@router.post("/projects/{pid}/shots/{sid}:rerun")
async def rerun(pid: str, sid: str, req: ShotRerun):
    """一键重跑：后台编排 prepare→清场→worker→finalize，SSE 推进度（FR-CFG-03）。"""
    try:
        task = await deps.rerun_runner().submit(pid, sid, trial=req.trial)
    except WorkerBusy:
        return deps.fail("E_QUEUE_BUSY", "worker already running or rerun in progress")
    deps.db().audit("shot.rerun", "shot", sid, "ok", {"task_id": task.task_id, "trial": req.trial})
    return deps.ok({"task_id": task.task_id, "status": task.status,
                    "trial": req.trial, "poll": f"/api/rerun/tasks/{task.task_id}"})


@router.get("/rerun/tasks/{task_id}")
def rerun_status(task_id: str):
    task = deps.rerun_runner().get(task_id)
    if not task:
        return deps.fail("E_NOT_FOUND", "rerun task not found")
    return deps.ok(task.view())


@router.get("/rerun/tasks")
def rerun_list(project_id: str | None = None):
    return deps.ok(deps.rerun_runner().list_tasks(project_id))


@router.post("/projects/{pid}/shots/{sid}:reset")
def reset_shot(pid: str, sid: str, req: ShotReset):
    try:
        result = _queue_service().reset_failed(pid, sid, req.confirm_token)
        deps.db().audit("shot.reset", "shot", sid, "ok", {}, req.confirm_token)
        return deps.ok(result)
    except ValueError as e:
        return deps.fail("E_BAD_REQUEST", str(e))


# ---------- 成片 FR-OUT ----------
@router.get("/outputs")
def list_outputs(project_id: str | None = None, archived: bool | None = None):
    sql, params = "SELECT * FROM outputs WHERE 1=1", []
    if project_id:
        sql += " AND project_id=?"; params.append(project_id)
    if archived is not None:
        sql += " AND archived=?"; params.append(int(archived))
    rows = deps.db().query(sql + " ORDER BY created_at DESC", tuple(params))
    return deps.ok([dict(r) for r in rows])


@router.post("/outputs/{oid}:archive")
def archive(oid: str, req: OutputArchive):
    row = deps.db().query_one("SELECT qc_pass FROM outputs WHERE id=?", (oid,))
    if not row:
        return deps.fail("E_NOT_FOUND", "output not found")
    if req.archive and not row["qc_pass"]:
        return deps.fail("E_QC_NOT_PASS", "QC not passed, cannot archive")
    deps.db().execute("UPDATE outputs SET archived=? WHERE id=?", (int(req.archive), oid))
    return deps.ok({"id": oid, "archived": req.archive})


# ---------- 运维 FR-OPS ----------
@router.get("/fs/preview")
def fs_preview(path: str = Query(...)):
    """安全读取预览 PNG（FsGuard 校验路径必须在 root 内）。"""
    from fastapi.responses import FileResponse
    try:
        resolved = deps.guard().resolve(path)
    except ForbiddenPath:
        return deps.fail("E_FORBIDDEN", "path outside workspace")
    if not resolved.exists() or not resolved.is_file():
        return deps.fail("E_NOT_FOUND", "preview file not found")
    return FileResponse(resolved, media_type="image/png")


@router.get("/ops/health")
def health():
    return deps.ok([{"name": c.name, "status": c.status, "detail": c.detail}
                    for c in _gatekeeper().health_checks()])


@router.get("/ops/resources")
def resources():
    gk = _gatekeeper()
    return deps.ok({"available_gb": round(gk.free_memory_gb(), 2),
                    "disk_free_gb": round(gk.disk_free_gb(), 2),
                    "baseline_ok": gk.free_memory_gb() >= deps.settings().min_free_gb})


@router.post("/ops/purge")
def purge(req: OpsPurge):
    result = _gatekeeper().purge(req.target)
    deps.db().audit("ops.purge", "service", req.target, "ok" if result["pass"] else "error",
                    {}, req.confirm_token)
    bus.publish("ops.purge", result)
    return deps.ok(result)


@router.post("/ops:preflight")
def preflight():
    ok_all, checks = _gatekeeper().preflight()
    return deps.ok({"overall": "PASS" if ok_all else "PARTIAL",
                    "checks": [{"name": c.name, "status": c.status, "detail": c.detail} for c in checks]})


@router.get("/ops/logs")
def logs(service: str | None = None, project_id: str | None = None,
         shot_id: str | None = None, level: str | None = None, limit: int = 200):
    sql, params = "SELECT * FROM audit_log WHERE 1=1", []
    if service:
        sql += " AND action LIKE ?"; params.append(f"{service}%")
    if project_id:
        sql += " AND target_id=?"; params.append(project_id)
    if shot_id:
        sql += " AND target_id=?"; params.append(shot_id)
    if level:
        sql += " AND result=?"; params.append(level.lower())
    rows = deps.db().query(sql + " ORDER BY ts DESC LIMIT ?", tuple(params) + (limit,))
    return deps.ok([dict(r) for r in rows])


@router.get("/ops/weights")
def weights():
    root = deps.guard().root / "h3-metal" / "MiniMax-H3"
    return deps.ok({"path": str(root), "exists": root.exists(), "readonly": True})


# ---------- 备份恢复 FR-SYS-03 ----------
@router.get("/ops/backups")
def list_backups():
    return deps.ok(deps.backup().list())


@router.post("/ops/backups")
def create_backup(req: BackupCreate):
    result = deps.backup().create(req.note)
    deps.db().audit("backup.create", "backup", result["id"], "ok", {})
    bus.publish("backup.created", result)
    return deps.ok(result)


@router.post("/ops/backups/{bid}:restore")
def restore_backup(bid: str, req: BackupRestore):
    try:
        result = deps.backup().restore(bid, req.confirm_token)
    except ValueError as e:
        code = "E_CONFIRM_REQUIRED" if "CONFIRM" in str(e) else "E_BACKUP_INVALID"
        return deps.fail(code, str(e))
    deps.db().audit("backup.restore", "backup", bid, "ok", {}, req.confirm_token)
    bus.publish("backup.restored", result)
    return deps.ok(result)


# ---------- 快照清理调度 ----------
@router.get("/ops/cleanup")
def cleanup_status():
    return deps.ok(deps.cleanup().status())


@router.post("/ops/cleanup:run")
def cleanup_run():
    result = deps.cleanup().run_once()
    bus.publish("snapshot.cleaned", result)
    return deps.ok(result)


# ---------- SSE ----------
@router.get("/events")
async def events(request: Request, project_id: str | None = None,
                 last_event_id: int = Query(0, alias="Last-Event-ID")):
    from fastapi.responses import StreamingResponse

    async def gen():
        sub = bus.subscribe(project_id, last_event_id)
        try:
            async for ev in sub.events():
                if await request.is_disconnected():
                    break
                yield f"id: {ev.seq}\nevent: {ev.type}\ndata: {json.dumps(ev.data, ensure_ascii=False)}\n\n"
        finally:
            pass
    return StreamingResponse(gen(), media_type="text/event-stream")


# ---------- 设置 ----------
@router.get("/settings")
def get_settings():
    return deps.ok({"ui_port": deps.settings().ui_port, "api_port": deps.settings().api_port,
                    "root": str(deps.settings().root),
                    "keep_recent": deps.db().get_setting("snapshot.keep_recent", 20)})


