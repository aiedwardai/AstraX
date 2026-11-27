# aividfactory — Apple Silicon 纯本地 AI 视频工厂

> 面向 **Apple Silicon（M5 Max / 64GB 统一内存）** 的纯本地离线 AI 视频生产架构、工程实施手册与模块化编排工具包。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![English](https://img.shields.io/badge/lang-English-blue.svg)](./README.en.md)

**aividfactory** 将“剧本分镜 ➔ 角色资产锁定 ➔ 视频生成 ➔ 本地配音与超分 ➔ 硬件编码成片”的离线视频工厂方案整理为可落地的开源工程模板。通过 **ComfyUI** 可视化编排与 **`h3-metal`** 原生 Metal 推理引擎融合，配合本地 **Ollama / MLX**、**Qwen3-TTS / Fish Speech**、**Remotion** 与 **VideoToolbox**，目标在 64GB 统一内存下实现 **日产 2–5 分钟 1080p 成片**（科普动静混剪线可达 **5–10 分钟**）。

> **当前状态**：本子项目包含完整架构设计、M1–M5 工程实施手册、GitLab 技术写作指南、验收脚本、配置模板及 Python 编排模块与单元测试，待在本地硬件环境完成 M1–M5 部署后逐项补齐实测数据。

---

## 核心架构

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

## 64GB 统一内存防坑设计

1. **阶段解耦与内存清场**：严禁 LLM、Flux 生图与 H3 同时驻留内存。Ollama 每次调用后以 `keep_alive: 0` 立即卸载；阶段 A（出图审核）后必须调 ComfyUI `POST /free` 清场，再进入阶段 B（`MAX_VIDEO_CONCURRENCY=1` 串行视频队列）。
2. **权重隔离与软链接去重**：`FL2VA`（首尾帧）与 `Ref2VA`（多模态参考）不能混用；共享组件（约 62 GB）通过软链接去重，推荐 `Ref2VA` + `FastH3-4step` 方案预留约 **140–160 GB** 内置 SSD。
3. **黑屏“假成功”兜底**：每次视频生成后自动经 `ffprobe` 与 `ffmpeg blackdetect` 校验，拦截返回码 0 但全黑的异常切片。
4. **音画帧对齐与夜间防休眠**：根据本地 TTS 实测时长向上匹配 H3 合法帧档位（`[49, 73, 97, 121]`），并使用 `caffeinate -i -m` + `queue_state.json` 保障通宵断点续传。

---

## 目录结构

```text
aividfactory/
├── README.md                          # 中文说明（本文件）
├── README.en.md                       # 英文说明
├── LICENSE                            # MIT 协议
├── .gitignore
├── .env.example                       # 离线环境变量模板
├── pyproject.toml
├── requirements.txt
├── config/
│   ├── episode.example.json           # 多模具分镜脚本示例
│   └── workflow_mapping.example.json  # ComfyUI Wild H3 节点映射模板
├── docs/
│   ├── IMPLEMENTATION_MANUAL.md       # M1–M5 完整工作实施手册
│   └── GITLAB_ARTICLE_GUIDE.md        # GitLab 技术文章写作指南与模板
├── scripts/
│   ├── setup_m1_h3_metal.sh           # M1 编译、权重下载与软链接去重
│   ├── verify_m1.sh                   # M1 算力、峰值 RSS 与防黑屏验收
│   ├── verify_m2.py                   # M2 3 轮 Ollama -> /free -> H3 内存压测
│   └── master_render.sh               # M4 三轨混音、响度均衡与 VideoToolbox 压制
├── src/aividfactory/
│   ├── comfyui_client.py              # 末帧接力、黑屏检测、多图上传、Ref2VA 组装
│   ├── audio_service.py               # 本地 TTS 合成与帧数档位对齐
│   ├── mold_router.py                 # 科普 / 漫剧 / 少儿动画三模具路由器
│   └── night_worker.py                # 断点续传与失败重试夜间队列引擎
└── tests/
    └── test_aividfactory.py           # 核心路由、帧对齐与队列断点续传单元测试
```

---

## M1–M5 里程碑与验收红线

| 阶段 | 核心内容 | 一票否决验收指标（DoD） |
| :--- | :--- | :--- |
| **M1** | 编译 `h3-metal` + 权重软链接去重 | `./h3 --info` 正常；峰值 RSS ≤ 48 GB；0 黑屏（`scripts/verify_m1.sh`） |
| **M2** | ComfyUI + `wild-h3c-comfyui` 桥接 | `Ollama → 卸载 → /free → H3` 连跑 3 轮成功，内存回落基线 ±3 GB（`scripts/verify_m2.py`） |
| **M3** | `lumenx-comfyui` 二开与 30s 样片 | 模具 C 6 镜头主角一致；阶段 A 单图重绘可用；0 黑屏 |
| **M4** | 本地 TTS + 动漫超分 + 硬件压制 | 台词不截断（留白 0.2–0.8s）；响度 `-16 ~ -14 LUFS`；30s 压制 ≤ 15s（`scripts/master_render.sh`） |
| **M5** | Remotion 科普路由 + 夜间队列 | 动静混剪统一 24fps；强杀可断点续传；24 镜通宵衰减 ≤ 20% |

完整命令、脚本说明与操作细节请查阅：[项目工作实施手册](./docs/IMPLEMENTATION_MANUAL.md)。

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
