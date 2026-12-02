# AIVidFactory 后台管理平台 · 设计方案 v0.2（决策已回写）

> 状态：**设计稿，仅供评审，未实施**。  
> 配套可视化原型：`./index.html`（浏览器打开，左侧导航可切换 9 个页面）。  
> 设计依据：本仓库 README / 架构文档 / 使用手册 / 验收文档，以及 2026-11-30 试生产记录（GPU20 三版对比、本地微调台 8899）。

---

## 1. 设计定位

把目前**散落在四个地方**的操作，收拢成一个统一的本地管理平台：

| 现状入口 | 覆盖范围 | 缺口 |
| :--- | :--- | :--- |
| lumenx-comfyui 工作台（:3000 / :8000） | kids / drama 的 R2V 流程 | 控制不了 science 科普信息图，无全局队列、无快照 |
| GPU20 本地微调台（:8899） | science 参数化模板、配置驱动重渲染 | 单项目专用，无版本快照、无单镜重跑、无任务队列 |
| `night_worker.py` CLI | 夜间断点续传队列 | 无可视化、无法暂停/干预、失败镜头要手改 JSON |
| 手工 Shell / `vm_stat` / `curl` | 服务启停、清场、巡检 | 全靠记忆，易漏 `keep_alive=0` 或 `POST /free` 导致 OOM |

**平台定位**：跑在本机（127.0.0.1）的**离线生产控制台**——管项目、管配置、管队列、管资产、管成片、管机器。它不是替代 ComfyUI 的节点编辑器，也不是把四个服务重写，而是在它们之上加一层**编排与治理**。

---

## 2. 设计原则（来自实战经验）

1. **单一配置源**：`episode.json` + `config.json` 是唯一事实来源；每次改动生成不可变快照，成片可追溯到快照。
2. **分层暴露**：90% 的复杂性封进模具/模板，只把 10% 的参数（文案、配色、音色、节奏、留白帧）暴露给使用者。
3. **改完即重跑**：从配置到成片一键贯通；支持**单镜重跑**（20s → 5s 的反馈闭环），不必整片重来。
4. **工序可重跑**：阶段 1/2/3/4 各自可单独重跑，重跑前自动做门禁检查。
5. **快照与 A/B**：v1/v2/v3 并列保存，可对比参数、对比成片、一键回滚。
6. **内存安全强制门禁**：64GB 统一内存下，`LLM → 生图 → H3 → 后期` 四阶段互斥；阶段切换必须显式清场（`keep_alive: 0` / `POST /free`），平台把这条 SOP 变成**不可跳过的按钮与状态校验**。
7. **零云端依赖**：所有数据、日志、成片留在本机；不引入外部账号体系。

---

## 3. 信息架构

```
AIVidFactory 控制台
├── 总览 Dashboard              # 今日产出、服务健康、流水线状态、资源水位
├── 项目管理
│   ├── 项目列表 / 新建向导      # 选模具(science/drama/kids)、贴剧本、生成分镜
│   └── 项目详情                 # 四阶段流水线 + 分镜表 + 门禁 + 快照时间线
├── 生产工作台
│   ├── 阶段 1 · 剧本台          # LLM 生成 episode.json、思维标签清洗、人工校订
│   ├── 阶段 2 · 资产台          # 角色定妆照批量生成 / 筛选 / 局部重绘 / 锁定
│   ├── 阶段 3 · 渲染队列        # 夜间队列、断点续传、单镜重跑、失败隔离
│   └── 阶段 4 · 后期成片        # TTS 对齐、超分、三轨混音、字幕、压制、终检
├── 配置与模板
│   ├── 模具配置                 # 三模具路由规则、帧档位 [49,73,97,121]
│   ├── 模板库                   # Remotion 参数化模板 / H3 提示词预设 / 风格预设
│   ├── 工作流映射               # ComfyUI node_map（seconds_node_id 等）
│   └── 快照与 A/B               # 配置版本、diff、回滚、成片关联
├── 资产库
│   ├── 角色资产                 # 参考图、三视图、锁定状态
│   ├── 音色与音频               # voice_id、BGM、SFX、字幕样式
│   └── 模型与权重               # 261GB 权重目录、软链去重状态、磁盘占用
├── 成片库                       # 成片预览、QC 指标、归档/发布标记
├── 任务中心                     # 全局任务、调度策略、防休眠、重试
├── 系统运维
│   ├── 服务健康                 # :11434/:8188/:8020/:8000/:3000/:8899
│   ├── 资源监控                 # 内存 / swap / 磁盘 / Metal footprint
│   ├── 清场控制                 # 卸载 LLM、ComfyUI /free、内存基线复核
│   └── 日志与验收               # 结构化日志、黑屏/响度/帧率终检
└── 系统设置                     # 路径端口、本地用户与角色、备份恢复
```

---

## 4. 页面与功能规格

| # | 页面 | 核心内容 | 关键交互 |
| :-- | :--- | :--- | :--- |
| P1 | 总览 | 4 个 KPI（今日成片 / 队列成功率 / 可用内存+swap / 磁盘水位）；服务健康条；四阶段流水线概览；最近项目与任务 | 点 KPI 下钻；服务异常直接跳转运维页 |
| P2 | 项目列表 / 新建 | 模具卡片、故事文本输入、生成分镜、目标规格（1080p/24fps） | 新建向导 3 步：选模具 → 贴剧本 → 确认分镜 |
| P3 | 项目详情 | 阶段步进器（含门禁状态）、分镜表（render_type / 帧数 / 状态 / QC）、右侧快照时间线 | 单镜重跑、阶段重跑、快照回滚、导出 episode.json |
| P4 | 渲染队列 | 任务表（镜头、引擎、耗时、重试数、状态）、断点状态文件、进度条 | 启动/暂停队列、单镜重试、失败原因展开；并发锁 1 不可改 |
| P5 | 配置模板台 | 左侧模板列表；中间参数表单；右侧实时预览与版本快照 | 改参数 → 预览 → 保存快照 → 一键构建；参数 diff |
| P6 | 资产库 | 角色卡片（参考图/音色/锁定）、音色与 BGM、模型权重占用条 | 筛选/重绘/锁定角色；查看软链去重状态 |
| P7 | 成片库 | 视频卡片、QC 徽章（无黑屏 / LUFS / 分辨率 / 帧率） | 预览、对比两版、归档、导出 SOP |
| P8 | 系统运维 | 服务卡片（端口/版本/uptime）、资源仪表、清场按钮、日志流 | 一键巡检、启动/停止服务、强制清场（二次确认） |

---

## 5. 核心流程与状态机

### 5.1 项目阶段状态机

```
draft → scripted → assets_locked → rendering → postprocessing → archived
          ↑              ↑              ↑              ↑
       LLM 生成      人工锁定参考图    /free 清场通过后   终检通过
```

- **门禁 G1（进入资产阶段）**：LLM 必须 `keep_alive: 0` 卸载，`/api/ps` 为空。
- **门禁 G2（进入渲染阶段）**：ComfyUI `POST /free` 成功 + 可用内存 ≥ 阈值（默认 40GB）。
- **门禁 G3（进入后期阶段）**：所有镜头 `done` 或显式 `failed` 已隔离；`frames/*_last.png` 与 `queue_state.json` 完好。
- **终检**：`ffprobe` 分辨率/帧率 + `blackdetect=d=1.5:pix_th=0.10` + `ebur128` 响度（-16~-14 LUFS）+ 字幕抽检。

### 5.2 单镜任务状态

`pending → running → done`，异常路径 `running → retrying(≤2) → failed`；任一状态变更原子写入 `queue_state.json`（`.tmp` 替换），重跑自动跳过 `done`，从最近可用末帧接力。

---

## 6. 数据模型（建议）

| 实体 | 关键字段 |
| :--- | :--- |
| `Project` | id, name, mold(science/drama/kids), story, spec(1080p/24fps), stage, created_at |
| `Episode` | id, project_id, fps, characters[], shots[], config_snapshot_id |
| `Shot` | id, index, render_type(h3_video/ref2va/motion_graphic), prompt, dialogue, voice_id, frames, seed, chain_prev_frame, status, last_frame_png, last_error |
| `Asset` | id, type(character/voice/bgm/font/ref_image), path, locked, variant_of |
| `Template` | id, name, mold, kind(参数化 Remotion / 提示词预设 / 工作流), schema, preview |
| `Snapshot` | id, project_id, config_json, parent_id, note, created_at, output_id |
| `Task` | id, project_id, shot_id, engine, state, retries, started_at, duration_sec, log_path |
| `Output` | id, project_id, snapshot_id, path, duration, qc(json), archived |
| `Service` | id, name, port, health_url, state, version, last_check |

存储建议：本地 SQLite（随仓库走）+ 文件快照目录；日志按 `logs/YYYY-MM-DD.log` 落盘，不进数据库。

---

## 7. 接口分组（在现有 FastAPI 总控上扩展）

| 分组 | 示例端点 |
| :--- | :--- |
| 项目 | `GET/POST /api/projects`, `GET /api/projects/{id}`, `POST /api/projects/{id}/stage-purge` |
| 分镜 | `GET /api/projects/{id}/shots`, `PATCH /api/shots/{sid}`, `POST /api/shots/{sid}/rerun` |
| 队列 | `POST /api/queue/start`, `POST /api/queue/pause`, `GET /api/queue/state`, `POST /api/queue/resume` |
| 模板/快照 | `GET /api/templates`, `POST /api/snapshots`, `GET /api/snapshots/{id}/diff`, `POST /api/snapshots/{id}/restore` |
| 资产 | `GET/POST /api/assets`, `POST /api/assets/{id}/relock`, `POST /api/assets/{id}/redraw` |
| 成片/QC | `GET /api/outputs`, `GET /api/outputs/{id}/qc`, `POST /api/outputs/{id}/archive` |
| 运维 | `GET /api/services/health`, `GET /api/system/resources`, `POST /api/system/purge`, `GET /api/logs?tail=200` |

实时性：任务日志与进度用 SSE/WebSocket 推送；其余走 REST。

---

## 8. 权限与部署

- **运行形态**：仅监听 `127.0.0.1`，与现有 5 个服务同机；前端沿用 Next.js 14，后端沿用 FastAPI，不新增云端组件。
- **本地角色**：管理员（全部操作，含清场/服务启停）、制作人（项目/配置/队列/成片）、访客（只读预览）。单人本机使用可默认管理员、免登录。
- **安全边界**：所有外部动作（重跑、清场、服务停止、删除快照）二次确认；路径写入限制在 `~/ai-video-factory` 白名单内。

---

## 9. 分期建议

| 阶段 | 范围 | 完成标准 |
| :--- | :--- | :--- |
| **P0 · 最小闭环** | 总览 + 项目详情四阶段流水线 + 渲染队列 + 配置快照 + 单镜重跑 | 能替代 8899 微调台的大部分日常操作；改配置→快照→重跑→成片可追溯 |
| **P1 · 资产与成片** | 资产库、模板库、成片库与 QC、A/B 对比 | 三模具资产统一管理；终检指标自动落库 |
| **P2 · 运维与治理** | 服务健康、资源监控、清场门禁、日志中心（本地角色仅预留字段） | 一屏看全机器状态；OOM 与漏清场可被提前拦截 |
| **P3 · 增强** | 时间轴视图、整包预设库、任务调度策略、备份恢复 | 多人协作与批量生产准备 |

---

## 10. 决策登记（2026-11-30 已确认）

1. **形态**：**独立平台**，不嵌入 :3000 工作台。
2. **优先级**：**P0 按「快照 + 单镜重跑 + 队列可视化」三件套**落地。
3. **用户**：**单人本机免登录，默认管理员**；本地多角色仅预留字段，本期不实现（可一句话推翻）。
4. **视觉**：**终端风**——深色底、等宽字体、绿色主强调；`index.html` 已切换。

> 详细决策与风险登记见 `requirements/需求评审与风险登记.md`；需求基线见 `requirements/PRD-SRS.md` v1.0。本文件与 `index.html` 均为设计与原型产物，未改动任何现有代码与服务。
