# aividfactory 系统维护手册（System Maintenance Manual）

> 本手册面向 **aividfactory** 的日常运维、定期巡检、资源清理、版本升级、备份恢复与故障应急处置。  
> 相关文档：[使用手册](./USER-MANUAL.md) · [01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md) · [02. 一级规划与实施](./02-IMPLEMENTATION-PLAN.md) · [03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md) · [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

---

## 目录

1. [系统组件清单与端口/路径基线](#1-系统组件清单与端口路径基线)
2. [日常与周期性巡检清单](#2-日常与周期性巡检清单)
3. [内存与进程维护（64GB 红线保障）](#3-内存与进程维护64gb-红线保障)
4. [磁盘空间、模型软链接与缓存清理](#4-磁盘空间模型软链接与缓存清理)
5. [队列状态（`queue_state.json`）维护与断点恢复](#5-队列状态queue_statejson维护与断点恢复)
6. [组件升级与变更回归流程](#6-组件升级与变更回归流程)
7. [配置备份与灾备恢复](#7-配置备份与灾备恢复)
8. [故障应急处置 SOP](#8-故障应急处置-sop)
9. [仓库安全与提交门禁检查](#9-仓库安全与提交门禁检查)

---

## 1. 系统组件清单与端口/路径基线

日常维护前，先核对各本地组件的默认运行位置与通信端口：

| 组件 | 默认路径 / 端点 | 关键环境变量 / 配置文件 | 维护重点 |
| :--- | :--- | :--- | :--- |
| **`h3-metal` 引擎** | `~/ai-video-factory/h3-metal/h3` | `H3_METAL_BIN`、`H3_MODEL_DIR` | 必须与同目录 `h3_shaders.metal` 共存，不可单独挪走二进制 |
| **MiniMax-H3 权重** | `~/ai-video-factory/h3-metal/MiniMax-H3/` | `FL2VA/`、`Ref2VA/`、`FastH3-4step/` | `Ref2VA` 共享目录必须为指向 `../FL2VA/*` 的软链接，总占用约 `261 GB` |
| **ComfyUI + Wild H3** | `http://127.0.0.1:8188` | `COMFYUI_BASE_URL`、`H3_VAE_BF16=1`、`wild-h3c-comfyui/config.json` | 阶段切换需调用 `/free` 清场；节点变更需重导 API JSON |
| **Ollama（本地 LLM）** | `http://127.0.0.1:11434` | `LLM_BASE_URL`、`LLM_MODEL`（工作台为 `LLM_MODEL_NAME`） | 每次推理后用 `keep_alive: 0` 强制卸载 |
| **本地 TTS 服务** | `http://127.0.0.1:8020/synthesize` | `TTS_BASE_URL` | 接收 JSON 返回 WAV 二进制流，用于干声与帧档位对齐 |
| **`lumenx-comfyui` 工作台** | `~/ai-video-factory/lumenx-comfyui/`（前端 `:3000` / 后端 `:8000` 或 `:8001`） | `.env`、`MAX_VIDEO_CONCURRENCY=1` | 保持串行锁 `1` 与原生 ComfyUI REST 适配 |
| **Remotion CLI** | 科普项目目录 | `REMOTION_BROWSER_EXECUTABLE`（默认系统 Chrome） | 离线渲染禁联网下浏览器；避免纯黑底色触发 `blackdetect` |
| **RealESRGAN 超分** | `realesrgan-ncnn-vulkan` | `REALESRGAN_BIN`、`REALESRGAN_MODELS` | 须通过 [`upscale_realesrgan.sh`](../scripts/upscale_realesrgan.sh) 解引用软链接定位 `models/` |
| **FFmpeg / 编排库** | 本仓库 `src/aividfactory/`、`scripts/` | `WORKFLOW_MAPPING_PATH` | 保持 `ffmpeg` 含 `h264_videotoolbox` 与 `libass` |

---

## 2. 日常与周期性巡检清单

### 2.1 每日开工前 / 夜间任务启动前检查

```bash
# 1. 检查磁盘可用空间（建议保留 ≥ 40 GB 工作缓冲空间）
df -h ~

# 2. 检查可用内存基线（参考 M2 脚本同款 vm_stat 口径）
vm_stat | awk '/Pages free|Pages inactive/ {gsub(/\./,"",$NF); sum+=$NF} END {printf "Available (free+inactive): %.2f GB\n", sum*16384/1073741824}'

# 3. 探测本地服务存活
curl -sf http://127.0.0.1:8188/system_stats >/dev/null && echo "ComfyUI OK" || echo "ComfyUI DOWN"
curl -sf http://127.0.0.1:11434/api/tags >/dev/null && echo "Ollama OK" || echo "Ollama DOWN"
curl -sf http://127.0.0.1:8020/health >/dev/null && echo "Qwen3-TTS OK" || echo "Qwen3-TTS DOWN"

# 4. 校验本仓库单元测试
python3 -m unittest discover -s tests -v
```

### 2.2 周期性维护频率建议

| 周期 | 维护动作 | 参考命令 / 脚本 |
| :--- | :--- | :--- |
| **每次夜间任务后** | 审阅 `logs/night_*.log`，检查是否存在 `failed` 镜头或重试告警 | `tail -n 50 ./logs/night_$(date +%F).log` |
| **每周一次** | 清理已完结项目的中间切片、临时帧及 ComfyUI `output/` / `temp/` | 见 [§4.2 中间产物与日志清理](#42-中间产物与日志清理) |
| **每月或每次升级后** | 核查 `Ref2VA` 软链接完整性、重跑 M1/M2 基准压测对比耗时衰减 | [`verify_m1.sh`](../scripts/verify_m1.sh)、[`verify_m2.py`](../scripts/verify_m2.py) |

---

## 3. 内存与进程维护（64GB 红线保障）

### 3.1 强制清场操作（阶段切换 / 任务异常中止后）

当出现系统内存压力升高、Swap 增长或刚完成剧本/生图阶段时，依次清理驻留模型：

```bash
# 1. 强制卸载 Ollama 模型（按实际模型名替换）
curl -s http://127.0.0.1:11434/api/generate -d '{"model":"qwen3:14b","keep_alive":0}' >/dev/null

# 2. 清理 ComfyUI 已加载模型与缓存内存
curl -sf -X POST http://127.0.0.1:8188/free \
  -H "Content-Type: application/json" \
  -d '{"unload_models": true, "free_memory": true}'
```

### 3.2 残留进程排查与清理

若任务被 `Ctrl+C` 强杀或工作台异常退出，检查是否有孤儿推理/转码进程占用内存或锁住 GPU/Metal：

```bash
ps aux | grep -E "h3-metal/h3|ComfyUI/main\.py|night_worker|remotion|realesrgan|ffmpeg" | grep -v grep
```

确认无正在进行的合法渲染任务后，再按 PID 优雅终止（优先 `kill -TERM <PID>`，无效再 `kill -KILL <PID>`）。

### 3.3 并发与防休眠检查

- 核对 `.env` 与 `lumenx-comfyui/.env` 中 `MAX_VIDEO_CONCURRENCY=1` 未被误改；
- 核对夜间队列启动命令包含 `caffeinate -i -m`，防止合盖或锁屏后系统休眠中断推理。

---

## 4. 磁盘空间、模型软链接与缓存清理

### 4.1 核查 MiniMax-H3 权重去重状态

三模式完整去重总占用应稳定在 **~261 GB**。若发现 `MiniMax-H3` 目录膨胀到 `330 GB+`，通常说明 `Ref2VA` 下的共享目录被误下载成真实副本而非软链接：

```bash
du -sh ~/ai-video-factory/h3-metal/MiniMax-H3/*
ls -la ~/ai-video-factory/h3-metal/MiniMax-H3/Ref2VA
```

预期 `Ref2VA` 下以下 6 项均应显示为指向 `../FL2VA/...` 的符号链接（`-> ../FL2VA/<item>`）：
- `text_encoder`
- `tokenizer`
- `processor`
- `video_vae`
- `audio_vae`
- `model_index.json`

若链接缺失或损坏，按如下方式重建并运行 `./h3 --info` 校验：

```bash
cd ~/ai-video-factory/h3-metal
for item in text_encoder tokenizer processor video_vae audio_vae model_index.json; do
  if [ -e "./MiniMax-H3/FL2VA/$item" ] && [ ! -e "./MiniMax-H3/Ref2VA/$item" ]; then
    ln -s "../FL2VA/$item" "./MiniMax-H3/Ref2VA/$item"
  fi
done
./h3 --info -d ./MiniMax-H3
```

### 4.2 中间产物与日志清理

> [!CAUTION]
> **清理 `output/frames/*_last.png` 与 `output/clips/*.mp4` 前，务必确认对应剧集的 `queue_state.json` 已全部完结且不再需要断点续传！**  
> `night_worker.py` 在续传时会跳过 `status == "done"` 的镜头并读取前序记录的 `last_frame_png` 作为下一镜参考图。

推荐仅在成片 `final_1080p.mp4` 验收存档完成后，再执行以下清理：

```bash
# 1. 清理 ComfyUI 历史输出与临时目录（按需保留近期）
rm -rf ~/ai-video-factory/ComfyUI/temp/*
find ~/ai-video-factory/ComfyUI/output -type f -mtime +7 -delete

# 2. 清理已归档剧集的中间产物（保留 final_1080p.mp4 与 logs）
# rm -rf ./output/clips/* ./output/frames/* ./output/upscaled/* ./output/audio/*

# 3. 归档或清理超过 30 天的夜间日志
find ./logs -name "night_*.log" -mtime +30 -delete
```

---

## 5. 队列状态（`queue_state.json`）维护与断点恢复

[`night_worker.py`](../src/aividfactory/night_worker.py) 使用原子替换（先写 `.tmp` 再 `replace`）持久化 `queue_state.json`。

### 5.1 状态字段说明

- `pending`：尚未执行；
- `running`：中断时正处于执行中的镜头；下次重跑 `night_worker` 时会被重新执行；
- `done`：已完成且通过黑屏校验（记录了 `output`、`elapsed_sec`、`last_frame_png`、`tts_wav`、`frames`）；下次重跑会自动跳过；
- `failed`：超过 `max_retries` 后跳过并记录了 `last_error`。

### 5.2 常见队列维护操作

1. **原样断点续传**：直接用同一 `--state` 参数重启 `night_worker`，所有 `done` 镜头不会重复计算。
2. **仅重跑失败镜头**：
   - 先备份状态文件：`cp ./output/queue_state.json ./output/queue_state.json.bak`；
   - 将目标镜头的 `"status": "failed"` 改为 `"status": "pending"`，并确认其前一镜的 `last_frame_png` 文件仍在磁盘；
   - 重新运行 `night_worker`。
3. **检查是否有 `.tmp` 异常残留**：若极端掉电产生 `queue_state.tmp`，先比对它与 `queue_state.json` 的 JSON 完整性后再决定保留哪个，最后删除 `.tmp`。

---

## 6. 组件升级与变更回归流程

任何底层引擎、节点、脚本或配置变更后，必须按顺序完成对应回归测试后再投入夜间生产：

| 变更范围 | 回归验收动作 | 通过标准 |
| :--- | :--- | :--- |
| 升级 `h3-metal` 源码并重编译 `make -j8` | 运行 [`verify_m1.sh`](../scripts/verify_m1.sh) | `--info` 正常；FastH3/Ref2VA 峰值 RSS ≤ 48GB；0 黑屏 |
| 升级 ComfyUI 或 `wild-h3c-comfyui` | 检查 `nodes.py` 参数是否变化；重导 API JSON 并更新 `workflow_mapping.json`；运行 [`verify_m2.py`](../scripts/verify_m2.py) | 3 轮全自动通过；可用内存回落基线 ±3GB |
| 修改 `src/aividfactory/*.py` 或 `config/` | 运行 `python3 -m unittest discover -s tests -v` | 全部测试用例 `OK` |
| 修改 `scripts/master_render.sh` 或 `upscale_realesrgan.sh` | 用 1 条样本片段全流程跑通并查验 `ebur128` 与 `blackdetect` | 响度 `-16 ~ -14 LUFS`；0 黑屏；中文字幕无方框 |
| 变更 Remotion 组件或升级本地 Chrome | 单独渲染 1 条 `science` `motion_graphic` 卡片并跑 `blackdetect` | 不触发联网下载；卡片亮度不误报黑屏；输出 1080p/24fps |

---

## 7. 配置备份与灾备恢复

### 7.1 必备份资产（体积小、重建成本高）

建议定期同步到独立备份盘或私有受控存储（**切勿明文提交含密钥的 `.env` 到公共 Git**）：

1. 工作流配置：`config/*.json` 及 ComfyUI 导出的 `workflows/*.json`；
2. 节点与环境配置：`ComfyUI/custom_nodes/wild-h3c-comfyui/config.json`、各项目 `.env`；
3. 固定角色资产：`assets/characters/*.png`、固定 BGM 与片头/片尾模板；
4. 运行中剧集档案：`episode.json`、`queue_state.json` 与已验收的 `final_1080p.mp4`。

### 7.2 快速重建环境

若需在新机或重置后的 macOS 上恢复生产环境：
1. 拉取本仓库并安装 Python 依赖与 `ffmpeg`；
2. 执行 [`setup_m1_h3_metal.sh`](../scripts/setup_m1_h3_metal.sh) 重建 `h3-metal` 与去重权重（无需提前冷备 261 GB 权重）；
3. 安装 ComfyUI、`wild-h3c-comfyui`、Ollama、本地 TTS 与 `realesrgan-ncnn-vulkan`；
4. 恢复上述第 7.1 节备份的 `workflows/*.json`、`config/*.json`、`.env` 与 `assets/`；
5. 依次通过 [`verify_m1.sh`](../scripts/verify_m1.sh)、[`verify_m2.py`](../scripts/verify_m2.py) 与 `unittest` 后即可复产。

---

## 8. 故障应急处置 SOP

### 8.1 夜间队列连续出现黑屏或超时

1. 查看 `logs/night_*.log` 中的 `last_error` 与 ComfyUI 控制台日志；
2. 检查物理内存压力（`memory_pressure` / `vm_stat`）是否有外部应用或残留 Ollama 占满内存；
3. 执行 [§3.1 强制清场操作](#31-强制清场操作阶段切换--任务异常中止后)，确认 ComfyUI 已带 `H3_VAE_BF16=1` 启动；
4. 用 `h3-metal` 原生命令行单独复测出错镜头的提示词与参考图，排除参考图损坏或分辨率异常；
5. 如在特定环境 `Ref2VA` 峰值 RSS 逼近 ≥ 52GB，按 [04. 问题复盘与避坑指南 §1](./04-TROUBLESHOOTING-AND-LESSONS.md#1-架构与硬件资源类问题64gb-统一内存红线) 在节点参数中启用 `h3-metal` 的 SSD streaming 档位。

### 8.2 后期字幕缺失或超分崩溃

- **字幕变方框或报 `PingFangUI.ttc` 权限错误**：确认使用 [`master_render.sh`](../scripts/master_render.sh) 执行压制，并检查 `.ass` 文件中样式字体已设为 `STHeiti`。
- **`realesrgan-ncnn-vulkan` 报 `Segmentation fault: 11` (exit 139)**：不要直接调用软链接二进制；改用 [`upscale_realesrgan.sh`](../scripts/upscale_realesrgan.sh)，或显式传入 `REALESRGAN_MODELS=/真实安装目录/models`。

### 8.3 响度不达标（超出 `-16 ~ -14 LUFS`）

- 对白停顿较多时，`loudnorm=I=-16` 可能导致综合响度偏低（如 `-16.7 LUFS`）；保持 [`master_render.sh`](../scripts/master_render.sh) 中的 `loudnorm=I=-15:TP=-1.5:LRA=11` 并用 `ffmpeg -i final_1080p.mp4 -af ebur128 -f null -` 复核。

---

## 9. 仓库安全与提交门禁检查

每次向 Git 仓库提交或推送修改前，执行以下自检（参见 [04. 问题复盘与避坑指南 §4](./04-TROUBLESHOOTING-AND-LESSONS.md#4-工程与仓库管理类问题本次梳理过程中的经验)）：

1. **敏感信息扫描**：确认未把本机真实用户名绝对路径、内网 IP、`.env`、API Key 或 GitHub PAT 写入代码、脚本或文档（路径统一使用 `~` 或 `$HOME`）。
2. **大文件拦截**：确认 `.gitignore` 生效，未暂存模型权重、测试视频、WAV 音频或 `queue_state.json` 运行态文件。
3. **测试与权限**：
   - 运行 `python3 -m unittest discover -s tests -v` 全部通过；
   - 若使用 PAT 推送且无 `workflow` scope，切勿在同一提交中修改 `.github/workflows/*.yml`。
4. **实测数据诚实原则**：[03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md) 的实测表只填写本地真实跑出的指标，不将估算值冒充实测值。
