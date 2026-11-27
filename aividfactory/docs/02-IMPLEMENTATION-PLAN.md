# 02. 一级规划设计及其实施文档（Master Plan & Implementation SOP）

> 本文档为 **aividfactory** 的一级工程实施计划与分阶段操作 SOP，按 `M1 → M5` 顺序推进落地。  
> 相关文档：[01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md) · [03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md) · [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

---

## 1. 一级实施路线图（M1–M5）

遵循 **“先单点算力 ➔ 再内存切换 ➔ 再业务闭环 ➔ 后画质音画 ➔ 终通宵压测”** 的渐进策略。每个 Milestone 必须通过 [03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md) 中的对应红线后，方可进入下一阶段：

| 阶段 | 阶段名称 | 核心目标 | 预计工期 |
| :--- | :--- | :--- | :--- |
| **M1** | 算力底座与硬盘去重 | 编译 `h3-metal`，下载 `Ref2VA` + `FastH3-4step` 并完成软链接去重 | 0.5 天 |
| **M2** | ComfyUI 桥接与内存清场 | 部署 ComfyUI + `wild-h3c-comfyui`，打通 `Ollama → 卸载 → /free → H3` 闭环 | 0.5 天 |
| **M3** | 工作台二开与 30s 样片 | 初始化并改造 `lumenx-comfyui`，跑通模具 C（少儿动画）6 镜头末帧接力 | 1–2 天 |
| **M4** | 本地配音、超分与音画对齐 | 接入本地 TTS 帧对齐、`realesrgan-ncnn-vulkan` 超分与 VideoToolbox 压制 | 1–2 天 |
| **M5** | 科普路由与夜间无人值守 | 接入 Remotion 科普 4:6 混剪与 `caffeinate` 断点续传夜间队列 | 2 天 |

---

## 2. M1 实施：编译 `h3-metal` 与权重去重

### 2.1 前置依赖安装

```bash
xcode-select --install 2>/dev/null || true
brew install ffmpeg
pip3 install -U "huggingface_hub[cli]"
```

### 2.2 一键初始化与下载去重

可使用仓库内置脚本 [setup_m1_h3_metal.sh](../scripts/setup_m1_h3_metal.sh)，或按以下步骤手动执行：

```bash
mkdir -p ~/ai-video-factory && cd ~/ai-video-factory
git clone https://github.com/zuiho-kai/h3-metal.git
cd h3-metal
make -j8

# 1. 下载 FL2VA 完整包（h3.c 强制校验的底座：含共享 Qwen3-VL、Video/Audio VAE 与 FL2VA DiT，~134 GiB）
hf download MiniMaxAI/MiniMax-H3 \
  --local-dir ./MiniMax-H3 \
  --include "FL2VA/*"

# 2. 下载 Ref2VA 主干，并用软链接复用 FL2VA 的共享组件（省 ~72 GiB）
hf download MiniMaxAI/MiniMax-H3 \
  --local-dir ./MiniMax-H3 \
  --include "Ref2VA/transformer/*"

mkdir -p ./MiniMax-H3/Ref2VA
for item in text_encoder tokenizer processor video_vae audio_vae model_index.json; do
  if [ -e "./MiniMax-H3/FL2VA/$item" ] && [ ! -e "./MiniMax-H3/Ref2VA/$item" ]; then
    ln -s "../FL2VA/$item" "./MiniMax-H3/Ref2VA/$item"
  fi
done

# 3. 下载 FastH3 4 步蒸馏 Transformer（~65 GiB）
hf download FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree \
  --local-dir ./MiniMax-H3/FastH3-4step \
  --include "transformer/*"

# 4. 目录识别自检
./h3 --info -d ./MiniMax-H3
```

> 完成后按 [03. 检查验收文档 §2](./03-ACCEPTANCE-CHECKLIST.md#2-m1-验收算力底座与去重) 执行 `verify_m1.sh`。

---

## 3. M2 实施：ComfyUI 桥接与 API 工作流导出

### 3.1 安装 ComfyUI 与 `wild-h3c-comfyui`

```bash
cd ~/ai-video-factory
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI
python3 -m venv .venv && source .venv/bin/activate
pip install --pre torch torchvision torchaudio --index-url https://download.pytorch.org/whl/nightly/cpu
pip install -r requirements.txt

cd custom_nodes
git clone https://github.com/skaiy/wild-h3c-comfyui.git
cd wild-h3c-comfyui && pip install -r requirements.txt
```

### 3.2 节点配置与导出 API JSON

1. 启动 ComfyUI：`H3_VAE_BF16=1 python main.py --listen 127.0.0.1 --port 8188`（确保版本 ≥ 0.18，且 Python ≥ 3.10）。
2. 在 `ComfyUI/custom_nodes/wild-h3c-comfyui/config.json`（参见其 `config.example.json`）中配置：
   - `"h3_binary"`: `"~/ai-video-factory/h3-metal/h3"`（`config.json` 支持 `~` 展开，或填写绝对路径 `$HOME/ai-video-factory/h3-metal/h3`）
   - `"model_dir"`: `"~/ai-video-factory/h3-metal/MiniMax-H3"`
   > 注：原版 `wild-h3c-comfyui` 默认面向 `antirez/h3.c`，如需在节点内使用 `h3-metal` 的 `--fasth3` / `--use-int8-row-fc2`，需为其 `nodes.py` 与 `h3_runner.py` 增加对应参数透传（或直接通过环境变量/预设封装）。
3. 开启 ComfyUI 设置中的 `Enable Dev mode Options`，分别测试并点击 `Save (API Format)` 导出至 `~/ai-video-factory/workflows/`：
   - `h3_fasth3_api.json`：使用 `Wild H3 Text to Video`（`WildH3TextToVideo`）。
   - `h3_ref2va_api.json`：使用 `Wild H3 Reference to Video (Ref2VA)`（`WildH3RefToVideo`，其 `ref_images` 接收经 `ImageBatch` 合并的多张参考图）。

> 完成后按 [03. 检查验收文档 §3](./03-ACCEPTANCE-CHECKLIST.md#3-m2-验收comfyui-桥接与内存清场) 运行 `verify_m2.py`。

---

## 4. M3 实施：工作台二开改造（基于 `lumenx-comfyui`）

### 4.1 初始化原版工程与离线配置

```bash
cd ~/ai-video-factory
git clone https://github.com/brokenmoonbeam/lumenx-comfyui.git
cd lumenx-comfyui
pip install -r requirements.txt
cd frontend && npm install && cd ..
cp .env.example .env
```

参考本仓库 [.env.example](../.env.example)，在 `.env` 中锁定全本地端点与串行视频锁（注意 `lumenx-comfyui` 原版使用 `LLM_MODEL_NAME` 字段名）：

```ini
COMFYUI_BASE_URL=http://127.0.0.1:8188
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_API_KEY=ollama
LLM_MODEL_NAME=qwen3:14b
MAX_VIDEO_CONCURRENCY=1
```

先执行 `./quick_start.sh` 确认原版前后端联调正常。

### 4.2 接入原生 ComfyUI API、H3 工作流映射与核心扩展模块

> **源码级实测注意**：原版 `lumenx-comfyui` 的 `src/models/comfyui_client.py` 对接的是 ZEALMAN 控制面板接口（`/api/workflow/generate`、`/api/workflow/result`、`/api/comfy/upload/file`），并非原生 ComfyUI 接口（`/prompt`、`/history`、`/upload/image`、`/free`）。因此本地部署时需将 `ComfyUIClient` 底层调用替换为原生 ComfyUI REST 接口。

1. **替换工作流映射**：参考 [workflow_mapping.example.json](../config/workflow_mapping.example.json)，将 `config/workflow_mapping.json` 指向 M2 导出的 4 份 API JSON，并核对 `prompt_node_id`、`ref_image_node_ids` 等实际节点 ID。
2. **集成客户端扩展**：将本仓库 [comfyui_client.py](../src/aividfactory/comfyui_client.py) 中的能力合入 `lumenx-comfyui` 的 ComfyUI 客户端：
   - `extract_last_frame()`：提取上一镜末帧作为下一镜 `--ref-image`；
   - `is_black_video()`：`ffmpeg blackdetect` 黑屏兜底校验；
   - `upload_image_to_comfy()`：按顺序上传多张角色定妆照 + 上一镜末帧；
   - `build_ref2va_payload()`：组装多图 Ref2VA 工作流参数；
   - `comfy_free_memory()`：在阶段 A 与阶段 B 之间强制清场，并调大 HTTP 轮询超时时间。
3. **前端模具选择器**：在新建项目表单增加“产品模具”下拉框（`science` / `drama` / `kids`），先以 **模具 C（少儿动画）** 跑通 6 镜头 30 秒闭环。

> 完成后按 [03. 检查验收文档 §4](./03-ACCEPTANCE-CHECKLIST.md#4-m3-验收工作台联动与-30-秒样片闭环) 进行样片验收。

---

## 5. M4 实施：本地配音、动漫超分与硬件压制

### 5.1 部署本地 TTS 与帧档位对齐

1. 本地部署 **Qwen3-TTS** 或 **Fish Speech** 并开放 HTTP 合成接口（配置到 `.env` 的 `TTS_BASE_URL`）。
2. 在后端接入 [audio_service.py](../src/aividfactory/audio_service.py)：调用 `synthesize_and_align()` 生成干声 WAV，按实际秒数 + 0.4s 呼吸留白向上匹配 H3 合法帧档位 `[49, 73, 97, 121]`，反推传给 H3 的 `frames` 参数。

### 5.2 部署独立超分与压制管线

1. 安装基于 Vulkan/Metal 的 **`realesrgan-ncnn-vulkan`**（避免与 PyTorch/H3 抢占统一内存）：
   - 模具 C（少儿动画）/ 模具 B（漫剧）：`-n realesr-animevideov3 -s 2`（或漫剧写实用 `realesrgan-x4plus`）。
2. 接入 [master_render.sh](../scripts/master_render.sh) 执行自动化后期：
   - H3 环境音（`volume=0.12`）+ TTS 人声（`apad=pad_dur=0.3`）+ BGM（`volume=0.08`）三轨混音；
   - `loudnorm=I=-16:TP=-1.5:LRA=11` 响度均衡；
   - `ass` 字幕烧录 + `h264_videotoolbox`（`-b:v 8M -pix_fmt yuv420p`）硬件压制输出。

> 完成后按 [03. 检查验收文档 §5](./03-ACCEPTANCE-CHECKLIST.md#5-m4-验收音画质量与硬件压制) 验证响度与导出速度。

---

## 6. M5 实施：科普 Remotion 分支与夜间队列投产

### 6.1 接入三模具路由器与 Remotion MG 分支

1. 参考 [mold_router.py](../src/aividfactory/mold_router.py) 在总控后端落地路由器：
   - `science` + `motion_graphic`（60%）➔ 调用本地 `npx remotion render ... --fps 24` 直出 1080p；
   - `science` + `h3_video`（40%）➔ 调用 ComfyUI `video_fasth3` 并统一对齐 24fps；
   - `drama` / `kids` + `h3_ref2va` ➔ 分别匹配通用超分/LUT 或动漫超分。
2. 分镜输入结构参考 [episode.example.json](../config/episode.example.json)。

### 6.2 上线断点续传夜间队列

1. 接入 [night_worker.py](../src/aividfactory/night_worker.py)，以 `queue_state.json` 持久化每镜状态（`pending` / `running` / `done` / `failed`），单镜黑屏或异常自动清理内存后重试最多 2 次。
2. 夜间生产启动命令（必须绑定防休眠）：

```bash
caffeinate -i -m python3 -m aividfactory.night_worker 2>&1 | tee -a ./logs/night_$(date +%F).log
```

### 6.3 日常投产工作流（上线后）

- **白天（约 5–10 分钟人工参与）**：准备 `episode.json` ➔ 执行阶段 A 批量生成角色与首帧 ➔ 前端肉眼筛选并重绘崩图 ➔ 点击审核通过并卸载生图模型。
- **夜间（全自动挂机）**：启动 `caffeinate -i -m` 夜间队列串行出片、配音、超分与混音压制。
- **次日早晨**：查看 `logs/night_*.log` 执行报告与输出的 `final_1080p.mp4`。

> 完成后按 [03. 检查验收文档 §6](./03-ACCEPTANCE-CHECKLIST.md#6-m5-验收科普混剪与通宵投产) 完成投产总验收。
