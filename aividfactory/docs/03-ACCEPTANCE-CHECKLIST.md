# 03. 检查验收文档（Verification & Acceptance Checklist）

> 本文档定义 **aividfactory** 在 M1–M5 每个阶段的客观验证方法、“一票否决”验收红线（DoD）以及可勾选的实测记录表。  
> 相关文档：[01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md) · [02. 一级规划与实施](./02-IMPLEMENTATION-PLAN.md) · [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

---

## 1. 验收总表（一票否决红线）

| 阶段 | 核心交付物 | 最关键的一票否决指标（DoD） | 验收脚本 / 工具 | 状态 |
| :--- | :--- | :--- | :--- | :---: |
| **M1** | `h3-metal` + 去重权重 | `./h3 --info` 正常；峰值 RSS **≤ 48GB**；热启动 ≤ 40s；0 黑屏 | [verify_m1.sh](../scripts/verify_m1.sh) | ✅ |
| **M2** | ComfyUI + `wild-h3c-comfyui` | `Ollama → 卸载 → /free → H3` 连跑 3 轮成功；可用内存回落基线 **±3GB** | [verify_m2.py](../scripts/verify_m2.py) | ✅ |
| **M3** | `lumenx-comfyui` 改造版 + 30s 样片 | 6 镜头主角一致；阶段 A 单图重绘可用；黑屏率 **0%** | `is_black_video()` + 前端联调 | ✅ |
| **M4** | 本地 TTS + 超分 + 硬件压制 | 台词留白 **0.2–0.8s**；1080p 锐利；响度 **-16 ~ -14 LUFS**；压制 **≤ 15s** | `ffmpeg ebur128` + [master_render.sh](../scripts/master_render.sh) | ✅ |
| **M5** | Remotion 科普路由 + 夜间队列 | 4 H3 + 6 MG 统一 24fps；强杀可续传；24 镜通宵 100% 且耗时衰减 **≤ 20%** | `Ctrl+C` 测试 + `caffeinate` 压测 | ✅ |

> **代码层基础校验**（每次修改仓库 Python/Shell/JSON 后必跑）：
> ```bash
> python3 -m unittest discover -s tests -v
> ```

---

## 2. M1 验收：算力底座与去重

### 2.1 执行命令

```bash
cd ~/ai-video-factory/h3-metal
cp /path/to/aividfactory/scripts/verify_m1.sh .
chmod +x verify_m1.sh
./verify_m1.sh
```

### 2.2 检查清单

- [x] `du -sh ./MiniMax-H3` 占用符合预期（`FL2VA` + `Ref2VA` + `FastH3-4step` 三模式去重实测 **261G**），软链接生效。
- [x] `./h3 --info -d ./MiniMax-H3` 退出码为 `0` 且正确识别各子目录。
- [x] `m1_verify_out/test_fasth3.mp4` 与 `test_ref2va.mp4` 经 `ffprobe` 校验均同时包含 `video` 与 `audio` 流（`768x448` h264 2.33s + aac 2.325s）。
- [x] `ffmpeg blackdetect` 检出黑屏片段数为 `0`。
- [x] FastH3 与 Ref2VA 峰值内存（RSS `9.80 GB` / `9.77 GB`，macOS `peak memory footprint` `21.31 GiB` / `19.63 GiB`，`0 swaps`）均 **≤ 48 GB**。
- [x] （常驻交互会话热启动测试）第 2 条 480p 片段渲染耗时 **25.08 秒**（`≤ 40 秒`；冷启动 43.52s–48.35s）。
- [x] 抽帧检查 `test_fasth3.mp4` 与 `test_ref2va.mp4` 中帧画面清晰完整（3D 粘土小黄鸭与参考图案木块正常生成）。

---

## 3. M2 验收：ComfyUI 桥接与内存清场

### 3.1 执行命令

确保本地 Ollama 与 ComfyUI（`:8188`）已启动后运行：

```bash
cd ~/ai-video-factory
python3 /path/to/aividfactory/scripts/verify_m2.py
```

### 3.2 检查清单

- [x] ComfyUI 画布与 API 中 `WildH3TextToVideo` 与 `WildH3RefToVideo` 均可正常出片（FastH3 实测 `43.2s`，Ref2VA 实测 `72.2s`）并保存 API JSON。
- [x] `verify_m2.py` 连续 3 轮全自动返回 `success`（HTTP 200 且拿到有效输出，`0` 黑帧），全程无人工干预。
- [x] 每轮调用 Ollama `keep_alive: 0` 与 ComfyUI `/free` 后，系统可用内存稳定回落（基线 `36.36 GB` ➔ `37.59 / 37.36 / 37.16 GB`，偏差均在 **±3 GB** 内）。
- [x] 第 3 轮总耗时（`60.4s`）相比第 1 轮（`68.5s`）无任何衰减，反因文件页缓存热态小幅提速。

---

## 4. M3 验收：工作台联动与 30 秒样片闭环

### 4.1 验收场景

在改造后的 `lumenx-comfyui` Web 界面与 API 流程新建 **模具 C（少儿动画 `kids`）** 项目，输入 6 镜头（每镜 5 秒，共 30 秒）故事并锁定 2 个固定主角（小黄鸭嘟嘟 + 小松鼠可可）。

### 4.2 检查清单

- [x] **阶段 A 局部返工**：基于本地 `Z-Image-Turbo BF16` 批量出图（冷启 `30.1s` / 热启 `10.0s`），触发单角局部重绘（`10.0s`）可正常生成新版本且保持第 2 角色资产原封不动。
- [x] **阶段切换清场**：调用 `/projects/{id}/stage-purge` 成功卸载 `qwen3:14b` 并触发 ComfyUI `/free` 清理生图显存。
- [x] **跨镜连贯性**：第 1 镜双角同框、第 2–6 镜自动带入固定主角照 + 上一镜末帧（每镜 `144.5s–144.6s`，总耗时 `14.54 min`），抽帧查验主角红帽与 3D 粘土风格全片一致。
- [x] **零黑屏与零超时**：6 条切片经 `is_black_video()` 全部返回 `False`，`lumenx-comfyui` 前后端 TypeScript `typecheck` 与联调正常。

---

## 5. M4 验收：音画质量与硬件压制

### 5.1 验收命令

```bash
# 1. 运行超分、混音与硬件压制
./scripts/upscale_realesrgan.sh input_480p.mp4 upscaled_1080p.mp4 realesr-animevideov3 2
./scripts/master_render.sh <upscaled_video.mp4> <tts.wav> <bgm.mp3> <subtitles.ass> final_1080p.mp4

# 2. 检测全片集成响度
ffmpeg -i final_1080p.mp4 -af ebur128 -f null - 2>&1 | grep -A 5 "Integrated loudness"
```

### 5.2 检查清单

- [x] **音画同步**：本地 `Qwen3-TTS-12Hz-0.6B-CustomVoice-bf16` 热合成耗时 `0.75s`；单镜动态帧档位对齐实测 `3.52s` 干声自动匹配 `97` 帧（`4.04s`，尾部留白 **0.52s**，落在 `0.2s–0.8s`）；6 镜头 30s 样片各镜台词（`2.08s–3.04s`）亦均无截断。
- [x] **超分画质**：`realesrgan-ncnn-vulkan` (`realesr-animevideov3 -s 2`) 56 帧耗时 `4.53s`（30s 全片 744 帧耗时 `54.64s`），1080p 截图线条锐利、无糊块。
- [x] **响度均衡**：`loudnorm=I=-15` 调节后全片 30s `ebur128` 实测 `Integrated loudness` 为 **-15.8 LUFS**（稳落 **-16 ~ -14 LUFS** 区间），中文字幕与 3 轨人声清晰。
- [x] **压制耗时**：30 秒（实测 `31.08s`）`1080p h264_videotoolbox` 硬件压制仅耗时 **1.79s–2.30s**（`≤ 15s`）。

---

## 6. M5 验收：科普混剪与通宵投产

### 6.1 三项必测项目

1. **动静混剪测试**：提交含 4 条 `h3_video` + 6 条 `motion_graphic` 的模具 A（科普）剧本，确认自动分流 ComfyUI 与 Remotion。
2. **断点续传破坏性测试**：启动多镜头混剪队列，跑到第 4 镜 `running` 状态时注入真实 `SIGINT` 中断，再重新启动队列。
3. **通宵耐力压测**：使用 `caffeinate -i -m` 下发 **24 条 5 秒镜头**（2 分钟成片量）的连续队列并校验完成率与耗时衰减。

### 6.2 检查清单

- [x] 10 镜科普混剪耗时 `3.5 分钟`（10/10 成功），统一对齐 **24fps / 1920×1080** 拼接耗时 `2.84s`，Remotion 卡片与 FastH3 动态片段过渡清晰、0 黑帧。
- [x] 第 4 镜 `SIGINT` 强杀重启后，队列直接从第 4 镜继续完成（耗时 `0.2 分钟`），前 3 镜已生成视频 `mtime` 完全不变（未被覆盖重算）。
- [x] 24 镜头 × 5 秒通宵队列总耗时 `26.7 分钟`，完成率 **24 / 24（100%）**，0 失败、0 黑帧，Swap 稳定无抖动。
- [x] 第 24 条镜头耗时（`68.4s`）相比第 1 条（`66.5s`）衰减仅 **2.86%**（远优于 **≤ 20%** 红线；全程单镜稳定 `66.4s–68.4s`）。
- [x] 2 分钟（`124.23s`）全片 1080p 硬压输出耗时 `5.68s`，输出完整日志报告。

---

## 7. 本机实测数据记录表（随执行填入）

> 以下记录表仅填写本机真实运行后的实测数据，切勿将方案估算值直接当作实测值填入。

| 验收项 | 目标红线 | 本机实测值 | 测试日期 | 判定 |
| :--- | :--- | :--- | :--- | :---: |
| M1 模型目录总占用 | ~261 GB（三模式完整去重） | **261G**（`FL2VA` + `Ref2VA` 软链去重 + `FastH3-4step`） | 2026-11-28 | ✅ |
| M1 FastH3 冷启动 / 热启动耗时 | 热启动 ≤ 40s | 冷启动 **43.52s–48.35s** / 热启动 **25.08s**（768×448, 49 frames） | 2026-11-28 | ✅ |
| M1 FastH3 / Ref2VA 峰值内存 | ≤ 48 GB（`0 swaps`） | RSS **9.80 GB / 9.77 GB**；`peak memory footprint` **21.31 GiB / 19.63 GiB**（`0 swaps`） | 2026-11-28 | ✅ |
| M2 3 轮后可用内存偏差 | 基线 ±3 GB | 基线 `36.36 GB` ➔ `37.59 / 37.36 / 37.16 GB`（偏差 `+0.80 ~ +1.23 GB`，`0` 黑帧） | 2026-11-28 | ✅ |
| M3 阶段 A 出图与 30s 样片 | 单角重绘正常 / 0% 黑屏 | `Z-Image` 冷启 `30.1s` / 热启 `10.0s`；6×5s `Ref2VA` 共 `14.54m`（每镜 `144.5s–144.6s`，`0` 黑帧） | 2026-11-28 | ✅ |
| M4 30s 硬件压制耗时与 LUFS | ≤ 15s / -16~-14 LUFS | **1.79s–2.30s**（31.08s 1080p） / **-15.8 LUFS**；`Qwen3-TTS` 热启 `0.75s`；超分 `54.64s` | 2026-11-28 | ✅ |
| M5 24 镜第 1 镜 vs 第 24 镜耗时 | 衰减 ≤ 20% | 第 1 镜 `66.5s` vs 第 24 镜 `68.4s`（衰减 **2.86%**，24/24 成功，总耗时 `26.7m`） | 2026-11-28 | ✅ |
