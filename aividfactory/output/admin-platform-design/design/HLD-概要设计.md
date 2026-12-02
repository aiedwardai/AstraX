# AIVidFactory 后台管理平台 · 概要设计（HLD v1.0）

> 文档状态：**概要设计 v1.0**，基于需求基线 `PRD-SRS.md` v1.0，仅做架构与模块级设计，不含详细类设计与代码。  
> 配套文档：`技术选型.md`（每项选型的候选对比与结论）、`架构图.html`（可视化）、`../requirements/PRD-SRS.md`（需求基线）。  
> 事实依据：本仓库 README / 01 架构设计 / USER-MANUAL，以及 `src/aividfactory/*.py` 源码实测、`pyproject.toml`、`.env.example`、`03-ACCEPTANCE-CHECKLIST.md` 实测记录。  
> 约束继承：C-01~C-11 全部继承；A-01~A-06 决策全部继承。

---

## 1. 设计目标与原则

### 1.1 目标

在**不改动现有推理与渲染引擎**、**不改动 `episode.json` / `workflow_mapping.json` 结构**的前提下，构建一个独立的本机离线控制台，把散落在 4 类入口（:3000/:8000、:8899、`night_worker.py` CLI、手工 Shell）的生产动作，收拢为一条带强制门禁的四阶段流水线。

### 1.2 设计原则

| 编号 | 原则 | 落地方式 |
| :--- | :--- | :--- |
| D-01 | **编排而非重写** | 平台只做调度、状态、门禁与展示；推理/渲染一律调用既有服务与 CLI |
| D-02 | **单一配置写入口** | 平台是配置与快照的唯一写方；:8899 只读或下线（A-05） |
| D-03 | **状态即真相** | 所有阶段状态从 `queue_state.json` / 快照指针 / 健康探针推导，不在内存里另建一份真相 |
| D-04 | **门禁内建** | 清场、帧对齐、磁盘水位等 SOP 变成服务端强制校验，不是前端提示（BR-001~BR-008） |
| D-05 | **原子与可续传** | 所有状态文件 `.tmp` 原子替换；任何中断都能从磁盘恢复（C-10 / NFR-03） |
| D-06 | **白名单边界** | 所有文件写入限制在 `~/ai-video-factory`，权重目录只读（BR-023/024） |
| D-07 | **离线零外网** | 仅监听 127.0.0.1；不引入任何需要联网解析的依赖或 CDN（C-04 / NFR-05） |
| D-08 | **P0 最小闭环优先** | 先交付快照 + 单镜重跑 + 队列可视化，其余模块化后置 |

---

## 2. 系统分层架构

采用五层架构，自上而下依赖，禁止跨层反向调用：

```
┌──────────────────────────────────────────────────────────────┐
│ L1 展示层  Web UI（终端风 SPA，独立端口 :9010）              │
│   总览 / 项目 / 配置模板台 / 队列 / 成片 / 运维 / 设置       │
└───────────────────────┬──────────────────────────────────────┘
                        │ HTTPS-free, 127.0.0.1, REST + SSE
┌───────────────────────▼──────────────────────────────────────┐
│ L2 接口层  Admin API（FastAPI，:9011；冲突自动切 :9012）     │
│   auth_stub(no-op) / projects / config / queue / output / ops │
│   + SSE 事件网关（/api/events）                              │
└───────────────────────┬──────────────────────────────────────┘
┌───────────────────────▼──────────────────────────────────────┐
│ L3 领域层  Domain Services（纯 Python，无 I/O 框架依赖）     │
│   PipelineFSM 阶段门禁 · SnapshotService 快照 · QueueService │
│   RerunService 单镜重跑 · PostService 后期 · GateKeeper 巡检  │
│   AuditLog 审计 · EventBus 事件总线                          │
└───────────────────────┬──────────────────────────────────────┘
┌───────────────────────▼──────────────────────────────────────┐
│ L4 适配层  Adapters（封装外部进程 / HTTP / 文件）            │
│   ComfyAdapter · LLMAdapter · TTSAdapter · WorkerAdapter     │
│   FfmpegAdapter · RemotionAdapter · FsGuard 路径白名单       │
└───────────────────────┬──────────────────────────────────────┘
┌───────────────────────▼──────────────────────────────────────┐
│ L5 资源层  既有服务与本地资源（不改动）                      │
│   Ollama :11434 · ComfyUI :8188 · TTS :8020 · LumenX :8000   │
│   night_worker.py · Remotion CLI · FFmpeg/VideoToolbox · 261GB权重 │
└──────────────────────────────────────────────────────────────┘
```

### 2.1 模块清单与职责

| 层 | 模块 | 职责 | 复用现有代码 | 需求映射 |
| :--- | :--- | :--- | :--- | :--- |
| L1 | `web/` | 9 页终端风界面；REST 调用 + SSE 订阅；未保存状态提示 | 复用 `../index.html` 原型样式 | NFR-11 |
| L2 | `api/projects.py` | 项目 CRUD、导入导出 episode.json | — | FR-PROJ |
| L2 | `api/config.py` | 模板台、快照列表/diff/回滚 | — | FR-CFG |
| L2 | `api/queue.py` | 队列启停、任务表、单镜重跑、失败重置 | — | FR-QUE |
| L2 | `api/output.py` | 成片库、绑定、归档、QC 报告 | — | FR-OUT |
| L2 | `api/ops.py` | 健康、水位、清场、日志流、一键巡检 | — | FR-OPS |
| L2 | `api/events.py` | SSE 网关，按项目/镜头过滤推送 | — | NFR-02 |
| L3 | `domain/pipeline_fsm.py` | 四阶段状态机 + 进入门禁判定 | 阶段定义来自 01 架构 §4 | BR-001~004 |
| L3 | `domain/snapshot.py` | 不可变快照、diff、指针回滚、保留策略 | — | BR-012~015 |
| L3 | `domain/queue_service.py` | 队列状态读写、进度聚合、暂停/恢复 | 包装 `night_worker` | BR-008~010 |
| L3 | `domain/rerun.py` | 单镜重跑编排、末帧接力定位 | 复用 `build_production_dispatcher` | FR-QUE-04 |
| L3 | `domain/gatekeeper.py` | 启动前巡检、清场后置校验 | 复用 `comfy_free_memory` / `/api/ps` | BR-002/003/020 |
| L3 | `domain/audit.py` | 高风险操作审计日志 | — | NFR-07 |
| L4 | `adapters/llm.py` | 剧本生成、`<think>` 清洗、keep_alive 卸载 | 新增（现有 LLMAdapter 在 lumenx 内） | FR-SCR |
| L4 | `adapters/comfy.py` | /free 清场、payload 构造、黑屏检测 | **直接复用** `comfyui_client.py` | FR-AST/QUE |
| L4 | `adapters/tts.py` | 配音合成与帧档位对齐 | **直接复用** `audio_service.py` | FR-POST-01 |
| L4 | `adapters/worker.py` | 启停 `night_worker.py` 子进程、信号暂停 | 包装 `night_worker.py` | FR-QUE-01 |
| L4 | `adapters/ffmpeg.py` | ffprobe/blackdetect/loudnorm/压制参数 | 复用 `master_render.sh` | FR-POST |
| L4 | `adapters/fs_guard.py` | 路径白名单校验、只读权重保护 | — | NFR-06 |
| L5 | 外部服务 | 保持原样，不改动 | 100% 复用 | — |

---

## 3. 进程与部署架构

### 3.1 端口规划

平台新增 **2 个端口**，与现有 6 个端口并存，不占用、不替换：

| 端口 | 服务 | 协议 | 冲突处理 | 来源 |
| :--- | :--- | :--- | :--- | :--- |
| :11434 | Ollama LLM | HTTP | `OLLAMA_HOST` | 现有 C-09 |
| :8188 | ComfyUI | HTTP + WS | 固定 | 现有 C-09 |
| :8020 | Qwen3-TTS | HTTP | 固定 | 现有 C-09 |
| :8000 | LumenX 总控 API | HTTP | 占用切 :8001 | 现有 C-09 / BR-021 |
| :3000 | LumenX Web 工作台 | HTTP | 占用切 :3001 | 现有 C-09 |
| :8899 | GPU20 微调台 | HTTP | 只读或下线 | 现有 A-05 |
| **:9010** | **平台 Web UI（新增）** | HTTP | 占用切 :9011，同步 API 地址 | 新增 |
| **:9011** | **平台 Admin API（新增）** | HTTP + SSE | 占用切 :9012，同步前端 `VITE_API_URL` | 新增 |

> 选 9010/9011 而非 800x/300x 段：避免与 LumenX 自动降级端口（8001/3001）冲突；9000 段在本机无占用记录。

### 3.2 进程模型

```
macOS 本机（单一用户，127.0.0.1）
├─ [既有] Ollama                     常驻
├─ [既有] ComfyUI                    常驻（/free 后驻留最小化）
├─ [既有] Qwen3-TTS                  常驻
├─ [既有] LumenX API :8000           常驻（平台可选调用，非必需）
├─ [既有] LumenX Web :3000           常驻（不动）
├─ [新增] Admin API :9011            常驻（FastAPI + uvicorn 单进程）
│         └─ SSE 长连接（每连接一个 task，非阻塞）
├─ [新增] Web UI :9010               静态服务（Vite build 产物，或 dev server）
└─ [按需] night_worker.py 子进程     ← 由 Admin API 拉起，串行 1 个
          └─ caffeinate -i -m 包裹，防休眠
```

**关键约束落地**：

- **并发恒为 1**（C-02）：`WorkerAdapter` 持有进程级互斥锁 `asyncio.Lock`；已有 worker 进程存活时，任何新的 `run_queue` 请求返回 409，前端显示锁定态不可编辑（BR-004）。
- **四阶段互斥**（BR-001）：阶段切换前由 `GateKeeper` 执行前置检查；不满足则 FSM 拒绝转换，返回 422 + 具体原因（AC-20）。
- **防休眠**（FR-QUE-01）：`night_worker` 子进程由 `caffeinate -i -m` 包裹启动，与现有 SOP 一致。

### 3.3 状态真相与进程关系

- Admin API **不常驻任何生产状态**：项目阶段、队列进度、快照指针均从磁盘文件推导。
- worker 子进程是唯一写 `queue_state.json` 的进程（沿用现有 `save_state` 原子写）；Admin API 只读该文件 + 通过 SSE 推送变化，**避免双写竞争**（呼应 D-03 / BR-008）。
- 例外：单镜重跑由 Admin API 拉起一个**短生命周期**的专用 worker，写入同一个 state 文件——通过与主 worker 的互斥锁保证不会并发。

---

## 4. 接口边界

### 4.1 平台对外（Web UI ↔ Admin API）

REST 风格，JSON 载荷，前缀 `/api`。分组如下（详细路径见 `技术选型.md` 的接口契约节）：

| 分组 | 前缀 | 主要操作 | 需求 |
| :--- | :--- | :--- | :--- |
| 项目 | `/api/projects` | 新建/列表/详情/导入导出 | FR-PROJ |
| 剧本 | `/api/projects/{id}/script` | LLM 生成/校订/卸载校验 | FR-SCR |
| 配置 | `/api/projects/{id}/config` | 模板表单/预览/试渲染 | FR-CFG-01~03 |
| 快照 | `/api/projects/{id}/snapshots` | 保存/diff/A-B/回滚 | FR-CFG-04~05 |
| 队列 | `/api/projects/{id}/queue` | 启动/暂停/任务表/重跑/重置 | FR-QUE |
| 成片 | `/api/outputs` | 列表/绑定/对比/归档/QC报告 | FR-OUT |
| 运维 | `/api/ops` | 健康/水位/清场/日志/巡检 | FR-OPS |
| 事件 | `/api/events` | SSE 订阅（项目/镜头过滤） | NFR-02 |

### 4.2 平台对内（Domain ↔ Adapter）

适配器统一暴露三类原语，隔离外部差异：

| 原语 | 语义 | 实现 | 失败处理 |
| :--- | :--- | :--- | :--- |
| `check()` | 健康/前置条件探测 | HTTP GET / ffprobe | 返回结构化 `ProbeResult`，不抛异常到 L3 |
| `invoke()` | 执行外部动作 | HTTP POST / subprocess | 超时、非零退出码转 `AdapterError` |
| `stream()` | 获取进度流 | SSE / stdout 行 | 逐行解析为 `ProgressEvent` 推 EventBus |

### 4.3 平台对外部服务（Adapter ↔ L5）

| 外部对象 | 调用点 | 门禁/规则 | 不改动的证据 |
| :--- | :--- | :--- | :--- |
| Ollama `/v1` + `/api/ps` | 剧本生成、卸载校验 | 生成后 `keep_alive:0`，`/api/ps` 空才放行 | 只读调用 |
| ComfyUI `/free` | 阶段 2→3 清场、失败重试前 | 成功后 `vm_stat` 可用 ≥40GB | `comfyui_client.py` 直接复用 |
| ComfyUI `/prompt` `/history` | H3/Ref2VA 渲染 | 由 `night_worker` 调用 | 现有 payload 构造复用 |
| TTS `/synthesize` | 配音与帧对齐 | 时长 → `[49,73,97,121]` 上对齐 | `audio_service.py` 直接复用 |
| `night_worker.py` | 队列执行 | 串行 1 个，`.tmp` 原子写 | 子进程包装，不改源码 |
| Remotion CLI | science 图文卡 | `--props` JSON，1080p 直出，跳过超分 | 子进程调用 |
| FFmpeg / `master_render.sh` | 后期成片 | 黑屏/loudnorm/字幕/VideoToolbox | 子进程调用 |

---

## 5. 数据架构

### 5.1 数据分类与存储决策

| 数据类型 | 存储载体 | 理由 | 原子/并发策略 | 需求 |
| :--- | :--- | :--- | :--- | :--- |
| 项目元数据（id/模具/阶段/路径） | SQLite `projects` 表 | 结构化查询、筛选、事务 | SQLite WAL | FR-PROJ |
| `episode.json` | 原文件（不迁移） | NFR-08 不改结构 | 平台写时先写 `.tmp` 再替换 | FR-PROJ-01 |
| 配置快照 | 文件系统：`snapshots/{ver}.json` + 指针 | 不可变、diff、与成片绑定 | 一次写入只读；指针存 SQLite | BR-012~015 |
| 队列状态 | `queue_state.json`（原文件） | 断点续传兼容 | `.tmp` 原子替换（沿用现有） | C-10 |
| 成片元数据 | SQLite `outputs` 表 | 绑定快照、QC 徽章、归档 | WAL 事务 | FR-OUT |
| 审计日志 | SQLite `audit_log` 表 | 高风险操作可检索 | 追加写 | NFR-07 |
| 运行日志 | 文件 `logs/{service}/{date}.log` + SSE 内存环形队列 | 错误不采样；实时推送 | 追加写；内存仅最近 500 条 | BR-026 |
| 设置/端口 | `config/platform.json` | 单人本机，文件足够 | 启动时读取 | FR-SYS-01 |

> 选型理由详见 `技术选型.md` §3（存储层）。核心结论：**结构化数据用 SQLite，生产真相文件保持原样，快照用不可变文件**。不引入 Redis/Postgres 等外部服务（D-07）。

### 5.2 核心数据模型（概念级）

```
Project (SQLite)
  id, name, mold(science|drama|kids), stage(1-4), stage_gate_result,
  episode_path, current_snapshot_id, created_at, updated_at

Snapshot (文件 + SQLite 索引)
  id, project_id, version(no.), note, config_json_path, content_hash,
  created_at, referenced_by_output(bool)      ← A-06 保留策略依据

QueueState (queue_state.json，沿用现有结构不改)
  episode_id, mold, fps, characters{}, shots[{id, status, output,
  last_frame_png, elapsed_sec, last_error, tts_wav, frames}]

Output (SQLite)
  id, project_id, snapshot_id, file_path, duration, resolution,
  qc_pass(bool), qc_report_path, archived(bool), created_at

AuditLog (SQLite)
  id, ts, actor(default_admin), action, target, result, detail_json
```

### 5.3 目录结构（新增部分）

```
~/ai-video-factory/
├── admin-platform/                    # 新增：平台工程
│   ├── backend/
│   │   ├── api/                       # L2 路由
│   │   ├── domain/                    # L3 领域服务
│   │   ├── adapters/                  # L4 适配器
│   │   ├── models/                    # Pydantic 模型
│   │   ├── main.py                    # FastAPI 入口
│   │   └── platform.db                # SQLite（WAL）
│   ├── frontend/                      # L1 终端风 SPA 源码
│   └── config/platform.json           # 端口/路径/保留策略
├── projects/{id}/                     # 新增：按项目隔离
│   ├── episode.json                   # 由向导生成，结构不变
│   ├── queue_state.json               # 现有断点状态
│   ├── snapshots/v001.json ...        # 不可变快照
│   ├── assets/                        # 角色参考图（锁定）
│   ├── clips/  frames/  audio/        # 中间产物
│   └── final_1080p.mp4                # 成片
├── logs/                              # 追加运行日志
└── [既有] h3-metal/ ComfyUI/ ...       # 261GB 权重，只读
```

---

## 6. 关键技术方案

### 6.1 四阶段门禁状态机（FR-PROJ-03 / BR-001~004 / AC-02/20）

```
       ┌────────── inv oke ────────┐
[1 剧本] ──①──▶ [2 资产锁定] ──②──▶ [3 渲染队列] ──③──▶ [4 后期成片]
   │                  │                   │                  │
   └ science 模具可跳过 ②（BR-016）        └ 串行锁 1（C-02）   └ 终检（BR-011）
```

| 转换 | 门禁检查（GateKeeper） | 失败返回 | 需求 |
| :--- | :--- | :--- | :--- |
| ① 剧本→资产 | LLM `/api/ps` 为空（keep_alive:0 已生效） | 422 `LLM_NOT_UNLOADED` | BR-002 / AC-04 |
| ② 资产→渲染 | ComfyUI `/free` 成功 + 可用内存 ≥40GB + 磁盘 ≥40GB | 422 `PURGE_INCOMPLETE` / `LOW_MEMORY` | BR-003 / AC-16/20 |
| ③ 渲染→后期 | 所有非 failed 镜 `done`；每条过黑屏检测 | 422 `SHOTS_INCOMPLETE` | BR-006/011 |
| 任意高风险操作 | 二次确认令牌 + 审计写入 | 428 `CONFIRM_REQUIRED` | BR-022 |

**实现要点**：FSM 是纯函数 `can_transition(state, target) -> (bool, reason)`；门禁检查所需数据由 Adapter 注入，便于单测；转换成功后写 `stage` 到 SQLite，并在事件总线广播 `stage.changed`。

### 6.2 快照与回滚（FR-CFG-04/05 / BR-012~015 / AC-09/10）

- **不可变**：`save_snapshot` 计算 `content_hash`，写入 `vNNN.json` 后设置文件只读属性；任何修改都生成新版本。
- **diff**：对两个快照的 `config_json` 做字段级 deep diff，输出变更列表（文案/音色/配色/BGM/留白帧/响度）。
- **A/B 对比**：前端并排渲染两版代表性预览帧 + 绑定成片（FR-OUT-02）。
- **回滚**：只改 `Project.current_snapshot_id` 指针，不删历史（BR-014）。
- **保留策略**（A-06）：默认最近 20 版；`referenced_by_output=true` 的永不删除；清理只针对未标记版本，且需二次确认 + 审计。

### 6.3 单镜重跑（FR-CFG-03 / FR-QUE-04 / AC-08/14）

复用 `night_worker.build_production_dispatcher` 和 `dispatch_shot`，不重写渲染逻辑：

1. 定位目标镜 shot_id，读取 `queue_state.json`。
2. 构造**临时 state**：只含目标镜 + 其 `chain_prev_frame` 依赖的上游 `last_frame_png`（BR-009）。
3. 通过 `WorkerAdapter` 以独立短进程调用 dispatcher（复用 ComfyUI/TTS/Remotion 路由），产物写 `clips/{sid}.mp4`，**不覆盖整片**（AC-08）。
4. 成功后仅更新目标镜的 `status/output/elapsed_sec`，其余 `done` 镜时间戳不变（AC-14）。
5. 全程持有 worker 互斥锁，避免与夜间队列并发（C-02）。

**耗时目标**：单镜试渲染 ≈5s，≤ 整片构建（约 20s）的 1/3（NFR-01）。若实测不达标，降级为「预览帧级」近似反馈并在 UI 标注。

### 6.4 队列启停与断点续传（FR-QUE-01~06）

- **启动**：`GateKeeper.preflight()` 巡检 5 服务（LumenX 用 TCP 探测，FIX-01）+ 磁盘 ≥40GB（独立 `min_disk_gb`，FIX-10）+ 内存基线（BR-020），全 PASS 才拉起 `caffeinate -i -m night_worker.py`。单镜重跑走 `preflight(single_shot=True)`：12GB 阈值且只查 ComfyUI（FIX-06/07）。
- **进度**：worker stdout 逐行解析 + 轮询 `queue_state.json`（SSE 推送，NFR-02 非阻塞）。
- **暂停**：向 caffeinate 进程发 SIGSTOP，当前镜完成后停止提交新任务；恢复发 SIGCONT（FIX-02 实测确认，协作式标志位方案已废弃）。暂停态在 UI 锁定（BR-004）。
- **失败隔离**：沿用现有 `run_queue` 的 `max_retries=2` + failed 不阻塞（BR-006/007）。
- **重置失败镜**：先备份 `queue_state.json` 为 `queue_state.bak.{ts}`（BR-025），再把目标镜改回 `pending`。

### 6.5 清场与内存安全（FR-OPS-03 / BR-001~003 / AC-R01）

三个清场动作做成服务端强制原语，前端只是入口：

| 动作 | 实现 | 校验 |
| :--- | :--- | :--- |
| 卸载 LLM | POST Ollama `/api/generate` `keep_alive:0` | `/api/ps` 返回空数组 |
| 清 ComfyUI | `comfy_free_memory()`（复用） | `vm_stat` 可用内存回落基线 ±3GB 且 ≥40GB |
| 一键全清场 | 顺序执行上述两项 + 确认无 worker 进程 | 汇总 PASS/PARTIAL/FAIL |

清场失败 → 阶段切换 FSM 拒绝（AC-20），事件总线广播 `gate.blocked`。

### 6.6 实时推送（NFR-02）

- 采用 **SSE**（`GET /api/events?project_id=&shot_id=`），服务端 `asyncio.Queue`  fan-out；每连接独立 task。
- 事件类型：`queue.progress` / `shot.done` / `shot.failed` / `stage.changed` / `gate.blocked` / `ops.health`。
- 断线重连：前端 Last-Event-ID 续传；内存环形队列保留最近 500 条防止瞬断丢事件。
- 不用轮询阻塞主线程；不用 WebSocket 降低复杂度（单人本机、单向推送足够）。

### 6.7 路径白名单与安全（NFR-05/06 / BR-023/024）

- `FsGuard` 统一拦截所有路径参数：`resolve()` 后必须在 `~/ai-video-factory` 前缀内，否则拒绝并写审计。
- 权重目录（`h3-metal/MiniMax-H3/**`）标记只读，任何写/删请求直接拒绝。
- 平台仅监听 `127.0.0.1`；不引用任何外部 CDN 字体/脚本；前端资源全部本地打包。

---

## 7. 非功能设计

| 类别 | 设计 | 验证口径 |
| :--- | :--- | :--- |
| 性能 | SSE 推送近实时；单镜重跑 ≤ 整片 1/3 | NFR-01/02；实测记录两次均值 |
| 可靠性 | 状态文件 `.tmp` 原子写；SQLite WAL；中断可续传 | NFR-03；模拟中断重启跳过 done |
| 安全 | 127.0.0.1 + 路径白名单 + 权重只读 + 审计 | NFR-05/06/07；越界写入被拒 |
| 兼容 | 不改 episode/workflow_mapping 结构；幂等导入 | NFR-08；旧文件可直接导入 |
| 可维护 | 模块按层解耦；FR/BR/AC ↔ 模块映射（见 §8） | NFR-10；追踪矩阵完整 |
| 可观测 | 三维日志过滤 + 错误不采样 + 审计 | BR-026 / NFR-07 |
| 视觉 | 终端风：深色底 #0b0f14 / 等宽字体 / 绿 #39d98a | NFR-11；逐页比对原型 |

---

## 8. 需求追踪矩阵（FR → 模块）

| 业务目标 | 功能需求 | HLD 模块 | 验收标准 |
| :--- | :--- | :--- | :--- |
| 缩短反馈环 | FR-CFG-03, FR-QUE-04 | `domain/rerun.py` + `adapters/worker.py` | AC-08, AC-14 |
| 可追溯可回滚 | FR-CFG-04/05, FR-OUT-02 | `domain/snapshot.py` + `api/output.py` | AC-09, AC-10, AC-18 |
| 内存安全 | FR-SCR-03, FR-QUE-06, FR-OPS-03 | `domain/gatekeeper.py` + `adapters/comfy.py` | AC-04, AC-16, AC-20, AC-R01 |
| 操作统一 | FR-PROJ-01~03, FR-QUE-01/02 | `api/projects.py` + `domain/queue_service.py` | AC-01, AC-02, AC-11, AC-12 |
| 资产沉淀 | FR-AST-01~03, FR-CFG-01 | `api/config.py` + `adapters/comfy.py` | AC-05, AC-06 |
| 实时反馈 | NFR-02 | `api/events.py` + EventBus | 页面无卡顿，进度近实时 |
| 安全边界 | NFR-05/06/07 | `adapters/fs_guard.py` + `domain/audit.py` | AC-24 |

---

## 9. 分期实施映射

| 期 | 模块 | 对应 FR | 交付能力 |
| :--- | :--- | :--- | :--- |
| **P0** | L2 projects/config/queue/events + L3 fsm/snapshot/queue_service/rerun/gatekeeper + L4 worker/comfy/tts/fs_guard + L1 对应 5 页 | FR-CFG-03/04/05, FR-QUE-01~06, FR-PROJ-01/03, FR-OPS-03 | 快照 + 单镜重跑 + 队列可视化闭环 |
| **P1** | L2 script/output + L3 post + L4 llm/ffmpeg + L1 剧本/成片页 | FR-SCR, FR-POST, FR-OUT-01~03, FR-AST-01~03 | 完整生产管理 |
| **P2** | L2 ops 全量 + domain/audit 完整化 + FR-SYS-03 | FR-OPS-01~05, FR-SYS-01/03 | 运维治理与备份恢复 |
| **P3** | 时间轴视图、整包预设库、:8899 只读集成 | 非目标项 | 增强 |

---

## 10. 已知权衡与待细化

| 编号 | 权衡 | 当前选择 | 代价 / 后续 |
| :--- | :--- | :--- | :--- |
| T-01 | 队列进度来源 | 轮询 state 文件 + SSE 推送 | 秒级延迟可接受；若需毫秒级再改 worker 主动 emit |
| T-02 | SQLite vs 纯文件 | SQLite 存元数据，文件存生产真相 | 引入 sqlite3（标准库，零依赖）；保留文件可人工排查 |
| T-03 | 暂停机制 | **SIGSTOP/SIGCONT（FIX-02 实测确认）** | ~~协作式标志位优先，SIGSTOP 兜底~~ 已废弃：协作式需改 night_worker 源码（本期不改），实测 SIGSTOP 后 1s 输出冻结、SIGCONT 恢复，直接对 caffeinate 进程发信号；详见实测报告 §2.5 |
| T-04 | 独立 Web 工程 | Vite + 原生 TS（不引 React） | 见 `技术选型.md`；若后续交互复杂可平滑引入框架 |
| T-05 | 端口 9010/9011 | 新段避冲突 | 需写入 platform.json 并在前端构建时注入 API 地址 |
| T-06 | 用户访谈 PARTIAL | 以实测记录作代理 | 若后续有多人同机，按 A-03 恢复角色模块 |

> 本设计不含详细类图、数据库 DDL、接口字段级契约——这些属于详细设计阶段，待概要设计评审通过后展开。
