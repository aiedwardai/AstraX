# AIVidFactory 项目工作实施手册（Apple Silicon 纯本地版）

> **适用环境**：Apple M5 Max + 64GB 统一内存（macOS，纯本地离线运行）  
> **参考来源**：[Gemini 方案讨论归档](https://share.gemini.google/0dGouRT9zOjS)  
> **目标产能**：480p 原生生成 + 本地超分至 1080p，日产 **2–5 分钟** 成片（科普动静混剪线可达 **5–10 分钟**）

---

## 1. 项目总览与整体架构

### 1.1 业务目标与三套“产品模具”

本项目以一套纯本地推理与调度底座，支撑三类视频形态的可插拔生产：

| 模具标识 | 产品形态 | 分镜生成与路由策略 | 配音与后处理策略 |
| :--- | :--- | :--- | :--- |
| **模具 A (`science`)** | 批量自媒体科普 | **动静 4:6 混剪**：40% 关键动态镜头走 `FastH3`（4 步极速）；60% 信息图解/数据文字页走本地 **Remotion CLI** | 本地 TTS 统一配音 + 字幕烧录；Remotion 直出 1080p/24fps 跳过超分，H3 片段轻量锐化并统一 24fps |
| **模具 B (`drama`)** | 漫剧 / 短剧 | 前置角色卡 + 音色样本，默认走 **Wild H3 Ref2VA**（自动注入出场角色定妆照 + 上一镜末帧接力） | 本地 TTS 角色配音 + H3 环境音（压低至 -18dB）；通用 RealESRGAN 超分 + 电影感调色 LUT |
| **模具 C (`kids`)** | 少儿动画（**首期样板间**） | 锁定 2–3 个固定卡通/绘本/3D 粘土风主角，走 480p **Wild H3 Ref2VA** | 本地 TTS 统一配音；**`realesr-animevideov3 -s 2`** 升至 1080p（色块纯正、线条锐利） |

### 1.2 系统技术架构

本方案融合了 **ComfyUI 可视化编排** 与 **原生 Metal C 引擎极速推理**：

```text
┌───────────────────────────────────────────────────────────────────┐
│  Web 工作台前端 (Next.js 14 — 基于 lumenx-comfyui 界面 + 模具/队列)   │
└───────────────────────────────┬───────────────────────────────────┘
                                │ REST / WebSocket
┌───────────────────────────────▼───────────────────────────────────┐
│  总控后端 (FastAPI — lumenx-comfyui 二开)                           │
│  ├─ 剧本/分镜：本地 OpenAI 兼容接口 (Ollama / LM Studio / MLX)       │
│  ├─ 模具路由器：漫剧/少儿 ──▶ ComfyUI(H3) │ 科普静态页 ──▶ Remotion  │
│  ├─ 配音服务：本地 TTS API (Qwen3-TTS / Fish Speech)                │
│  └─ 串行任务队列：单任务锁 + 断点续传 + FFmpeg 混音/超分/硬件压制     │
└───────────────┬───────────────────────────────┬───────────────────┘
                │ HTTP/WS API (8188)            │ CLI Subprocess
┌───────────────▼───────────────┐   ┌───────────▼───────────────────┐
│  ComfyUI (本地 Apple Silicon)  │   │  Remotion / FFmpeg / 超分服务  │
│  ├─ 生图：Flux / Qwen-Image    │   │  ├─ 科普信息图/数据卡片动画     │
│  └─ 视频：Wild H3C 节点 ───────┼──▶│  └─ realesrgan-ncnn-vulkan     │
└───────────────┬───────────────┘   └───────────────────────────────┘
                │ subprocess 桥接
┌───────────────▼───────────────┐
│  h3-metal 二进制引擎 (纯 Metal) │  ◀── 吃满 M5 Max 带宽 + FastH3 4步
└───────────────────────────────┘
```

### 1.3 上游开源复用清单

| 组件层级 | 开源项目（GitHub） | 在本项目中的职责 |
| :--- | :--- | :--- |
| 底层推理引擎 | `zuiho-kai/h3-metal`（基于 `antirez/h3.c`） | 纯 C + Metal 推理核心，支持 FastH3 4 步蒸馏、块稀疏注意力、M5 Max int8 TensorOps |
| ComfyUI 桥接 | `skaiy/wild-h3c-comfyui` | 将 `h3-metal` 封装为 ComfyUI 节点，支持文生视频、首尾帧及最多 9 图 + 1 音频的 Ref2VA |
| 工作台底座 | `brokenmoonbeam/lumenx-comfyui` | 提供 Next.js 14 + FastAPI + ComfyUI 客户端 + 6 阶段生产框架，作为二开基础 |
| 流水线参考 | `BitraAI/ai-film-director` / `ZC89757/story-claw` | 参考角色资产库、跨镜校验与 Remotion MG 动画模板 |
| 工作流/去重参考 | `janishar/h3c-studio` / `rookiestar28/MiniMaxH3-Studio` | 参考权重软链接去重法、结构化提示词校验与长视频分段规划 |

---

## 2. 目录规划与磁盘预算

### 2.1 工作根目录规划

建议在高速内置 SSD 上建立统一根目录 `~/ai-video-factory/`：

```text
~/ai-video-factory/
├── h3-metal/                     # 原生 Metal 引擎编译目录（勿单独挪走 ./h3）
│   ├── h3                        # 编译产物，运行时需读取同目录 h3_shaders.metal
│   ├── h3_shaders.metal
│   ├── MiniMax-H3/
│   │   ├── Ref2VA/               # ~128GB（含共享组件 ~62GB + Ref2VA 主干 ~66GB）
│   │   ├── FastH3-4step/         # ~33–66GB（FastH3 4 步蒸馏 transformer）
│   │   └── FL2VA/                # （可选）通过软链接复用 Ref2VA 的共享组件，仅下 transformer
│   ├── verify_m1.sh              # M1 验收脚本
│   └── m1_verify_out/
├── ComfyUI/                      # ComfyUI >= 0.18 + custom_nodes/wild-h3c-comfyui
├── workflows/                    # 导出的 ComfyUI API JSON
│   ├── flux_character_api.json
│   ├── flux_keyframe_api.json
│   ├── h3_fasth3_api.json
│   └── h3_ref2va_api.json
├── lumenx-comfyui/               # 二开后的前后端工作台主工程
├── verify_m2.py                  # M2 内存清场 3 轮压测脚本
└── logs/                         # 夜间队列运行日志
```

### 2.2 磁盘空间预算

- **推荐精简方案（`Ref2VA` + `FastH3-4step`）**：预留 **140–160GB** 内置高速 SSD（含模型与工作缓存）。
- **全量保留方案（额外保留 `FL2VA/transformer`）**：约 **195GB**（共享组件文本编码器/VAE 等约 62GB 通过软链接去重）。

---

## 3. 四大施工铁律（防 OOM 与防假成功规范）

在 64GB 统一内存下运行多模型流水线，必须严格执行以下 4 条工程约束：

1. **阶段强制解耦与内存清场**
   - 严禁 Flux 生图、Ollama LLM、H3 视频模型同时驻留内存。
   - **Ollama 卸载**：每次生成剧本/分镜后立即发送 `{"keep_alive": 0}` 卸载模型。
   - **ComfyUI 清场**：阶段 A（批量出角色图/首帧）完成并人工审核后，必须调用 `POST /free`（`{"unload_models": true, "free_memory": true}`）再进入阶段 B（视频渲染）。
   - **串行锁死**：后端视频生成并发数必须锁定 `MAX_VIDEO_CONCURRENCY=1`。
2. **H3 参考模式与权重隔离**
   - MiniMax H3 拆分为 `FL2VA`（首尾帧）与 `Ref2VA`（多模态参考）两套权重，**同一次生成不能混用首尾帧与 Ref2VA**。
   - 多镜头角色连贯统一采用：**固定角色定妆照组 + 上一镜末帧作为 `--ref-image`**。
3. **黑屏“假成功”自动兜底**
   - `h3-metal` 偶发返回退出码 `0` 但输出全黑视频；所有视频产出必须经过 `ffprobe` 音视频流检查 + `ffmpeg blackdetect` 校验，黑屏即判定失败并触发清理内存后重试。
4. **音画帧数对齐与夜间防休眠**
   - H3 原生非英语语音易出现含糊/乱码，统一采用 **本地 TTS 干声 + H3 原片环境音**。
   - 根据 TTS 实测时长向上匹配 H3 合法帧数档位（如 `[49, 73, 97, 121]`），避免台词被截断。
   - 夜间批处理必须绑定 `caffeinate -i -m` 并基于持久化状态文件（`queue_state.json`）支持断点续传。

---

## 4. 分阶段实施 SOP 与验收标准（M1–M5）

> **推进原则**：严格按 `M1 → M2 → M3 → M4 → M5` 顺序推进，上一阶段“一票否决”红线未通过，不进入下一阶段。

---

### Milestone 1（M1）：算力底座与硬盘去重验收（预计 0.5 天）

**目标**：编译 `h3-metal`，完成权重下载与软链接去重，确认 M5 Max 原生 Metal 推理速度与峰值内存达标。

#### Step 1.1 安装基础依赖与编译 `h3-metal`

```bash
# 1. 基础工具
xcode-select --install 2>/dev/null || true
brew install ffmpeg
pip3 install -U "huggingface_hub[cli]"

# 2. 编译 h3-metal（切勿单独移走 ./h3，运行时依赖同目录 h3_shaders.metal）
mkdir -p ~/ai-video-factory && cd ~/ai-video-factory
git clone https://github.com/zuiho-kai/h3-metal.git
cd h3-metal
make -j8
```

#### Step 1.2 下载模型权重与软链接去重

```bash
cd ~/ai-video-factory/h3-metal

# 1. 下载 Ref2VA 完整包（含共享的 Qwen3-VL 文本编码器、Video/Audio VAE 与 Ref2VA DiT）
hf download MiniMaxAI/MiniMax-H3 \
  --local-dir ./MiniMax-H3 \
  --include "Ref2VA/*"

# 2. 下载 FastH3 4 步蒸馏 Transformer
hf download FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree \
  --local-dir ./MiniMax-H3/FastH3-4step \
  --include "transformer/*"

# 3. （可选）如需 FL2VA 首尾帧模式：用软链接复用 Ref2VA 共享组件（省 ~62GB）
mkdir -p ./MiniMax-H3/FL2VA
for item in text_encoder tokenizer processor vae audio_vae scheduler model_index.json; do
  if [ -e "./MiniMax-H3/Ref2VA/$item" ] && [ ! -e "./MiniMax-H3/FL2VA/$item" ]; then
    ln -s "../Ref2VA/$item" "./MiniMax-H3/FL2VA/$item"
  fi
done
# 按需取消注释下载 FL2VA 主干：
# hf download MiniMaxAI/MiniMax-H3 --local-dir ./MiniMax-H3 --include "FL2VA/transformer/*"

# 4. 零算力结构自检
./h3 --info -d ./MiniMax-H3
```

#### Step 1.3 运行 M1 一键验收脚本（`verify_m1.sh`）

将以下脚本保存为 `~/ai-video-factory/h3-metal/verify_m1.sh` 并运行（`chmod +x verify_m1.sh && ./verify_m1.sh`）：

```bash
#!/usr/bin/env bash
set -euo pipefail

MODEL_DIR="./MiniMax-H3"
OUT_DIR="./m1_verify_out"
mkdir -p "$OUT_DIR"

echo "=========================================="
echo "  M1 验收开始：h3-metal 算力与稳定性检测"
echo "=========================================="

# 1. 磁盘占用检查
echo -e "\n[1/4] 检查模型目录磁盘占用..."
du -sh "$MODEL_DIR"
./h3 --info -d "$MODEL_DIR" > "$OUT_DIR/model_info.log" 2>&1 || {
  echo "❌ FAIL: ./h3 --info 失败，请检查模型目录结构或查看 $OUT_DIR/model_info.log"
  exit 1
}
echo "✅ 模型目录识别正常"

# 2. 生成 512x512 测试参考图
ffmpeg -y -f lavfi -i testsrc2=size=512x512:duration=1 -frames:v 1 \
  "$OUT_DIR/ref_test.png" -loglevel error

# 3. 测试 A：FastH3 4 步极速推理（768x448, 49 frames）
echo -e "\n[2/4] 运行 FastH3 4 步测试 (768x448, 49 frames)..."
T_START=$(date +%s)
/usr/bin/time -l env H3_VAE_BF16=1 ./h3 \
  -d "$MODEL_DIR" \
  --fasth3 \
  --use-int8-row-fc2 \
  --width 768 --height 448 --frames 49 --seed 0 \
  -p "A cute 3D clay style little yellow duck walking happily in a sunny green forest, vibrant colors, soft daylight, gentle footsteps and birds chirping." \
  -o "$OUT_DIR/test_fasth3.mp4" \
  2> "$OUT_DIR/fasth3_time.log"
T_END=$(date +%s)
ELAPSED=$((T_END - T_START))

PEAK_BYTES=$(grep "maximum resident set size" "$OUT_DIR/fasth3_time.log" | awk '{print $1}')
PEAK_GB=$(awk "BEGIN {printf \"%.2f\", ${PEAK_BYTES:-0}/1073741824}")
echo "⏱  FastH3 冷启动总耗时: ${ELAPSED}s | 峰值内存 (RSS): ${PEAK_GB} GB"

# 4. 视频完整性 & 黑屏检测
check_video() {
  local f="$1"
  if [ ! -s "$f" ]; then
    echo "❌ FAIL: 输出文件不存在或为空 ($f)"
    return 1
  fi
  echo "📹 媒体信息 ($f):"
  ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,duration \
    -of default=noprint_wrappers=1 "$f"

  BLACK_HIT=$(ffmpeg -i "$f" -vf "blackdetect=d=1.5:pix_th=0.10" -an -f null - 2>&1 \
    | grep -c "black_start" || true)
  if [ "$BLACK_HIT" -gt 0 ]; then
    echo "❌ FAIL: 检测到黑屏片段 ($f)"
    return 1
  fi
  echo "✅ 画面完整性与防黑屏校验通过"
}

echo -e "\n[3/4] 校验 FastH3 输出视频..."
check_video "$OUT_DIR/test_fasth3.mp4"

# 5. 测试 B：Ref2VA 参考图通道冒烟测试
echo -e "\n[4/4] 运行 Ref2VA 参考图通道冒烟测试..."
/usr/bin/time -l env H3_VAE_BF16=1 ./h3 \
  -d "$MODEL_DIR" \
  --ref-image "$OUT_DIR/ref_test.png" \
  --width 768 --height 448 --frames 49 --seed 42 \
  -p "The pattern from the reference image appears on a spinning wooden toy cube on a bright studio desk." \
  -o "$OUT_DIR/test_ref2va.mp4" \
  2> "$OUT_DIR/ref2va_time.log"

REF_PEAK_BYTES=$(grep "maximum resident set size" "$OUT_DIR/ref2va_time.log" | awk '{print $1}')
REF_PEAK_GB=$(awk "BEGIN {printf \"%.2f\", ${REF_PEAK_BYTES:-0}/1073741824}")
echo "📊 Ref2VA 峰值内存 (RSS): ${REF_PEAK_GB} GB"
check_video "$OUT_DIR/test_ref2va.mp4"

echo -e "\n=========================================="
echo "  ✅ M1 基础验收全部通过！"
echo "  请打开 $OUT_DIR/test_fasth3.mp4 肉眼确认画质与声音"
echo "=========================================="
```

#### M1 验收红线（DoD）
- `./h3 --info` 正常识别模型目录（含软链接）。
- `test_fasth3.mp4` 与 `test_ref2va.mp4` 均含 video + audio 流且 `blackdetect` 为 0。
- FastH3 与 Ref2VA 峰值 RSS **≤ 48GB**（若 Ref2VA 接近或超过 52GB，进入 M2 时需在节点中开启 SSD streaming 档位）；热启动（常驻交互会话第二条）单条 480p 耗时 **≤ 40 秒**。
- 肉眼抽检 `test_fasth3.mp4` 画面无撕裂、有环境音。

---

### Milestone 2（M2）：ComfyUI 桥接与“内存清场”闭环（预计 0.5 天）

**目标**：将 `h3-metal` 接入 ComfyUI，验证 `Ollama ➔ 卸载 ➔ 生图 ➔ /free ➔ Wild H3` 连续 3 轮无 OOM、无内存泄漏。

#### Step 2.1 安装 ComfyUI 与 `wild-h3c-comfyui`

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

#### Step 2.2 配置节点并导出 API Format JSON
1. 启动 ComfyUI：`python main.py --listen 127.0.0.1 --port 8188`（确保版本 ≥ 0.18）。
2. 在 Wild H3 节点设置中指定：
   - 二进制路径：`~/ai-video-factory/h3-metal/h3`
   - 模型目录：`~/ai-video-factory/h3-metal/MiniMax-H3`
3. 在 ComfyUI 设置开启 `Enable Dev mode Options`，搭建并点击 `Save (API Format)` 导出至 `~/ai-video-factory/workflows/`：
   - `h3_fasth3_api.json`：使用 `Wild H3 Text to Video`（勾选 FastH3 4 步 + `768×448`）。
   - `h3_ref2va_api.json`：使用 `Wild H3 Reference to Video`（预留 3–5 个 `LoadImage` 节点作为多图角色参考输入）。

#### Step 2.3 运行 M2 3 轮压测脚本（`verify_m2.py`）

运行前确保本地 Ollama（如 `qwen3:14b`）与 ComfyUI 已启动，脚本保存于 `~/ai-video-factory/verify_m2.py`：

```python
import time, json, subprocess, requests

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
COMFY_URL = "http://127.0.0.1:8188"
WORKFLOW_H3 = "./workflows/h3_fasth3_api.json"

def get_free_mem_gb() -> float:
    """读取 macOS 可用内存估算（free + inactive pages）"""
    out = subprocess.check_output(["vm_stat"]).decode()
    pages = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            v = v.strip().rstrip(".")
            if v.isdigit():
                pages[k.strip()] = int(v)
    free_pages = pages.get("Pages free", 0) + pages.get("Pages inactive", 0)
    return round(free_pages * 16384 / (1024 ** 3), 2)

def run_ollama_and_unload(prompt: str):
    r = requests.post(OLLAMA_URL, json={
        "model": "qwen3:14b", "prompt": prompt, "stream": False
    }, timeout=120)
    r.raise_for_status()
    requests.post(OLLAMA_URL, json={"model": "qwen3:14b", "keep_alive": 0}, timeout=30)

def comfy_free_memory():
    """强制 ComfyUI 卸载所有常驻模型并清空缓存"""
    r = requests.post(f"{COMFY_URL}/free", json={"unload_models": True, "free_memory": True}, timeout=30)
    r.raise_for_status()
    time.sleep(3)

def run_comfy_workflow(json_path: str, prompt_text: str):
    with open(json_path, "r") as f:
        wf = json.load(f)
    for nid, node in wf.items():
        if "prompt" in node.get("inputs", {}) and isinstance(node["inputs"]["prompt"], str):
            node["inputs"]["prompt"] = prompt_text
            break

    res = requests.post(f"{COMFY_URL}/prompt", json={"prompt": wf}, timeout=30)
    res.raise_for_status()
    pid = res.json()["prompt_id"]

    while True:
        hist = requests.get(f"{COMFY_URL}/history/{pid}", timeout=30).json()
        if pid in hist:
            status = hist[pid].get("status", {}).get("status_str")
            if status != "success":
                raise RuntimeError(f"ComfyUI 任务失败: {hist[pid]}")
            return hist[pid]
        time.sleep(2)

if __name__ == "__main__":
    baseline = get_free_mem_gb()
    print(f"初始可用内存基线: {baseline} GB")

    for i in range(1, 4):
        t0 = time.time()
        print(f"\n--- 第 {i}/3 轮压测 ---")
        run_ollama_and_unload("用一句话写一个可爱的3D卡通小狐狸在森林里跳跃的英文视频提示词")
        print(f"  Ollama 卸载后可用内存: {get_free_mem_gb()} GB")

        # 若已配置 Flux 生图工作流，可在此插入 run_comfy_workflow(WORKFLOW_FLUX, ...)
        comfy_free_memory()
        print(f"  ComfyUI /free 后可用内存: {get_free_mem_gb()} GB")

        run_comfy_workflow(WORKFLOW_H3, f"Cute 3D clay fox jumping in sunny forest, shot {i}")
        comfy_free_memory()
        elapsed = round(time.time() - t0, 1)
        after = get_free_mem_gb()
        print(f"  ✅ 第 {i} 轮完成 | 耗时: {elapsed}s | 结束可用内存: {after} GB")
```

#### M2 验收红线（DoD）
- 3 轮全自动返回 `success`（HTTP 200 且拿到有效视频输出），无人工干预。
- 调用卸载与 `/free` 后，可用内存回落至初始基线 **±3GB**（5 秒级回落，无内存泄漏）。
- 第 3 轮总耗时相比第 1 轮无明显劣化。

---

### Milestone 3（M3）：工作台二开与 30 秒样片闭环（预计 1–2 天）

**目标**：完成 `lumenx-comfyui` 本地初始化与 Ref2VA 多图接力改造，先以 **模具 C（少儿动画）** 跑通 6 镜头 30 秒样片。

#### Step 3.1 初始化 `lumenx-comfyui` 与离线配置

```bash
cd ~/ai-video-factory
git clone https://github.com/brokenmoonbeam/lumenx-comfyui.git
cd lumenx-comfyui
pip install -r requirements.txt
cd frontend && npm install && cd ..
cp .env.example .env
```

编辑 `.env` 锁定全本地地址与串行并发：

```ini
COMFYUI_BASE_URL=http://127.0.0.1:8188
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=qwen3:14b
MAX_VIDEO_CONCURRENCY=1
```

先执行 `./quick_start.sh` 确认原版前后端联调正常。

#### Step 3.2 替换工作流映射（`config/workflow_mapping.json`）

```json
{
  "image_character": "workflows/flux_character_api.json",
  "image_keyframe": "workflows/flux_keyframe_api.json",
  "video_fasth3": "workflows/h3_fasth3_api.json",
  "video_ref2va": "workflows/h3_ref2va_api.json",
  "node_map": {
    "video_ref2va": {
      "prompt_node_id": "10",
      "ref_image_node_ids": ["11", "12", "13"],
      "frames_node_id": "10",
      "seed_node_id": "10"
    }
  }
}
```
> **注意**：`prompt_node_id`、`ref_image_node_ids` 等 ID 需与 M2 导出的实际 API JSON 节点 ID 一一对应；同时需在后端调大 ComfyUI HTTP 轮询超时时间，防止批量排队超时。

#### Step 3.3 扩展 `src/models/comfyui_client.py`

在 ComfyUI 客户端中补入末帧提取、黑屏兜底、多图上传与 Ref2VA 组装逻辑（并在前端新建项目表单增加“产品模具”下拉框）：

```python
import json, subprocess, requests
from pathlib import Path

def extract_last_frame(video_path: str, out_png: str) -> str:
    """提取上一镜头的最后一帧，作为下一镜头的 Ref2VA 参考图"""
    cmd = [
        "ffmpeg", "-y", "-sseof", "-0.1", "-i", video_path,
        "-update", "1", "-frames:v", "1", "-q:v", "2", out_png
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_png

def is_black_video(video_path: str, threshold_sec: float = 1.5) -> bool:
    """黑屏假成功兜底检测"""
    cmd = [
        "ffmpeg", "-i", video_path,
        "-vf", f"blackdetect=d={threshold_sec}:pix_th=0.10",
        "-an", "-f", "null", "-"
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return "black_start" in res.stderr

def upload_image_to_comfy(comfy_url: str, local_path: str) -> str:
    """上传本地参考图到 ComfyUI input 目录并返回服务端文件名"""
    p = Path(local_path)
    with open(p, "rb") as f:
        r = requests.post(
            f"{comfy_url}/upload/image",
            files={"image": (p.name, f, "image/png")},
            data={"overwrite": "true"},
            timeout=60
        )
    r.raise_for_status()
    return r.json()["name"]

def build_ref2va_payload(wf_template: dict, node_map: dict, prompt: str,
                         ref_image_names: list[str], frames: int = 49, seed: int = 0) -> dict:
    """组装多图 Ref2VA 工作流参数（注入固定主角定妆照 + 上一镜末帧）"""
    wf = json.loads(json.dumps(wf_template))
    p_id = node_map["prompt_node_id"]
    wf[p_id]["inputs"]["prompt"] = prompt
    wf[p_id]["inputs"]["frames"] = frames
    wf[p_id]["inputs"]["seed"] = seed

    for idx, img_node_id in enumerate(node_map["ref_image_node_ids"]):
        if idx < len(ref_image_names):
            wf[img_node_id]["inputs"]["image"] = ref_image_names[idx]
    return wf
```

#### Step 3.4 M3 验收步骤与红线（DoD）
1. Web 界面新建“少儿动画”项目，输入 6 个镜头（每镜约 5 秒，共 30 秒），锁定 2 个固定卡通主角。
2. 执行**阶段 A** 出图后，故意删除 1 张图并点击“单图重绘”，验证局部返工功能。
3. 点击“审核通过”触发**阶段 B**：后端自动卸载 Ollama 并调用 `/free` 清内存，再串行跑完 6 条 Ref2VA（第 2–6 镜自动带入上一镜末帧）。
4. **过关红线**：6 镜头主角服装/发型/主色调一致；`is_black_video()` 全部返回 `False`（黑屏率 0%）；前端无超时报错并可预览拼接后的 30 秒样片。

---

### Milestone 4（M4）：本地配音、动漫超分与音画对齐（预计 1–2 天）

**目标**：接入纯本地 TTS、自动对齐视频帧数、480p 超分至 1080p、响度均衡与硬件编码压制。

#### Step 4.1 本地 TTS 与帧数对齐服务（`audio_service.py`）

本地部署 **Qwen3-TTS** 或 **Fish Speech** HTTP 服务，按干声时长向上对齐 H3 合法帧数档位：

```python
import math, subprocess, requests

# MiniMax H3 常用合法帧数档位（按 24fps 估算，实际按 h3-metal 支持步长微调）
VALID_FRAME_BUCKETS = [49, 73, 97, 121]  # ~2.0s, 3.0s, 4.0s, 5.0s

def get_audio_duration(wav_path: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", wav_path
    ]).decode().strip()
    return float(out)

def synthesize_and_align(tts_url: str, text: str, voice_id: str, out_wav: str, fps: int = 24) -> dict:
    """生成干声并返回需要给 H3 的精确帧数与留白信息"""
    r = requests.post(tts_url, json={"text": text, "voice_id": voice_id}, timeout=60)
    r.raise_for_status()
    with open(out_wav, "wb") as f:
        f.write(r.content)

    dur = get_audio_duration(out_wav)
    # 语音前后预留 0.4s 呼吸感，向上匹配最近的合法帧数档位
    needed_frames = math.ceil((dur + 0.4) * fps)
    target_frames = next((b for b in VALID_FRAME_BUCKETS if b >= needed_frames), VALID_FRAME_BUCKETS[-1])
    return {"wav_path": out_wav, "audio_sec": round(dur, 2), "target_frames": target_frames}
```

#### Step 4.2 轻量超分配置（`realesrgan-ncnn-vulkan`）

采用独立轻量的 `realesrgan-ncnn-vulkan` CLI（不与 PyTorch/H3 抢占统一内存）：
- **少儿动画 / 漫剧**：`-n realesr-animevideov3 -s 2`（480p ➔ 960p/1080p，黑线锐利、无糊块）。
- **科普实拍 / 写实风**：`-n realesrgan-x4plus -s 2`。

#### Step 4.3 混音、字幕与硬件压制脚本（`master_render.sh`）

```bash
#!/usr/bin/env bash
# 用法: ./master_render.sh <upscaled_video.mp4> <tts.wav> <bgm.mp3> <subtitles.ass> <final_1080p.mp4>
set -euo pipefail
VID="$1"; TTS="$2"; BGM="$3"; SUB="$4"; OUT="$5"

ffmpeg -y \
  -i "$VID" -i "$TTS" -stream_loop -1 -i "$BGM" \
  -filter_complex "
    [0:a]volume=0.12[amb];
    [1:a]apad=pad_dur=0.3[vox];
    [2:a]volume=0.08[bgm];
    [amb][vox][bgm]amix=inputs=3:duration=first:dropout_transition=2,loudnorm=I=-16:TP=-1.5:LRA=11[aout];
    [0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,ass=${SUB}[vout]
  " \
  -map "[vout]" -map "[aout]" \
  -c:v h264_videotoolbox -b:v 8M -pix_fmt yuv420p \
  -c:a aac -b:a 192k -shortest "$OUT"
```

#### Step 4.4 M4 验收命令与红线（DoD）

```bash
ffmpeg -i final_1080p.mp4 -af ebur128 -f null - 2>&1 | grep -A 5 "Integrated loudness"
```

- **音画同步**：台词无截断，播完留白在 `0.2s–0.8s`（无死等 > 1.5s）。
- **画质与响度**：1080p 动漫线条锐利无涂抹；`Integrated loudness` 落在 **-16 ~ -14 LUFS**。
- **压制速度**：30 秒 1080p `h264_videotoolbox` 硬件导出耗时 **≤ 15 秒**。

---

### Milestone 5（M5）：科普分支（Remotion）与夜间无人值守压测（预计 2 天）

**目标**：打通三模具自动路由器与防休眠断点续传夜间队列，完成正式投产总验收。

#### Step 5.1 三模具路由器（`mold_router.py` 路由规则）

后端根据 `episode.json` 中每镜的 `mold` 与 `render_type` 自动路由，统一输出 `1080p / 24fps`：

| `mold` 字段 | `render_type` | 路由目标 | 后处理 |
| :--- | :--- | :--- | :--- |
| `science`（科普） | `motion_graphic` (60%) | 本地 Remotion CLI（`npx remotion render ... --fps 24`） | 直出 1080p，跳过超分 |
| `science`（科普） | `h3_video` (40%) | ComfyUI `video_fasth3`（4 步极速） | 轻量锐化 + 统一 24fps |
| `drama`（漫剧） | `h3_ref2va` | ComfyUI `video_ref2va`（主角库 + 末帧接力） | 通用超分 + 调色 LUT |
| `kids`（少儿） | `h3_ref2va` | ComfyUI `video_ref2va`（480p 绘本/3D 粘土风） | `realesr-animevideov3` 升 1080p |

#### Step 5.2 断点续传夜间队列引擎（`night_worker.py` 核心骨架）

```python
import json, time
from pathlib import Path

STATE_FILE = Path("./queue_state.json")
MAX_RETRIES = 2

def load_state():
    return json.loads(STATE_FILE.read_text())

def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False))

def run_queue():
    state = load_state()
    t_all = time.time()
    for shot in state["shots"]:
        if shot["status"] == "done":
            continue  # 断点续传：跳过已完成镜头

        for attempt in range(1, MAX_RETRIES + 2):
            shot["status"] = "running"
            save_state(state)
            try:
                t0 = time.time()
                out_mp4 = dispatch_shot(shot)  # 调用 mold_router 执行对应渲染
                if is_black_video(out_mp4):
                    raise RuntimeError("检测到黑屏输出，触发重试")
                shot["status"] = "done"
                shot["output"] = out_mp4
                shot["elapsed_sec"] = round(time.time() - t0, 1)
                save_state(state)
                break
            except Exception as e:
                shot["last_error"] = str(e)
                if attempt > MAX_RETRIES:
                    shot["status"] = "failed"
                    save_state(state)
                    print(f"⚠️ 镜头 {shot['id']} 失败已跳过: {e}")
                else:
                    print(f"🔄 镜头 {shot['id']} 第 {attempt} 次重试...")
                    comfy_free_memory()

    done_cnt = sum(1 for s in state["shots"] if s["status"] == "done")
    fail_cnt = sum(1 for s in state["shots"] if s["status"] == "failed")
    print(f"\n=== 夜间队列报告 ===\n总耗时: {round((time.time()-t_all)/60, 1)} 分钟 | 成功: {done_cnt} | 失败: {fail_cnt}")
```

夜间防休眠启动命令：

```bash
caffeinate -i -m python3 night_worker.py 2>&1 | tee -a ./logs/night_$(date +%F).log
```

#### Step 5.3 M5 终验项目与红线（DoD）
1. **动静混剪测试**：提交 4 条 `h3_video` + 6 条 `motion_graphic` 科普剧本，验证 Remotion 与 H3 产出无缝拼接且帧率严格统一（24fps）。
2. **断点续传破坏测试**：10 镜头任务跑到第 4 镜时 `Ctrl+C` 强杀进程；重启后确认直接从第 4 镜续跑，前 3 镜不重算。
3. **通宵耐力压测**：`caffeinate -i -m` 下挂机跑完 **24 条 5 秒镜头**（2 分钟成片量），锁屏/拔显示器放置一晚。
4. **过关红线**：24 镜头队列完成率 **100%**（单镜失败重试 ≤ 2 次后跳过不卡死）；第 24 条耗时较第 1 条衰减 **≤ 20%**；次日输出可直接发布的 `final_1080p.mp4` 与执行报告。

---

## 5. 全流程总控速查与日常投产 SOP

### 5.1 M1–M5 验收总表

| 阶段 | 核心工具 / 代码 | 最关键“一票否决”验收指标 |
| :--- | :--- | :--- |
| **M1** | `h3-metal` + 软链接去重 + `verify_m1.sh` | 模型目录识别正常；峰值 RSS **≤ 48GB**；0 黑屏 |
| **M2** | `wild-h3c-comfyui` + `verify_m2.py` | Ollama → 卸载 → `/free` → H3 连跑 3 轮无 OOM/泄漏 |
| **M3** | `lumenx-comfyui` + `workflow_mapping.json` + 末帧接力 | 6 镜主角一致；阶段 A 单图重绘可用；0 黑屏 |
| **M4** | `audio_service.py` + `realesrgan-ncnn-vulkan` + `master_render.sh` | 音画不截断；1080p 锐利；响度 **-16 ~ -14 LUFS** |
| **M5** | `mold_router.py` + Remotion + `night_worker.py` (`caffeinate`) | 强杀可续传；24 镜通宵 100% 跑完且无显著降速 |

### 5.2 投产后日常作业节奏

1. **白天（约 5–10 分钟人工参与）**：生成/导入 `episode.json` ➔ 启动阶段 A 批量产出角色立绘与关键首帧 ➔ 前端人工扫一眼删掉崩图重绘 ➔ 点击审核通过并触发清场。
2. **夜间（无人值守）**：挂起 `caffeinate -i -m` 队列串行渲染视频、对齐 TTS、超分、混音与 `h264_videotoolbox` 压制。
3. **次日早晨**：检查 `logs/night_*.log` 与桌面/输出目录的 `final_1080p.mp4` 验收成片。
