# aividfactory — Apple Silicon 纯本地 AI 视频工厂

> 面向 **Apple Silicon（M5 Max / 64GB 统一内存）** 的纯本地离线 AI 视频生产架构、工程实施手册与模块化编排工具包。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![English](https://img.shields.io/badge/lang-English-blue.svg)](./README.en.md)

**aividfactory** 将“剧本分镜 ➔ 角色资产锁定 ➔ 视频生成 ➔ 本地配音与超分 ➔ 硬件编码成片”的离线视频工厂方案整理为可落地的开源工程模板。通过 **ComfyUI** 可视化编排与 **`h3-metal`** 原生 Metal 推理引擎融合，配合本地 **Ollama / MLX**、**Qwen3-TTS / Fish Speech**、**Remotion** 与 **VideoToolbox**，目标在 64GB 统一内存下实现 **日产 2–5 分钟 1080p 成片**（科普动静混剪线可达 **5–10 分钟**）。

> **当前状态**：✅ 已在 **Apple M5 Max + 64GB 统一内存** 本机完成 **M1–M5 全量实机部署与验收**（含 `24×5s` 通宵稳态压测 `100%` 成功、第 24 镜耗时衰减仅 `2.86%`、6 镜头 30s 少儿样片与 10 镜科普混剪 0 黑屏），详实指标见 [03. 检查验收标准](./docs/03-ACCEPTANCE-CHECKLIST.md)。

---

## 核心文档体系（使用手册 + 4 大工程模块）

| 模块 | 文档 | 核心内容 |
| :--- | :--- | :--- |
| **0. 从头到尾使用手册** | [USER-MANUAL.md](./docs/USER-MANUAL.md) | 从环境准备、编译下载、服务启停到 Web 工作台 / CLI 夜间出片与混音压制的端到端操作指南 |
| **0+. 系统维护手册** | [MAINTENANCE-MANUAL.md](./docs/MAINTENANCE-MANUAL.md) | 日常巡检、内存与缓存清理、软链接核查、断点状态维护、升级回归与故障应急 SOP |
| **1. 结构设计规划** | [01-ARCHITECTURE-DESIGN.md](./docs/01-ARCHITECTURE-DESIGN.md) | 业务模具抽象（科普/漫剧/少儿）、总体架构、四阶段解耦与目录/空间规划 |
| **2. 一级规划与实施** | [02-IMPLEMENTATION-PLAN.md](./docs/02-IMPLEMENTATION-PLAN.md) | M1–M5 一级路线图、编译/去重/二开/TTS/Remotion/夜间队列分步实施 SOP |
| **3. 检查验收标准** | [03-ACCEPTANCE-CHECKLIST.md](./docs/03-ACCEPTANCE-CHECKLIST.md) | M1–M5“一票否决”验收红线、验收命令清单、可勾选检查表与本机实测记录表 |
| **4. 问题复盘与避坑** | [04-TROUBLESHOOTING-AND-LESSONS.md](./docs/04-TROUBLESHOOTING-AND-LESSONS.md) | 内存 OOM、黑屏假成功、权重去重、macOS CoreText 字体、软链接段错误等 21 类实战避坑经验（含实施期新增 5 项） |
| **5. 研发流程与交付物对照** | [05-研发流程与交付物对照表.md](./docs/05-研发流程与交付物对照表.md) | 通用 7 阶段研发流程 × 本项目交付物映射（34 项，齐备率 ~74%）；瀑布/敏捷/硬件三种模式裁剪建议 |
| **6. 本机离线控制台** | [admin-platform/README.md](./admin-platform/README.md) | FastAPI + Vite 9 页工作台；一键重跑、队列编排、备份恢复、快照清理、预览缓存；25 项 HTTP 冒烟全 PASS |
| **7. 流程合规性检查** | [06-流程合规性检查报告.md](./docs/06-流程合规性检查报告.md) | 依据 7 阶段流程核验 22 份文档 + 36 端点；9 项发现（5 项已修正、4 项待决策） |

另附：[GitLab 技术文章写作指南与模板](./docs/GITLAB_ARTICLE_GUIDE.md) · [遗留问题闭环与缺陷复盘](./admin-platform/tests/遗留问题闭环与缺陷复盘.md) · [后台管理平台设计全链路](./output/admin-platform-design/DESIGN.md)

---

## 核心架构速览

```mermaid
flowchart LR
    UI["Web 工作台 (Next.js 14 / lumenx-comfyui)"] --> API["FastAPI 总控后端"]
    API -->|剧本/分镜| LLM["Ollama / MLX (keep_alive: 0 卸载)"]
    API -->|科普静态 60%| Remotion["Remotion CLI (1080p / 24fps)"]
    API -->|生图与视频| Comfy["ComfyUI (/free 清场)"]
    Comfy -->|Wild H3C 节点| H3["h3-metal (纯 Metal 引擎)"]
    API -->|配音| TTS["本地 TTS (Qwen3-TTS / Fish Speech)"]
    H3 --> Post["realesrgan-ncnn-vulkan + FFmpeg videotoolbox"]
    Remotion --> Post
    TTS --> Post
```

### 一套底座，三种“产品模具”

| 模具 | 产品形态 | 分镜生成与路由策略 | 超分与后处理策略 |
| :--- | :--- | :--- | :--- |
| **模具 A (`science`)** | 批量自媒体科普 | **40% `FastH3`** 动态镜头 + **60% Remotion** 信息图解动效 | Remotion 直出 1080p/24fps；H3 片段轻量锐化并统一 24fps |
| **模具 B (`drama`)** | 漫剧 / 短剧 | 角色定妆照 + **Ref2VA** + 上一镜末帧接力 | 通用 RealESRGAN 超分 + 电影感调色 LUT |
| **模具 C (`kids`)** | 少儿动画（**首期样板间**） | 480p 绘本/3D 粘土风 + 固定主角资产走 **Ref2VA** | `realesr-animevideov3 -s 2` 升至 1080p |

---

## 目录结构

```text
aividfactory/
├── README.md                              # 中文说明（本文件）
├── README.en.md                           # 英文说明
├── LICENSE                                # MIT 协议
├── .gitignore
├── .env.example                           # 离线环境变量模板
├── pyproject.toml
├── requirements.txt
├── config/
│   ├── episode.example.json               # 多模具分镜脚本示例
│   └── workflow_mapping.example.json      # ComfyUI Wild H3 节点映射模板
├── docs/
│   ├── USER-MANUAL.md                     # 从头到尾使用手册（端到端操作指南）
│   ├── MAINTENANCE-MANUAL.md              # 系统维护手册（巡检、清理、升级与故障 SOP）
│   ├── 01-ARCHITECTURE-DESIGN.md          # 模块 1：结构设计规划
│   ├── 02-IMPLEMENTATION-PLAN.md          # 模块 2：一级规划与实施手册
│   ├── 03-ACCEPTANCE-CHECKLIST.md         # 模块 3：检查验收文档
│   ├── 04-TROUBLESHOOTING-AND-LESSONS.md  # 模块 4：问题复盘与避坑指南
│   └── GITLAB_ARTICLE_GUIDE.md            # GitLab 技术文章写作模板
├── scripts/
│   ├── setup_m1_h3_metal.sh               # M1 编译、权重下载与软链接去重
│   ├── verify_m1.sh                       # M1 算力、峰值 RSS 与防黑屏验收
│   ├── verify_m2.py                       # M2 3 轮 Ollama -> /free -> H3 内存压测
│   ├── upscale_realesrgan.sh              # M4 Vulkan/Metal 2x 超分与软链解析封装
│   └── master_render.sh                   # M4 三轨混音、响度均衡与 VideoToolbox 压制
├── src/aividfactory/
│   ├── comfyui_client.py                  # 末帧接力、黑屏检测、多图上传、Ref2VA 组装
│   ├── audio_service.py                   # 本地 TTS 合成与帧数档位对齐
│   ├── mold_router.py                     # 科普 / 漫剧 / 少儿动画三模具路由器
│   └── night_worker.py                    # 断点续传与失败重试夜间队列引擎
└── tests/
    └── test_aividfactory.py               # 核心路由、帧对齐与队列断点续传单元测试
```

---

## 本地校验与单元测试

```bash
python3 -m unittest discover -s tests -v
```

---

## 上游开源致谢

- 底层推理引擎：[`zuiho-kai/h3-metal`](https://github.com/zuiho-kai/h3-metal)（基于 `antirez/h3.c`）
- ComfyUI 节点桥接：[`skaiy/wild-h3c-comfyui`](https://github.com/skaiy/wild-h3c-comfyui)
- 工作台前后端底座：[`brokenmoonbeam/lumenx-comfyui`](https://github.com/brokenmoonbeam/lumenx-comfyui)
- 流水线与工作流参考：`BitraAI/ai-film-director`、`ZC89757/story-claw`、`janishar/h3c-studio`、`rookiestar28/MiniMaxH3-Studio`
