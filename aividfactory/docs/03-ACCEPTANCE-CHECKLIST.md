# 03. 检查验收文档（Verification & Acceptance Checklist）

> 本文档定义 **aividfactory** 在 M1–M5 每个阶段的客观验证方法、“一票否决”验收红线（DoD）以及可勾选的实测记录表。  
> 相关文档：[01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md) · [02. 一级规划与实施](./02-IMPLEMENTATION-PLAN.md) · [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

---

## 1. 验收总表（一票否决红线）

| 阶段 | 核心交付物 | 最关键的一票否决指标（DoD） | 验收脚本 / 工具 | 状态 |
| :--- | :--- | :--- | :--- | :---: |
| **M1** | `h3-metal` + 去重权重 | `./h3 --info` 正常；峰值 RSS **≤ 48GB**；热启动 ≤ 40s；0 黑屏 | [verify_m1.sh](../scripts/verify_m1.sh) | ⬜ |
| **M2** | ComfyUI + `wild-h3c-comfyui` | `Ollama → 卸载 → /free → H3` 连跑 3 轮成功；可用内存回落基线 **±3GB** | [verify_m2.py](../scripts/verify_m2.py) | ⬜ |
| **M3** | `lumenx-comfyui` 改造版 + 30s 样片 | 6 镜头主角一致；阶段 A 单图重绘可用；黑屏率 **0%** | `is_black_video()` + 前端联调 | ⬜ |
| **M4** | 本地 TTS + 超分 + 硬件压制 | 台词留白 **0.2–0.8s**；1080p 锐利；响度 **-16 ~ -14 LUFS**；压制 **≤ 15s** | `ffmpeg ebur128` + [master_render.sh](../scripts/master_render.sh) | ⬜ |
| **M5** | Remotion 科普路由 + 夜间队列 | 4 H3 + 6 MG 统一 24fps；强杀可续传；24 镜通宵 100% 且耗时衰减 **≤ 20%** | `Ctrl+C` 测试 + `caffeinate` 压测 | ⬜ |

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

- [ ] `du -sh ./MiniMax-H3` 占用符合预期（`Ref2VA` + `FastH3-4step` 约 140–160GB），软链接生效。
- [ ] `./h3 --info -d ./MiniMax-H3` 退出码为 `0` 且正确识别各子目录。
- [ ] `m1_verify_out/test_fasth3.mp4` 与 `test_ref2va.mp4` 经 `ffprobe` 校验均同时包含 `video` 与 `audio` 流。
- [ ] `ffmpeg blackdetect` 检出黑屏片段数为 `0`。
- [ ] FastH3 与 Ref2VA 峰值内存（RSS）均 **≤ 48 GB**（若 Ref2VA 接近 ≥ 52GB，记录并在 M2 开启 SSD streaming）。
- [ ] （常驻交互会话热启动测试）第 2 条 480p 片段渲染耗时 **≤ 40 秒**。
- [ ] 肉眼打开 `test_fasth3.mp4` 确认小黄鸭画面无严重撕裂且有环境音。

---

## 3. M2 验收：ComfyUI 桥接与内存清场

### 3.1 执行命令

确保本地 Ollama 与 ComfyUI（`:8188`）已启动后运行：

```bash
cd ~/ai-video-factory
python3 /path/to/aividfactory/scripts/verify_m2.py
```

### 3.2 检查清单

- [ ] ComfyUI 画布中 `Wild H3 Text to Video` 与 `Wild H3 Reference to Video` 均可手动出片并已导出 API JSON。
- [ ] `verify_m2.py` 连续 3 轮全自动返回 `success`（HTTP 200 且拿到有效输出），全程无人工干预。
- [ ] 每轮调用 Ollama `keep_alive: 0` 与 ComfyUI `/free` 后，系统可用内存能在 5 秒内回落至初始基线 **±3 GB** 内。
- [ ] 第 3 轮总耗时相比第 1 轮无明显衰减（无内存泄漏或严重 Swap 抖动）。

---

## 4. M3 验收：工作台联动与 30 秒样片闭环

### 4.1 验收场景

在改造后的 `lumenx-comfyui` Web 界面新建 **模具 C（少儿动画）** 项目，输入 6 镜头（每镜 5 秒，共 30 秒）故事并锁定 2 个固定主角。

### 4.2 检查清单

- [ ] **阶段 A 局部返工**：批量出图后，故意在界面删除 1 张图并触发“重绘单张”，可正常重出且不覆盖其他图。
- [ ] **阶段切换清场**：点击“审核通过”进入阶段 B 前，后端自动卸载 Ollama 并调用 ComfyUI `/free`。
- [ ] **跨镜连贯性**：第 2–6 镜自动带入固定主角照 + 上一镜末帧，成片中主角服装、发型、主色调保持一致。
- [ ] **零黑屏与零超时**：6 条切片经 `is_black_video()` 全部返回 `False`，前端无轮询超时报错，成功预览拼接后的 30 秒样片。

---

## 5. M4 验收：音画质量与硬件压制

### 5.1 验收命令

```bash
# 1. 运行混音与硬件压制
./scripts/master_render.sh <upscaled_video.mp4> <tts.wav> <bgm.mp3> <subtitles.ass> final_1080p.mp4

# 2. 检测全片集成响度
ffmpeg -i final_1080p.mp4 -af ebur128 -f null - 2>&1 | grep -A 5 "Integrated loudness"
```

### 5.2 检查清单

- [ ] **音画同步**：6 镜头成片中每句台词播完后留白在 **0.2s–0.8s** 之间，无台词被截断，无画面死等超过 1.5s。
- [ ] **超分画质**：`realesr-animevideov3 -s 2` 放大后同帧截图对比原 480p，卡通黑线锐利、无明显涂抹糊块。
- [ ] **响度均衡**：`Integrated loudness` 落在 **-16 LUFS ~ -14 LUFS**，各镜头音量平稳，TTS 人声清晰不被环境音/BGM 掩盖。
- [ ] **压制耗时**：30 秒 1080p `h264_videotoolbox` 硬件压制耗时 **≤ 15 秒**。

---

## 6. M5 验收：科普混剪与通宵投产

### 6.1 三项必测项目

1. **动静混剪测试**：提交含 4 条 `h3_video` + 6 条 `motion_graphic` 的模具 A（科普）剧本，确认自动分流 ComfyUI 与 Remotion。
2. **断点续传破坏性测试**：启动 10 镜头任务，跑到第 4 镜时直接 `Ctrl+C` 强杀后端进程，再重新启动队列。
3. **通宵耐力压测**：使用 `caffeinate -i -m` 下发 **24 条 5 秒镜头**（2 分钟成片量）的连续队列，锁屏/拔显示器放置一晚。

### 6.2 检查清单

- [ ] 科普混剪成片全片帧率严格统一（如 `24fps`），Remotion 图表页与 H3 动态页过渡自然、无音画漂移。
- [ ] `Ctrl+C` 强杀重启后，队列直接从第 4 镜继续，前 3 镜已生成的输出文件不被覆盖重算。
- [ ] 24 镜头通宵队列完成率 **100%**（单镜异常自动重试 ≤ 2 次后跳过记录，绝不阻塞整条队列）。
- [ ] 第 24 条镜头耗时相比第 1 条衰减 **≤ 20%**（确认无内存泄漏或严重热降频）。
- [ ] 次日早晨输出可直接发布的 `final_1080p.mp4` 及清晰日志报告（总耗时、成功/失败数）。

---

## 7. 本机实测数据记录表（随执行填入）

> 以下记录表仅填写本机真实运行后的实测数据，切勿将方案估算值直接当作实测值填入。

| 验收项 | 目标红线 | 本机实测值 | 测试日期 | 判定 |
| :--- | :--- | :--- | :--- | :---: |
| M1 模型目录总占用 | ~140–160 GB | _待实测_ | - | ⬜ |
| M1 FastH3 冷启动 / 热启动耗时 | 热启动 ≤ 40s | _待实测_ | - | ⬜ |
| M1 FastH3 / Ref2VA 峰值 RSS | ≤ 48 GB | _待实测_ | - | ⬜ |
| M2 3 轮后可用内存偏差 | 基线 ±3 GB | _待实测_ | - | ⬜ |
| M4 30s 硬件压制耗时与 LUFS | ≤ 15s / -16~-14 | _待实测_ | - | ⬜ |
| M5 24 镜第 1 镜 vs 第 24 镜耗时 | 衰减 ≤ 20% | _待实测_ | - | ⬜ |
