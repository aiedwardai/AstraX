# aividfactory 从头到尾使用手册（User Manual）

> 本手册面向基于 **Apple Silicon（参考实机：M5 Max / 64GB 统一内存 / macOS）** 的纯本地离线 AI 视频工厂，覆盖 **从零环境搭建 ➔ 服务启停 ➔ Web 工作台出片 ➔ 夜间批处理队列 ➔ 超分/配音/混音压制 ➔ 故障排查** 的完整端到端流程。  
> 配套架构与验收文档：[README](../README.md) · [01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md) · [02. 实施手册](./02-IMPLEMENTATION-PLAN.md) · [03. 验收清单](./03-ACCEPTANCE-CHECKLIST.md) · [04. 避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

---

## 目录

1. [硬件、磁盘与端口规划](#1-硬件磁盘与端口规划)
2. [从零环境准备与安装（M1–M5 全量装配）](#2-从零环境准备与安装m1m5-全量装配)
3. [日常启停与服务健康检查](#3-日常启停与服务健康检查)
4. [实战操作一：Web 工作台全流程出片（少儿动画 / 漫剧）](#4-实战操作一web-工作台全流程出片少儿动画--漫剧)
5. [实战操作二：CLI 夜间自动队列与 Remotion 科普混剪](#5-实战操作二cli-夜间自动队列与-remotion-科普混剪)
6. [实战操作三：M4 本地配音、2x 动漫超分与 1080p 混音压制](#6-实战操作三m4-本地配音2x-动漫超分与-1080p-混音压制)
7. [实测性能基准速查（Apple M5 Max + 64GB）](#7-实测性能基准速查apple-m5-max--64gb)
8. [常见故障快速排查](#8-常见故障快速排查)

---

## 1. 硬件、磁盘与端口规划

### 1.1 运行环境要求

- **芯片与内存**：Apple Silicon（推荐 64GB 及以上统一内存；系统需保持 `0 swaps` 稳定运行）。
- **磁盘空间**：建议预留 **≥ 320 GB** 内置 SSD 可用空间：
  - `MiniMax-H3` 三模式权重去重目录：**261 GB**（`FL2VA` 完整基础套件 + `Ref2VA/transformer` + `FastH3-4step/transformer`，其余共享目录通过软链接去重）
  - `Z-Image-Turbo` BF16 生图套件：**~20.7 GB**（`z_image_turbo_bf16.safetensors` 12.31 GB + `qwen_3_4b.safetensors` 8.04 GB + `ae.safetensors` 0.34 GB）
  - `Ollama qwen3:14b` 本地剧本 LLM：**9.3 GB**
  - `Qwen3-TTS-12Hz-0.6B-CustomVoice-bf16`：**2.50 GB**
  - 软件环境与工作区素材缓存：**~25 GB**

### 1.2 本地服务端口规划

| 服务组件 | 默认端口 | 说明 | 若端口被占用 |
| :--- | :---: | :--- | :--- |
| **LumenX Web 前端** | `3000` | Next.js 14 可视化工作台 (`http://127.0.0.1:3000`) | 加 `-p 3001` |
| **LumenX 总控后端** | `8000`（冲突可改 `8001`） | FastAPI 接口与流水线调度 | 改用 `--port 8001`，前端配置 `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001` |
| **ComfyUI 引擎** | `8188` | 原生 REST API 与节点工作流调度 | 同步调整 `.env` 中 `COMFYUI_BASE_URL` |
| **Ollama LLM** | `11434` | `qwen3:14b` OpenAI 兼容接口 (`/v1`) & 卸载接口 | `OLLAMA_HOST=127.0.0.1:11434` |
| **本地 Qwen3-TTS** | `8020` | `mlx-audio` FastAPI 语音合成服务 (`/synthesize`) | 同步调整 `.env` 中 `TTS_BASE_URL` |

---

## 2. 从零环境准备与安装（M1–M5 全量装配）

约定统一工作目录为 `$HOME/ai-video-factory`（以下简称 `~/ai-video-factory`），开源代码仓位于本地 `aividfactory/`。

### 2.1 安装基础系统工具

确认系统已具备以下工具：
- `xcode-select --install`（Clang 与 Apple Frameworks，无需在线下载 Xcode Metal 工具链）
- `python3`（建议通过 `uv` 管理 Python 3.12 独立虚拟环境）
- arm64 原生 `ffmpeg` / `ffprobe`（需包含 `h264_videotoolbox`、`blackdetect`、`ebur128`、`loudnorm`、`ass` 滤镜）
- `Node.js` ≥ 20 与 `npm`
- `Ollama` CLI

验证命令：

```bash
ffmpeg -encoders | grep videotoolbox
ffmpeg -filters | grep -E "blackdetect|ebur128|loudnorm|ass"
node -v && npm -v
ollama --version
```

### 2.2 部署 M1：`h3-metal` 与去重权重（~261 GB）

```bash
mkdir -p ~/ai-video-factory && cd ~/ai-video-factory
# 准备 HuggingFace CLI 虚拟环境（Python 3.12）
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -U "huggingface_hub[cli]" requests

# 编译 h3-metal 并按 FL2VA -> Ref2VA 软链方式下载去重权重
cp /path/to/aividfactory/scripts/setup_m1_h3_metal.sh .
cp /path/to/aividfactory/scripts/verify_m1.sh .
chmod +x setup_m1_h3_metal.sh verify_m1.sh
./setup_m1_h3_metal.sh
./verify_m1.sh
```

> 关键校验：`du -sh ~/ai-video-factory/h3-metal/MiniMax-H3` 应为 **`261G`**，`./h3 --info` 需正常识别 `Apple M5 Max` / `Metal 4: yes`、`FL2VA`、`Ref2VA` 与 `FastH3-4step`。

### 2.3 部署 M2：ComfyUI + `wild-h3c-comfyui` + `Ollama`

1. 拉取并安装 `ComfyUI` 与 `wild-h3c-comfyui`（建议国内环境指定镜像 `-i https://mirrors.aliyun.com/pypi/simple`）：

```bash
cd ~/ai-video-factory
git clone https://github.com/comfyanonymous/ComfyUI.git
uv venv --python 3.12 ComfyUI/.venv
uv pip install --python ComfyUI/.venv/bin/python -i https://mirrors.aliyun.com/pypi/simple -r ComfyUI/requirements.txt pytest

cd ~/ai-video-factory/ComfyUI/custom_nodes
git clone https://github.com/skaiy/wild-h3c-comfyui.git
```

2. 写入 `~/ai-video-factory/ComfyUI/custom_nodes/wild-h3c-comfyui/config.json`（支持 `~` 展开）：

```json
{
  "h3_binary": "~/ai-video-factory/h3-metal/h3",
  "model_dir": "~/ai-video-factory/h3-metal/MiniMax-H3"
}
```

3. 运行节点单测确认 Schema 与命令行拼接正常：

```bash
cd ~/ai-video-factory/ComfyUI
COMFYUI_ROOT="$PWD" .venv/bin/python -m pytest custom_nodes/wild-h3c-comfyui/tests -v
```

> 若使用 `h3-metal` 专属 `--fasth3` 与 `--use-int8-row-fc2` 开关，请确保 `wild-h3c-comfyui/nodes.py` 的 `H3TextToVideo` 与 `_run()` 已透传该参数至 `build_command()`，并在运行时注入环境变量 `H3_VAE_BF16=1`。

4. 拉取本地剧本 LLM（`qwen3:14b`）：

```bash
ollama serve &
ollama pull qwen3:14b
```

5. 导出或创建 API 工作流 JSON 至 `~/ai-video-factory/workflows/`：
   - `h3_fasth3_api.json`（`WildH3TextToVideo`，`fasth3: true`, `steps: 4`, `preset: "precise"`）
   - `h3_fl2va_api.json`（`LoadImage` 首帧 ➔ `WildH3TextToVideo`）
   - `h3_ref2va_api.json`（双 `LoadImage` ➔ `ImageBatch` ➔ `WildH3RefToVideo`）
   - `z_image_t2i_api.json` / `z_image_i2i_api.json`（`UNETLoader` + `CLIPLoader(type="lumina2")` + `VAELoader` + `ModelSamplingAuraFlow(shift=3.0)` + `KSampler(steps=8, cfg=1.0)`）

### 2.4 部署 M3：`Z-Image-Turbo` 与 `lumenx-comfyui` 工作台

1. 下载原生 BF16 生图模型至 ComfyUI（Apple MPS 下避免 FP8 报错）：

```bash
export HF_ENDPOINT=https://hf-mirror.com
mkdir -p ~/ai-video-factory/ComfyUI/models/{diffusion_models,text_encoders,vae}
# 使用 huggingface_hub 下载 Comfy-Org/z_image_turbo 下三件套并链接到对应目录：
# - split_files/diffusion_models/z_image_turbo_bf16.safetensors -> diffusion_models/
# - split_files/text_encoders/qwen_3_4b.safetensors            -> text_encoders/
# - split_files/vae/ae.safetensors                             -> vae/
```

2. 部署 `lumenx-comfyui`：

```bash
cd ~/ai-video-factory
git clone https://github.com/brokenmoonbeam/lumenx-comfyui.git
uv venv --python 3.12 lumenx-comfyui/.venv
uv pip install --python lumenx-comfyui/.venv/bin/python -i https://mirrors.aliyun.com/pypi/simple -r lumenx-comfyui/requirements.txt

cd ~/ai-video-factory/lumenx-comfyui/frontend
npm install --registry=https://registry.npmmirror.com
```

3. 配置 `~/ai-video-factory/lumenx-comfyui/.env`：

```env
COMFYUI_BASE_URL=http://127.0.0.1:8188
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_API_KEY=ollama
LLM_MODEL_NAME=qwen3:14b
MAX_VIDEO_CONCURRENCY=1
TTS_BASE_URL=http://127.0.0.1:8020/synthesize
WORKFLOW_MAPPING_FILE=~/ai-video-factory/lumenx-comfyui/config/workflow_mapping.json
```

> 若宿主机 `8000` 端口被其他程序占用，可在 `~/ai-video-factory/lumenx-comfyui/frontend/.env.local` 中写入 `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001`，并以 `--port 8001` 启动后端。

### 2.5 部署 M4：本地 `Qwen3-TTS` 与 `Real-ESRGAN`

1. 安装 `mlx-audio` 独立环境并拉取语音权重：

```bash
cd ~/ai-video-factory
uv venv --python 3.12 .venv-tts
uv pip install --python .venv-tts/bin/python -i https://mirrors.aliyun.com/pypi/simple mlx-audio fastapi uvicorn soundfile
HF_ENDPOINT=https://hf-mirror.com .venv/bin/hf download mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-bf16 \
  --local-dir ~/ai-video-factory/models/qwen3-tts-0.6b-customvoice
```

2. 下载 macOS Vulkan/Metal 版 `realesrgan-ncnn-vulkan`（含 `realesr-animevideov3` 等模型）：

```bash
mkdir -p ~/ai-video-factory/tools/realesrgan && cd ~/ai-video-factory/tools/realesrgan
curl -fL "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip" -o realesrgan.zip
unzip -o realesrgan.zip && chmod +x realesrgan-ncnn-vulkan
ln -sf "$PWD/realesrgan-ncnn-vulkan" ~/.local/bin/realesrgan-ncnn-vulkan
```

> 注意：仓库提供的 [upscale_realesrgan.sh](../scripts/upscale_realesrgan.sh) 已内置符号链接追踪逻辑，会自动定位真实 `models/` 目录，不会因通过 `~/.local/bin` 软链调用而段错误崩溃。

### 2.6 部署 M5：本地 `Remotion` 科普 MG 工程

```bash
mkdir -p ~/ai-video-factory/remotion-mg && cd ~/ai-video-factory/remotion-mg
npm install --registry=https://registry.npmmirror.com remotion @remotion/cli react react-dom
```

> 离线小技巧：若本机已安装 Google Chrome（`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`），`night_worker` 渲染 `Remotion` 时会自动附加 `--browser-executable`，无需在线下载 Chrome Headless Shell。

---

## 3. 日常启停与服务健康检查

### 3.1 启动全部 5 个本地服务

建议按以下顺序在 5 个后台标签页或 `nohup` 中启动（日志均写入 `~/ai-video-factory/logs/`）：

```bash
mkdir -p ~/ai-video-factory/logs

# 1. 启动 Ollama（:11434）
ollama serve > ~/ai-video-factory/logs/ollama.log 2>&1 &

# 2. 启动 ComfyUI（:8188，注意附加 ~/.local/bin 与 H3_VAE_BF16=1）
(
  cd ~/ai-video-factory/ComfyUI
  PATH="$HOME/.local/bin:$PATH" H3_VAE_BF16=1 \
    .venv/bin/python main.py --listen 127.0.0.1 --port 8188 --use-split-cross-attention \
    > ~/ai-video-factory/logs/comfyui.log 2>&1
) &

# 3. 启动本地 Qwen3-TTS HTTP 服务（:8020）
(
  cd ~/ai-video-factory/tools
  ~/ai-video-factory/.venv-tts/bin/python -m uvicorn tts_server:app --host 127.0.0.1 --port 8020 \
    > ~/ai-video-factory/logs/tts_server.log 2>&1
) &

# 4. 启动 LumenX 总控后端（默认 8000；若被占用则用 8001）
API_PORT=8000
if lsof -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then API_PORT=8001; fi
(
  cd ~/ai-video-factory/lumenx-comfyui
  set -a && source .env && set +a
  .venv/bin/python -m uvicorn src.apps.comic_gen.api:app --host 127.0.0.1 --port "$API_PORT" \
    > ~/ai-video-factory/logs/lumenx_backend.log 2>&1
) &

# 5. 启动 LumenX 前端工作台（:3000）
(
  cd ~/ai-video-factory/lumenx-comfyui/frontend
  npm run dev -- -p 3000 > ~/ai-video-factory/logs/lumenx_frontend.log 2>&1
) &
```

### 3.2 一键检查所有服务是否健康

```bash
for item in \
  "Ollama|http://127.0.0.1:11434/api/tags" \
  "ComfyUI|http://127.0.0.1:8188/system_stats" \
  "Qwen3-TTS|http://127.0.0.1:8020/health" \
  "LumenX-API|http://127.0.0.1:${API_PORT:-8000}/openapi.json" \
  "LumenX-Web|http://127.0.0.1:3000"; do
  name="${item%%|*}"; url="${item#*|}"
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 "$url" || true)
  echo "$name -> HTTP $code ($url)"
done
```

全部输出 `HTTP 200` 后，浏览器访问 **`http://127.0.0.1:3000`** 即可进入工作台。

---

## 4. 实战操作一：Web 工作台全流程出片（少儿动画 / 漫剧）

适用于 **模具 C（少儿动画 `kids`）** 与 **模具 B（漫剧 `drama`）**，标准工作流遵循 **"白天 5–10 分钟人工把关（阶段 A）➔ 一键清场（`/stage-purge`）➔ 全自动视频切片生成（阶段 B）"**：

### 步骤 1：新建项目与选择模具
1. 打开 `http://127.0.0.1:3000` ➔ 点击 **新建项目**。
2. 选择工作流模式：**`R2V`**，在 **Product Mold（产品模具）** 下拉框选择 **`kids`**（少儿动画）或 **`drama`**（漫剧）。
3. 粘贴剧本故事，后端会自动调用本地 `qwen3:14b` 抽取角色设定、场景列表，并拆分为多镜分镜脚本与对白。

### 步骤 2：阶段 A — 批量生成角色资产与局部返工
1. 在角色面板触发批量生图（底层调用 ComfyUI `z_image_t2i` / `z_image_i2i`，单张约 10s）。
2. 检查每个角色定妆照（正视图/全身照）：若某张构图崩坏或风格不符，仅针对该角色触发**局部重绘**生成新变体，不会影响其他已锁定角色。
3. 锁定每个主角的标准参考图（例如主角 1 小黄鸭 + 主角 2 小松鼠）。

### 步骤 3：阶段切换清场（⚠️ 防内存溢出关键操作）
在开始批量生成视频前，**必须释放 Ollama 与阶段 A 生图模型占用的统一内存**：

```bash
curl -X POST "http://127.0.0.1:${API_PORT:-8000}/projects/<你的_project_id>/stage-purge"
```

返回 `{"ollama_unloaded": true, "comfyui_freed": true}` 后再进入阶段 B，确保 64GB 内存留给 `MiniMax-H3` 独占运行。

### 步骤 4：阶段 B — 首尾帧接力批量生成视频（`MAX_VIDEO_CONCURRENCY=1`）
- 第 1 镜将 `[角色 1 图, 角色 2 图]` 传入 `WildH3RefToVideo`（在提示词中以 `<Picture 1>`、`<Picture 2>` 引用）；
- 第 2–N 镜自动抽取上一镜末帧 `extract_last_frame()`，并以 `[主角色固定图, 上一镜末帧]` 作为 `Ref2VA` 双参考接力，确保服装、配饰与画风连贯；
- 每条生成后自动经 `is_black_video()` 检测黑屏，发现异常立即清理并自动重试。

---

## 5. 实战操作二：CLI 夜间自动队列与 Remotion 科普混剪

适用于 **模具 A（科普动静 4:6 混剪 `science`）**，或需要整夜连续产出的长批处理任务（24 镜 / 2 分钟以上成片量）。

### 步骤 1：准备分镜脚本与节点映射
参考配置模板 [episode.example.json](../config/episode.example.json) 与 [workflow_mapping.example.json](../config/workflow_mapping.example.json)：
- 科普动态镜头设置 `"render_type": "h3_video"`（自动分流 `FastH3` 4 步蒸馏）；
- 科普静态图表/文字解说页设置 `"render_type": "motion_graphic"` 并传入 `"props": {"title": "...", "subtitle": "..."}`（自动分流本地 **Remotion** 直出 1080p / 24fps）。

### 步骤 2：挂载防休眠命令启动夜间队列

```bash
cd /path/to/aividfactory
mkdir -p ./logs ./output

caffeinate -i -m env PYTHONPATH=src \
  ~/ai-video-factory/ComfyUI/.venv/bin/python -m aividfactory.night_worker \
  --episode ~/ai-video-factory/logs/my_episode.json \
  --state ~/ai-video-factory/logs/queue_state.json \
  --mapping ~/ai-video-factory/workflows/workflow_mapping.json \
  --comfy-url http://127.0.0.1:8188 \
  --tts-url http://127.0.0.1:8020/synthesize \
  --remotion-dir ~/ai-video-factory/remotion-mg \
  --output-dir ~/ai-video-factory/logs/out_batch \
  2>&1 | tee -a "./logs/night_$(date +%F).log"
```

### 步骤 3：断点续传与异常处理
- 每完成 1 镜都会原子刷新 `--state` 指向的 `queue_state.json`。
- 如遇 `Ctrl+C`（`SIGINT`）中断、断电或单镜异常：
  - 单镜黑屏/报错会自动执行 `/free` 清场并最多重试 2 次，超限后记为 `failed` 并跳过，**不会阻塞整条夜间队列**；
  - 再次执行完全相同的启动命令（保留原 `--state` 文件），`night_worker` 会跳过全部 `"status": "done"` 的镜头（原输出文件不被覆盖），直接从中断镜头接续跑完。

---

## 6. 实战操作三：M4 本地配音、2x 动漫超分与 1080p 混音压制

### 6.1 本地 TTS 配音与帧数档位对齐

当需要确保角色配音说完后保留 `0.2s–0.8s` 自然呼吸感时，先合成干声再反推 H3 生成帧数（合法档位 `[49, 73, 97, 121]`）：

```python
from aividfactory.audio_service import synthesize_and_align

info = synthesize_and_align(
    tts_url="http://127.0.0.1:8020/synthesize",
    text="早上好，树洞旁有松果！",
    voice_id="longxiaochun",   # 支持 longxiaochun / longyue / longcheng / longshu 或 Qwen3-TTS 原生音色名
    out_wav="line_01.wav",
)
# 返回例：{'wav_path': 'line_01.wav', 'audio_sec': 3.52, 'target_frames': 97}
```

### 6.2 Real-ESRGAN 2x 动漫/写实超分

使用 [upscale_realesrgan.sh](../scripts/upscale_realesrgan.sh) 将原生 `768×448` 切片超分并对齐到 `1920×1080 / 24fps`：

```bash
# 少儿动画 / 漫剧卡通：realesr-animevideov3（2x）
./scripts/upscale_realesrgan.sh clip_480p.mp4 clip_1080p.mp4 realesr-animevideov3 2

# 写实风格备选模型：realesrgan-x4plus
./scripts/upscale_realesrgan.sh clip_480p.mp4 clip_1080p.mp4 realesrgan-x4plus 2
```

### 6.3 三轨混音、响度均衡与硬件压制成片

准备好拼接后的 1080p 无配音视频、对白音轨 `tts.wav`、背景音乐 `bgm.mp3` 与 `STHeiti` 字体风格的 ASS 字幕文件 `subtitles.ass` 后，执行 [master_render.sh](../scripts/master_render.sh)：

```bash
./scripts/master_render.sh upscaled_30s.mp4 tts_30s.wav bgm.mp3 subtitles.ass final_1080p.mp4

# 校验输出视频全片响度（应落在 -16 ~ -14 LUFS）与零黑屏
ffmpeg -i final_1080p.mp4 -af ebur128 -f null - 2>&1 | grep -A 4 "Integrated loudness"
ffmpeg -i final_1080p.mp4 -vf "blackdetect=d=1.5:pix_th=0.10" -an -f null -
```

---

## 7. 实测性能基准速查（Apple M5 Max + 64GB）

以下数据均来自本机实测验收结果（详见 [03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md)）：

| 环节 | 实测耗时 / 指标 | 说明 |
| :--- | :--- | :--- |
| **`FastH3`（4 步蒸馏，768×448）** | 冷启 `43.52s–48.35s` / 热启 **`25.08s`** | 峰值 RSS `9.80 GB`（Metal footprint `21.31 GiB`），`0 swaps` |
| **`Ref2VA`（5s 121 帧，双参考图）** | **`144.5s–144.6s` / 镜** | 2s（49 帧）ComfyUI 端到端实测 `72.2s` |
| **`Z-Image-Turbo BF16` 生图** | 冷启 `30.1s–36.3s` / 热启 **`10.0s`** | 支持文生图 & 图生图参考重绘 |
| **`Ollama qwen3:14b` 剧本解析** | `9.4s–24.7s` | 自动过滤 `<think>` 标签，`keep_alive: 0` 秒级卸载 |
| **`Qwen3-TTS-12Hz-0.6B` 合成** | 热启 **`0.75s` / 句** | 冷启含权重加载约 `6.55s` |
| **`realesr-animevideov3 -s 2` 超分** | 56 帧 `4.53s` / 30s（744 帧）**`54.64s`** | Vulkan/MoltenVK 独立运行，不占 PyTorch 内存 |
| **`Remotion` MG 渲染（1080p / 24fps）** | **`5.3s–5.7s` / 镜**（72 帧） | 复用了本机 Google Chrome，100% 离线 |
| **`VideoToolbox` 1080p 硬件压制** | 30s 成片 **`1.79s–2.30s`**；2 分钟成片 **`5.68s`** | `h264_videotoolbox -b:v 8M`，实测响度 `-15.8 ~ -15.3 LUFS` |
| **24 镜 × 5 秒通宵耐力队列** | 总耗时 `26.7 分钟`，**`24/24`（100% 成功）** | 第 1 镜 `66.5s` vs 第 24 镜 `68.4s`（衰减仅 **`2.86%`**） |

---

## 8. 常见故障快速排查

| 故障现象 | 常见原因 | 解决方案 |
| :--- | :--- | :--- |
| LumenX 后端报 `Address already in use (8000)` | 本机已有服务（如其他 AI 助手进程）占用 `8000` | 启动参数改 `--port 8001`，并在 `frontend/.env.local` 配置 `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001` 重启前端 |
| macOS 烧录中文字幕出现方块或报 `PingFangUI.ttc` 无权限 | 新版 macOS 保护系统 `PingFang` 字体目录 | 在 ASS 中改用 `Style: Default,STHeiti,...`，并确保 [master_render.sh](../scripts/master_render.sh) 已带 `:fontsdir=/System/Library/Fonts` |
| `realesrgan-ncnn-vulkan` 退出码 `139`（Segmentation fault） | 经 `~/.local/bin` 软链接运行导致 `-m` 找到空目录 | 直接使用已修复软链解析的 [upscale_realesrgan.sh](../scripts/upscale_realesrgan.sh) |
| ComfyUI 调用 `WildH3` 忽略 `--fasth3` 或黑屏 | `_run()` 未透传参数或未开启 VAE BF16 | 确保 `H3_VAE_BF16=1` 并同步修补 `wild-h3c-comfyui/nodes.py` |
| 短文案纯黑底 Remotion 卡片触发 `blackdetect` 重试 | `pix_th=0.10` 将极暗纯色屏判为黑屏 | 使用中深蓝/渐变背景面板（亮度高于 `0.10` 阈值） |
| 整片混合静默停顿后响度偏低（`-16.7 LUFS`） | `loudnorm=I=-16` 在多段间隔后积分偏低 | 使用已调优的 `loudnorm=I=-15` 参数（实测稳定 `-15.8 ~ -15.3 LUFS`） |

更多深层原理与排错案例请查阅 [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)。
