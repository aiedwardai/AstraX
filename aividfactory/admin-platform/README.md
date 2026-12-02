# AIVidFactory 后台管理平台 · 工程实施 v1.3

> 状态：**依赖已装（独立 venv）、后端与前端已启动、25 项 HTTP 冒烟测试全 PASS、9 页已接真数据、真实镜头单镜重跑（ComfyUI/FastH3）已验证 PASS、9 项遗留问题全部修复并验证**。  
> 未改动任何现有生产文件与服务；后端数据默认写到 `~/ai-video-factory/admin-platform/backend/platform.db`（测试时用环境变量隔离到临时目录）。  
> 依据：`../output/admin-platform-design/design/lld/`（详细设计 + 实测报告）。

---

## 1. 当前运行状态（2026-12-02）

| 服务 | 地址 | 状态 |
| :--- | :--- | :--- |
| 后端 API | http://127.0.0.1:9011 | 运行中（独立 venv） |
| 前端 UI | http://127.0.0.1:9010 | 运行中（Vite dev） |
| 根径数据 | `~/ai-video-factory/admin-platform/backend/platform.db` | 默认生产路径（首次导入已建空库） |

> 冒烟测试使用隔离目录 `/tmp/aividfactory-smoke-9011/`，未污染生产库。

---

## 2. 目录结构

```
admin-platform/
├── backend/
│   ├── .venv/                     # 独立虚拟环境（Python 3.13.12）
│   ├── requirements.txt
│   ├── config.py                  # 路径/端口/硬约束 + 环境变量覆盖（含 ADMIN_ROOT/DATA_DIR）
│   ├── main.py                    # FastAPI 入口（必须 cd admin-platform 后 backend.main:app）
│   ├── schema.sql                 # 6 表 DDL
│   ├── db.py / models.py
│   ├── adapters/                  # fs_guard/comfy/llm/tts/worker/base（复用现有源码）
│   ├── domain/                    # events/fsm/snapshot/gatekeeper/rerun/queue_service
│   └── api/                       # deps.py / routes.py（27 端点）
├── frontend/
│   ├── package.json / tsconfig.json / index.html
│   ├── src/main.ts                # 9 页 hash 路由 + 真数据 + 12 个交互动作
│   ├── src/api.ts                 # REST 客户端（错误包装）+ SSE 订阅（断线续传）
│   └── src/style.css              # 终端风样式
└── tests/
    ├── smoke_http.py              # 25 项 HTTP 冒烟测试（可复用）
    ├── rerun_real.py              # 真实镜头单镜重跑（调 ComfyUI/FastH3，输出 trials/）
    └── 真实重跑验证报告.md        # 2026-12-02 真机验证结果 + FIX-05
```

---

## 3. 启动方式

```bash
# 后端（必须从 admin-platform/ 启动，以 backend 包导入）
cd admin-platform
ADMIN_ROOT=/path/to/root ADMIN_DATA_DIR=/path/to/data \
  backend/.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 9011

# 前端
cd admin-platform/frontend && npm run dev     # 127.0.0.1:9010
```

**环境变量**：`ADMIN_ROOT` / `ADMIN_DATA_DIR` / `ADMIN_UI_PORT` / `ADMIN_API_PORT` / `ADMIN_MIN_FREE_GB`。  
**端口**：API :9011、UI :9010（均实测空闲；冲突可用 ADMIN_*_PORT 切换）。

---

## 4. 验证记录

### 4.1 单元测试级（2026-12-02，临时目录）
配置加载、SQLite DDL/事务/RESTRICT、Pydantic 模型、帧对齐 8 组、FSM 门禁、快照 diff/hash/回滚、单镜重跑构造与末帧解析、巡检、端到端集成（项目→快照→重跑→回填）——**全部 PASS**。

### 4.2 HTTP 冒烟测试（25 项，25 PASS / 0 FAIL）
```bash
python3 tests/smoke_http.py
```
覆盖：只读端点 9 项、创建项目（真实 LLM 调用）、项目详情/队列/配置预览、快照保存/diff/回滚、单镜重跑/重置/试渲染、SSE 事件流（收到 stage.changed + snapshot.created）、软删与错误契约。

**安全边界**：脚本不会调用 `queue:start`（会拉起真实 worker）与 `ops/purge`（会清真实服务内存）。

**冒烟中发现并修复的真实缺陷**：
1. `main.py` 用顶层 `from api.routes` 导入，与子模块相对导入冲突 → 统一 `backend` 包，启动命令改 `backend.main:app`。
2. `config.py` 导入即初始化默认路径数据库 → 新增 `ADMIN_ROOT` / `ADMIN_DATA_DIR` 隔离。
3. `asyncio.Queue(maxlen=...)` 参数错误（Python 3.13）→ 改 `maxsize`，SSE 恢复。
4. `project.delete` 不在审计动作白名单 → 软删 500，补入白名单。
5. 前端 SSE 全局订阅传空串 `project_id` → 收不到事件，改为省略参数。
6. 前端 TS 严格模式 5 处类型错误 → `vite/client` 类型 + 显式 `Dict[]`。

### 4.3 前端构建
`npm run build`：`tsc --noEmit` + `vite build` 通过（产物 18.6 KB JS / 5.2 KB CSS）。9 页路由 + 12 个交互动作源码校验完整。

### 4.4 真实镜头单镜重跑（2026-12-02，用户确认后执行）
```bash
cd admin-platform && backend/.venv/bin/python tests/rerun_real.py
```
复用 `RerunService.prepare` + `WorkerAdapter.start` 拉起**真实** night_worker，调用 ComfyUI :8188 / FastH3 渲染 s02（96 帧）。产物写隔离 `trials/`，不覆盖生产成片。

**结果 PASS**：68.6s 完成，s02.mp4 = h264/768×448/24fps/107 帧/4.46s/7.68MB，三帧亮度 YAVG 68/92/104（非黑屏），末帧 PNG 605KB，临时文件已清理。内存：26.85GB → 峰值 11.99GB → 结束 32.63GB（无泄漏），Ollama 无驻留。详见 `tests/真实重跑验证报告.md`。

**FIX-05**：本次发现 `gatekeeper.py` 把 Apple Silicon 的 page size（16384B）硬编码为 4096，可用内存被低估 4 倍 → 改为从 `vm_stat` 动态解析（解析失败回退 4096）。已用真实读数 + 两组 mock 验证通过。

### 4.5 遗留问题闭环验证（2026-12-02，见 §6）
9 项遗留逐一修复并验证：一键重跑端点（真实渲染 64s）、队列启动端到端（reset→start→进度→pause）、备份恢复（破坏后恢复 PASS）、快照清理（引用保护+超限删除+修配置文件泄漏 bug）、预览缓存（hash 命中）、think 剥离（4 组+真实复杂剧本）、链式接力（dispatcher ref2va 分支）、单镜门禁（FIX-06/07）、文档与空库清理。
**期间发现并修复 4 个新缺陷**：备份 ID 同秒冲突（加随机后缀）、cleanup_old 未查 config_path 致配置文件永不删、preflight 磁盘误用内存阈值、单镜门禁被空闲 web :3000 阻塞。新增代码文件：`domain/rerun_runner.py`、`backup.py`、`cleanup_scheduler.py`、`preview.py`。

---

## 5. 前端页面与交互

| 页面 | 数据来源 | 主要交互 |
| :--- | :--- | :--- |
| 总览 | projects + health + resources + outputs | SSE 自动刷新、统计卡 |
| 项目列表 | projects | 新建项目、软删 |
| 项目详情 | project + snapshots | 四阶段步进器、跳详情/队列 |
| 配置模板台 | snapshots + queue | 预览缓存键、试渲染、保存快照、diff、回滚 |
| 渲染队列 | queue | 启动（门禁拦截提示）、暂停/恢复、单镜重跑/重置 |
| 资产库 | weights + projects | 权重只读状态、项目模具分布 |
| 成片库 | outputs | 归档/取消归档 |
| 系统运维 | health/resources/preflight/logs | 清场（需 CONFIRM）、审计日志 |
| 系统设置 | settings | 配置与硬约束只读展示 |

**高风险操作**：软删、回滚、队列启动、镜头重置、清场均需输入 `CONFIRM` 二次确认。

---

## 6. 遗留问题闭环（2026-12-02 全部修复并验证）

| 项 | 状态 | 实现 / 验证 |
| :--- | :--- | :--- |
| 一键重跑端点 | ✅ | `POST .../shots/{sid}:rerun` 改为后台编排（prepare→清场→worker→finalize），新增 `GET /rerun/tasks/{id}` 轮询与 rerun.* SSE 事件；真实渲染 64s PASS，前端按钮已接轮询 |
| 队列启动端到端 | ✅ | `shot:reset` → `queue:start`（skip_preflight+CONFIRM）→ 进度轮询 → pause，产物 768×448/107 帧、state 无残留 tmp、SSE stage.changed 推送 |
| 备份恢复 FR-SYS-03 | ✅ | `BackupService`：SQLite 在线快照 + 配置备份，`GET/POST /ops/backups`、`POST /ops/backups/{id}:restore`（CONFIRM）；临时目录验证破坏后恢复 PASS |
| 快照清理定时 | ✅ | `CleanupScheduler` 后台线程（默认 1h + 启动一轮）+ `GET /ops/cleanup`、`POST /ops/cleanup:run`；验证引用保护 + 超限删除 + **修复配置文件永不删除的 bug** |
| 预览帧缓存 | ✅ | `PreviewService`：按 config hash 缓存，命中直返；未命中从已有成片抽帧（零 GPU）；新增安全端点 `GET /fs/preview`；前端显示预览图 |
| `<think>` 剥离复验 | ✅ | 4 组纯函数（含多行 think + markdown 围栏）+ 真实复杂剧本 23.2s 返回 5 镜干净 JSON，keep_alive:0 生效（FIX-03 关闭） |
| 链式镜末帧接力 | ✅ | mock 验证 dispatcher 的 ref2va 分支确实把前序末帧加入参考图并渲染；resolve_last_frame 场景 PASS |
| 40GB 门禁单镜策略 | ✅ | FIX-06：`preflight(single_shot=True)` 用 12GB 阈值且只查 ComfyUI（FIX-07），整片仍 40GB；磁盘阈值独立为 min_disk_gb（修复原误用内存阈值） |
| 软删项目文档滞后 | ✅ | 代码早已实现 `deleted_at` 列 + 软删 + 查询过滤（冒烟测过），文档原标「待确认」，本次修正 |
| 误建空库 | ✅ | 已删除 `~/ai-video-factory/admin-platform/backend/platform.db`（核验 4 表全 0 行） |

> 本期范围外（非遗留）：多角色权限——A-03 已决策免登录默认管理员，仅预留字段，可一句话推翻。

---

## 7. 设计文档索引

- 需求基线：`../output/admin-platform-design/requirements/PRD-SRS.md`
- 概要设计：`../output/admin-platform-design/design/HLD-概要设计.md`
- 技术选型：`../output/admin-platform-design/design/技术选型.md`
- 详细设计：`../output/admin-platform-design/design/lld/`
- 实测报告：`../output/admin-platform-design/design/lld/实测报告.md`
