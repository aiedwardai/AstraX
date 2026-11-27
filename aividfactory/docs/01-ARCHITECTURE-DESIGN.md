# 01. 结构设计规划文档（Architecture & Structural Design）

> 本文档定义 **aividfactory** 的业务形态抽象、系统总体架构、核心模块边界、技术选型取舍与存储空间规划。  
> 相关文档：[02. 一级规划与实施](./02-IMPLEMENTATION-PLAN.md) · [03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md) · [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

---

## 1. 设计目标与约束边界

| 维度 | 规划指标 / 约束条件 | 说明 |
| :--- | :--- | :--- |
| **硬件平台** | Apple Silicon（参考配置：M5 Max / 64GB 统一内存） | 纯本地离线运行，无云端推理依赖 |
| **生成分辨率** | 原生 480p（`768×448` / `480×864`）+ 本地超分至 1080p | 兼顾推理速度、64GB 内存红线与最终成片观感 |
| **目标产能** | 日产 **2–5 分钟** 1080p 成片（科普线可达 **5–10 分钟**） | 结合 4 步蒸馏（FastH3）与夜间无人值守队列 |
| **磁盘预算** | **~261 GB** 内置高速 SSD（三模式完整去重方案） | 必装 `FL2VA/*`（~134 GB）+ `Ref2VA/transformer/*`（~62 GB，共享组件软链接省 ~72 GB）+ `FastH3-4step/transformer/*`（~65 GB） |
| **覆盖形态** | 科普视频 / 漫剧短剧 / 少儿动画 | 一套底座支撑三种可插拔业务模具 |

---

## 2. 业务层设计：一套底座，三种“产品模具”

为了最大化本地算力利用率，后端按分镜属性将三种内容形态抽象为三个标准模具：

| 模具标识 | 适用业务 | 镜头生成与路由策略 | 配音与后处理策略 |
| :--- | :--- | :--- | :--- |
| **模具 A（`science`）** | 批量自媒体科普 | **动静 4:6 混剪**：40% 动态关键镜头走 `FastH3`（4 步极速）；60% 信息图解/数据页走本地 **Remotion CLI** | 本地 TTS 统一配音；Remotion 直出 1080p/24fps 跳过超分；H3 镜头轻量锐化并统一 24fps |
| **模具 B（`drama`）** | 漫剧 / 短剧多镜头叙事 | 前置角色卡（三视图 + 标准音色），默认走 **Ref2VA**（角色定妆照 + 上一镜末帧作为 `--ref-image` 接力） | 本地 TTS 角色配音 + H3 环境音（压低至 -18dB）；通用 RealESRGAN 超分 + 电影感调色 LUT |
| **模具 C（`kids`）** | 少儿动画（**首期样板间**） | 低幼绘本 / Q 版 / 3D 粘土风格，锁定 2–3 个固定主角走 480p **Ref2VA** | 本地 TTS 统一配音；**`realesr-animevideov3 -s 2`** 升至 1080p（色块纯正、线条锐利） |

---

## 3. 系统总体架构

### 3.1 技术路线融合（为什么这样搭）

早期评估存在两条路线：
- **路线 1（纯 ComfyUI）**：节点可视化、API 统一，但 PyTorch MPS 跑 33B 视频模型调度损耗大；
- **路线 2（ComfyUI 出图 + `h3.c / h3-metal` CLI）**：纯 C + Metal 吃满 M5 Max 带宽（热启动 480p 49 帧约 18.2 秒），但全靠胶水脚本编排不够直观。

最终选型采用 **“路线 1 + 路线 2 合体 + 现成工作台二开”**：
1. 推理层使用 `zuiho-kai/h3-metal`（原生 Metal 引擎）；
2. 桥接层使用 `skaiy/wild-h3c-comfyui`（将 `h3-metal` 封装为 ComfyUI 节点，保留可视化调试与统一 API）；
3. 业务工作台基于 `brokenmoonbeam/lumenx-comfyui`（Next.js 14 + FastAPI + FFmpeg）进行二开，补齐三模具路由、本地 TTS 对齐与夜间队列。

### 3.2 系统拓扑图

```mermaid
flowchart LR
    UI["Web 工作台前端 (Next.js 14 — lumenx-comfyui)"] --> API["FastAPI 总控后端"]
    API -->|剧本 / 分镜 JSON| LLM["本地 LLM (Ollama / MLX, 用完 keep_alive=0)"]
    API -->|模具 A 60% 图表| Remotion["Remotion CLI (1080p / 24fps)"]
    API -->|生图与视频调度| Comfy["ComfyUI (:8188, /free 清场)"]
    Comfy -->|Wild H3C 节点| H3["h3-metal 原生二进制 (纯 Metal)"]
    API -->|干声合成与帧对齐| TTS["本地 TTS (Qwen3-TTS / Fish Speech)"]
    H3 --> Upscale["realesrgan-ncnn-vulkan (480p -> 1080p)"]
    Upscale --> Mix["FFmpeg 混音 + loudnorm + h264_videotoolbox"]
    Remotion --> Mix
    TTS --> Mix
```

---

## 4. 四阶段数据流与内存解耦结构

由于 64GB 统一内存无法同时常驻 LLM、生图模型（Flux/Qwen-Image）与 MiniMax H3（33B），系统状态机强制按以下四个阶段解耦流转：

1. **输入层（剧本台本）**：本地 LLM（Ollama / MLX）生成标准 `episode.json`（含 `mold`、`render_type`、角色列表、分镜提示词与台词），生成完毕立即发送 `keep_alive: 0` 卸载 LLM。
2. **资产层（阶段 A + 人工卡点）**：ComfyUI 批量生成角色定妆照与关键首帧 ➔ **调用 `POST /free` 彻底卸载生图模型** ➔ 人工在前端花约 3 分钟筛选并局部重绘崩图。
3. **渲染层（阶段 B 夜间队列）**：串行锁死视频并发数为 `1`（`MAX_VIDEO_CONCURRENCY=1`），按 `mold_router` 分发至 ComfyUI（`FastH3` / `Ref2VA` + 末帧提取接力）或 Remotion CLI；每条产出经 `ffprobe` + `ffmpeg blackdetect` 校验，支持 `queue_state.json` 断点续传与 `caffeinate` 防休眠。
4. **后处理层（自动化成片）**：TTS 干声对齐帧档位 ➔ `realesrgan-ncnn-vulkan` 独立进程超分 ➔ `master_render.sh` 三轨混音（人声 + -18dB 环境音 + BGM）、`loudnorm`（-16 LUFS）、字幕烧录与 `h264_videotoolbox` 压制输出 `final_1080p.mp4`。

---

## 5. 目录结构与上游依赖映射

### 5.1 本仓库（`aividfactory/`）结构

```text
aividfactory/
├── config/
│   ├── episode.example.json           # 多模具分镜脚本结构示例
│   └── workflow_mapping.example.json  # ComfyUI Wild H3 节点映射模板
├── docs/
│   ├── 01-ARCHITECTURE-DESIGN.md      # 结构设计规划（本文档）
│   ├── 02-IMPLEMENTATION-PLAN.md      # 一级规划与分步实施手册
│   ├── 03-ACCEPTANCE-CHECKLIST.md     # 验收标准、脚本与检查清单
│   ├── 04-TROUBLESHOOTING-AND-LESSONS.md # 常见问题与防再犯指南
│   └── GITLAB_ARTICLE_GUIDE.md        # GitLab 技术文章写作模板
├── scripts/
│   ├── setup_m1_h3_metal.sh           # M1 编译、权重下载与软链接去重
│   ├── verify_m1.sh                   # M1 算力与防黑屏验收脚本
│   ├── verify_m2.py                   # M2 3 轮内存清场压测脚本
│   └── master_render.sh               # M4 混音、响度均衡与硬件压制脚本
├── src/aividfactory/
│   ├── comfyui_client.py              # 末帧提取、黑屏检测、多图上传、Ref2VA 组装
│   ├── audio_service.py               # 本地 TTS 与帧档位对齐
│   ├── mold_router.py                 # 三模具分流路由
│   └── night_worker.py                # 断点续传夜间队列引擎
└── tests/
    └── test_aividfactory.py           # 核心纯 Python 逻辑单元测试
```

### 5.2 运行时目录规划（本机 SSD `~/ai-video-factory/`）

| 路径 | 内容 | 预估空间 | 备注 |
| :--- | :--- | :--- | :--- |
| `h3-metal/` | 编译后的 `./h3` 与 `h3_shaders.metal` | < 100 MB | 不可单独移走 `./h3` |
| `h3-metal/MiniMax-H3/FL2VA/` | 共享组件（~72.4 GB）+ FL2VA 主干（~61.7 GB） | ~134.2 GB | `h3.c` 强制底座（必下） |
| `h3-metal/MiniMax-H3/Ref2VA/` | Ref2VA 主干（~61.7 GB）+ 软链接复用 `FL2VA` 共享组件 | ~61.7 GB | 角色一致性参考权重（省 ~72.4 GB） |
| `h3-metal/MiniMax-H3/FastH3-4step/` | FastH3 4 步蒸馏 `transformer/` | ~65.3 GB | 4 步极速 T2VA |
| `ComfyUI/` & `lumenx-comfyui/` | ComfyUI（含 `wild-h3c-comfyui`）与工作台 | ~10–15 GB | 含 Python/Node 依赖 |
