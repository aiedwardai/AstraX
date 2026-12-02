# 04. 问题复盘与避坑指南（Troubleshooting & Lessons Learned）

> 本文档沉淀 **aividfactory** 在方案设计、工程集成与仓库落地过程中已识别的典型问题、根本原因与解法，帮助下一次同类项目直接避坑、少犯重复错误。  
> 相关文档：[01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md) · [02. 一级规划与实施](./02-IMPLEMENTATION-PLAN.md) · [03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md)

---

## 1. 架构与硬件资源类问题（64GB 统一内存红线）

### 问题 1：多服务同时驻留导致 64GB 隐形 OOM 或疯狂 Swap
- **现象**：单测生图或单测 H3 都正常，但全流程串联跑批量任务时，macOS 内存压力瞬间变红，渲染速度雪崩甚至进程被系统强杀。
- **根因**：64GB 统一内存被 **Ollama（LLM）+ Flux 生图 + H3 33B + TTS** 共同瓜分。很多脚本只解耦了生图和视频，却忘了 Ollama 默认会常驻内存，或队列并发未锁死导致两个视频任务重叠。
- **解决方案**：
  1. 每次 Ollama 调用完成后，立即发一次 `{"model": ..., "keep_alive": 0}` 强制卸载；
  2. 阶段 A（批量出图）与阶段 B（视频渲染）强制拆开，切换前必须调 ComfyUI `POST /free`（`unload_models: true, free_memory: true`）；
  3. 后端锁死 `MAX_VIDEO_CONCURRENCY=1`；
  4. 若 M1 测出 Ref2VA 峰值 RSS 接近 ≥ 52GB，则在 M2 节点参数中开启 `h3-metal` 的 SSD streaming 档位。
- **下一次防错原则**：**多大模型串联先画“内存生命周期图”**——在调度设计阶段就明确每个模型何时加载、何时必须显式卸载，并写进 M2 多轮循环压测。

### 问题 2：纯 PyTorch MPS 调度损耗大 vs 纯 CLI 难维护的选型纠结
- **现象**：最初以为只能在“纯 ComfyUI（慢但直观）”和“手写 CLI 胶水（快但难调）”之间二选一。
- **根因**：未调研到社区已出现的混合形态封装节点。
- **解决方案**：采用 `zuiho-kai/h3-metal`（纯 C/Metal 引擎）+ `skaiy/wild-h3c-comfyui`（ComfyUI 自定义节点），在 ComfyUI 画布和统一 API 中直接吃满原生 Metal 速度。
- **下一次防错原则**：**重算力链路立项前先做“封装层调研”**，优先确认是否已有 CLI-to-ComfyUI/MCP 桥接插件，避免在纯 Python 框架损耗上硬耗时间。

### 问题 3：超分模型在 PyTorch 里跑与视频生成争抢内存
- **现象**：480p 升 1080p 若使用基于 PyTorch 的超分节点，容易把刚释放的内存再次占满并留下缓存碎片。
- **解决方案**：超分阶段脱离 PyTorch，直接调用轻量的 **`realesrgan-ncnn-vulkan`** 独立 CLI 进程（动漫用 `realesr-animevideov3 -s 2`），用完即退出释放全部内存。

---

## 2. 视频生成与模型使用类问题

### 问题 4：`h3-metal` 退出码为 0 但输出全黑/花屏（“假成功”）
- **现象**：批处理脚本以为返回码 0 就代表成功，第二天早上收菜发现几条片段是全黑画面。
- **根因**：在内存吃紧或参考图输入异常时，底层命令行偶发正常退出但写出黑帧文件。
- **解决方案**：**绝不以文件存在或 exit code = 0 作为唯一成功判据**。每条切片必须经过 `ffprobe`（确认同时含 video/audio 流）与 `ffmpeg -vf blackdetect=d=1.5:pix_th=0.10`（封装于 [comfyui_client.py](../src/aividfactory/comfyui_client.py) 的 `is_black_video()`），命中黑屏则触发 `/free` 清场并自动重试。

### 问题 5：多镜头硬锁首尾帧反而崩坏，且 `FL2VA`/`Ref2VA` 权重误混用
- **现象**：在多镜头漫剧/动画中同时尝试首尾帧与多图参考，出现报错或画面畸变；或者强锁 `--first-frame` 导致动作僵硬、转场突兀。
- **根因**：MiniMax H3 拆分为 `FL2VA`（首尾帧）和 `Ref2VA`（多模态参考）两套权重，单次生成不能混用。
- **解决方案**：多镜头连贯统一采用 **固定 `Ref2VA` 角色定妆照组 + 上一镜提取的末帧作为下一镜的 `--ref-image`**（`extract_last_frame()`）。

### 问题 6：双版本权重重复下载且软链接方向写反（实测源码纠偏）
- **现象**：原方案规划只下载 `Ref2VA/*` 并向 `FL2VA` 建软链接（且忽略 `FL2VA/transformer`）；或全量下载整个 HuggingFace 仓库（`MiniMax-H3` 完整版含顶层副本达 464GB + `FastH3` 138GB）。
- **根因**：查阅 `h3-metal/h3.c` 源码 `h3_load_dir()` 发现，引擎**强制校验** `FL2VA/transformer/config.json`、`FL2VA/tokenizer/tokenizer.json`、`FL2VA/text_encoder`、`FL2VA/video_vae/source`、`FL2VA/audio_vae`，而把 `Ref2VA` 视为可选目录；并且 `video_vae` 权重实际位于 `FL2VA/video_vae/source/` 下。
- **解决方案**：
  1. 必须以 `FL2VA/*`（~134 GiB）为底座下载；
  2. `Ref2VA` 仅下载 `Ref2VA/transformer/*`（~62 GiB），其余 `text_encoder`、`tokenizer`、`processor`、`video_vae`、`audio_vae`、`model_index.json` 反向软链接到 `../FL2VA/$item`（省 ~72 GiB）；
  3. `FastH3` 仅下载 `transformer/*`（~65 GiB）到 `FastH3-4step/`，总占用压至 ~261 GiB；同时注意 `h3.c` 明确禁止 `--fasth3` 与 `--ref-image` 混用。

### 问题 7：单独拷贝 `./h3` 二进制导致运行时找不到着色器崩溃
- **现象**：编译出 `./h3` 后若把它单独挪到 `/usr/local/bin/` 或其他目录执行，启动即报错。
- **根因**：`h3-metal` 运行时会按相对路径读取同目录下的 `h3_shaders.metal`。
- **解决方案**：**保留整个 `h3-metal` 编译目录原地不动**，在配置中直接指向该目录下的可执行文件完整路径。

---

## 3. 音画同步与夜间无人值守类问题

### 问题 8：H3 原生直出中文语音含糊/乱码，且与视频时长错位
- **现象**：依赖 H3 原生直接出中文台词经常吞字或音色漂移；改用本地 TTS 后，又因台词时长（如 3.7s）与固定帧数档位不匹配导致“话没说完就切镜”。
- **解决方案**：
  1. 明确分工：本地 TTS（Qwen3-TTS / Fish Speech）负责清晰干声，H3 只负责画面与环境音（混音时将 H3 音轨压低至 `volume=0.12`）；
  2. 在 [audio_service.py](../src/aividfactory/audio_service.py) 中先测干声时长，再按 `(audio_sec + 0.4s) * fps` 向上匹配 H3 合法帧档位 `[49, 73, 97, 121]`。

### 问题 9：macOS 夜间自动休眠导致通宵队列中断、重跑浪费算力
- **现象**：挂机跑通宵时，屏幕熄灭后系统进入休眠挂起渲染进程；或者中途报错退出后只能从第 1 镜重跑。
- **解决方案**：
  1. 启动队列必须加 `caffeinate -i -m` 防休眠；
  2. 队列状态持久化至 `queue_state.json`（见 [night_worker.py](../src/aividfactory/night_worker.py)），跳过 `status == "done"` 镜头实现断点续传，单镜最多重试 2 次后标记 `failed` 跳过，绝不卡死整条队列。

---

## 4. 工程与仓库管理类问题（本次梳理过程中的经验）

### 问题 10：Python 3.9 环境兼容性与三方库强依赖导致纯本地测试失败
- **现象**：macOS 系统默认 Python 为 `3.9.6`，若使用 Python 3.10+ 联合类型语法或在模块顶层直接 `import requests`，在未安装三方库的环境中连跑纯逻辑单元测试都会 `ImportError`。
- **解决方案**：所有模块统一加 `from __future__ import annotations` 配合 `typing` 泛型；把 `requests` 改为在 HTTP 请求函数内懒加载，使核心路由、帧对齐和队列逻辑实现 **零三方依赖可测试**。

### 问题 11：使用 GitHub PAT 推送时修改 `.github/workflows/*.yml` 被远程拒绝
- **现象**：`git push` 报错 `refusing to allow a Personal Access Token to create or update workflow ... without workflow scope`。
- **解决方案**：当 PAT 未勾选 `workflow` 权限时，不要在同一次提交修改 `.github/workflows/`；应先保持 CI 工作流不变完成代码推送，或在本地配置具备完整权限的凭据后再单独更新 CI。

### 问题 12：文档/脚本中的敏感信息与“未实测当成已实测”风险
- **现象**：整理仓库时容易把个人本机绝对路径、局域网 IP、或临时传入的 GitHub Token 写入文件/日志；或把方案里的理论估算耗时当成“已实测数据”写进 README。
- **解决方案**：
  1. 推送前强制全量扫描敏感正则（真实用户名目录、内网 IP、GitHub PAT / API Key 前缀等），任何测试 Token 使用后立即吊销；
  2. 在验收文档中专设“本机实测数据记录表”，严格区分“参考指标/红线”与“本机实测结果”。

### 问题 13：`lumenx-comfyui` 与 `wild-h3c-comfyui` 上游接口差异（源码排查发现）
- **现象**：原方案假设 `lumenx-comfyui` 直接调原生 ComfyUI `/prompt` 接口，且假设 `wild-h3c-comfyui` 原生自带 `--fasth3` 勾选框与多独立 `LoadImage` 槽位。
- **根因**：阅读上游源码发现：
  1. `lumenx-comfyui/src/models/comfyui_client.py` 实际对接的是 ZEALMAN 面板接口（`/api/workflow/generate` 等），且 `.env` 变量名为 `LLM_MODEL_NAME`；
  2. `wild-h3c-comfyui/nodes.py` 面向 `antirez/h3.c` 封装，通过同目录 `config.json` 配置路径，`ref_images` 为单个 batch `IMAGE` 输入，且暂未暴露 `h3-metal` 专属的 `--fasth3` / `--use-int8-row-fc2` 参数及 `H3_VAE_BF16=1`。
- **解决方案**：M2 中启动 ComfyUI 时注入 `H3_VAE_BF16=1` 并按需给 `wild-h3c-comfyui` 补充 `--fasth3`/`--use-int8-row-fc2` 选项；M3 中用原生 `/prompt` + `/history` + `/upload/image` + `/free` 适配器替换 `lumenx-comfyui` 的 ZEALMAN 客户端实现。

### 问题 14：macOS 静态 `ffmpeg` / `libass` 烧录中文字幕报 `PingFangUI.ttc` 无权限
- **发生阶段**：M4（后期字幕烧录）
- **现象与日志**：`[Parsed_ass] Error opening font: '/System/Library/PrivateFrameworks/FontServices.framework/Resources/Reserved/PingFangUI.ttc'`，中文字形回退失败变成方框/缺失。
- **根本原因**：新版 macOS 将 `PingFang` 放入系统受保护的 `FontServices/Reserved` 目录，独立静态编译的 `ffmpeg` (`libass`) 无法直接读取。
- **解决方案**：在 ASS 样式中使用可公开读取的系统字体 `STHeiti`，并在 [master_render.sh](../scripts/master_render.sh) 中于 Darwin 系统自动附加 `:fontsdir=/System/Library/Fonts`。
- **防再犯措施**：每次新环境首次烧录字幕时抽帧实检汉字显示，`blackdetect` 与抽帧并行核验。

### 问题 15：`realesrgan-ncnn-vulkan` 经软链接调用时触发 `Segmentation fault: 11`
- **发生阶段**：M4（动漫超分批处理）
- **现象与日志**：通过 `~/.local/bin/realesrgan-ncnn-vulkan` 软链接执行时，`-m` 指向 `~/.local/bin/models`（不存在）引发段错误退出码 `139`。
- **根本原因**：`command -v` 仅返回软链接路径而非真实目录，`realesrgan-ncnn-vulkan` 在模型目录缺失时未优雅报错而直接崩溃。
- **解决方案**：在 [upscale_realesrgan.sh](../scripts/upscale_realesrgan.sh) 中加入 `while [ -L "$BIN_PATH" ]` 递归解析符号链接，定位真实安装目录下的 `models/`。
- **防再犯措施**：命令行封装脚本若推算相对资源目录，必须先解引用软链接并校验目录存在。

### 问题 16：本地 Qwen3 思维标签与 Remotion 无头浏览器/黑屏误报坑
- **发生阶段**：M3 / M5
- **现象与日志**：
  1. `qwen3:14b` 返回内容携带 `<think>...</think>` 块导致剧本 JSON 解析偶发失败；
  2. Remotion 首次渲染尝试在线下载 Chrome Headless Shell（违反离线策略），且短文案深黑卡片会误触 `blackdetect=pix_th=0.10`；
  3. 30 秒带自然停顿对白的整片使用 `loudnorm=I=-16` 时综合响度易落至 `-16.7 LUFS`（略低于 `-16 LUFS` 红线）。
- **解决方案**：
  1. 在 `LLMAdapter.chat` 用正则提前剥离 `<think>.*?</think>`；
  2. [night_worker.py](../src/aividfactory/night_worker.py) 对 Remotion 自动注入 `--browser-executable` 复用本机 Google Chrome，并提高卡片背景亮度避开 `pix_th=0.10`；
  3. [master_render.sh](../scripts/master_render.sh) 将 `loudnorm` 目标设在 `I=-15`（居中对齐 `-16 ~ -14 LUFS`，实测稳定 `-15.8 LUFS`）。
- **防再犯措施**：长音频/带静默间隔的成片必须用实际成片跑 `ebur128` 验收，而不能只看参数名本身。

---

## 5. 下次项目启动前的“防错五连问”

1. **内存账算清了吗？** —— 并发模型峰值叠加是否会压穿可用内存，每个模型是否都有显式卸载动作？
2. **成功校验闭环了吗？** —— 是否存在“退出码 0 但产物损坏/黑屏”的假成功？
3. **断点续传做好了吗？** —— 长耗时任务中途强杀或单步失败时，能否跳过已完成项并继续？
4. **环境与依赖隔离了吗？** —— 跨语言/跨工具链（PyTorch / Vulkan / Metal / Node）是否避免互相抢资源？
5. **敏感物扫描过了吗？** —— 提交前是否确认无密钥、Token、本机用户名路径或虚假测试结论？

---

## 6. 新增问题记录模板（实施 M1–M5 期间持续追加）

```markdown
### 问题 X：<一句话描述故障现象>
- **发生阶段**：M1 / M2 / M3 / M4 / M5
- **现象与日志**：<贴关键报错或异常指标>
- **根本原因**：<定位到的根因>
- **解决方案**：<具体命令/参数/代码改动>
- **防再犯措施**：<如何固化到脚本或验收检查点中>
```

---

## 7. 后台管理平台实施期新增问题（2026-12-02）

> 本节记录 admin-platform 实施阶段闭环 9 项遗留问题时，**修复动作本身暴露出来的 5 个新缺陷**。完整验证证据见 `admin-platform/tests/遗留问题闭环与缺陷复盘.md`。

### 问题 17：备份 ID 秒级时间戳冲突，恢复前自备份覆盖源备份

- **发生阶段**：实施期 · 备份恢复功能验证。
- **现象与日志**：`create()` 与 `restore()` 内的自备份在同一秒执行，ID 同为 `backup_{ts}`，`mkdir(exist_ok=False)` 抛 `FileExistsError`。
- **根本原因**：ID 生成器只依赖秒级时间戳，没有随机源；同一事务内创建多个快照时必撞。
- **解决方案**：ID 改为 `backup_{ts}_{uuid4().hex[:6]}`。
- **防再犯措施**：**同一事务内创建多个快照/备份时，ID 必须有随机源**；代码评审检查所有 `mkdir(exist_ok=False)` 调用点。

### 问题 18：`cleanup_old` 漏查 `config_path`，DB 删了磁盘文件永不删

- **发生阶段**：实施期 · 快照清理功能代码审查。
- **现象与日志**：SQL 为 `SELECT id,version FROM snapshots`，代码用 `dict.get("config_path","")` 取到空串，`p.exists()` 恒 False。清理只删 DB 行，磁盘快照 JSON 一个不删。
- **根本原因**：SELECT 投影漏列，而 `dict.get()` 的默认参数静默掩盖了缺列，不抛错。
- **解决方案**：SELECT 补全 `id,version,config_path`。
- **防再犯措施**：**"删 DB 记录 + 删磁盘文件"的双写路径必须成对验证**，单测断言文件 `exists()`；警惕 `dict.get(key, default)` 掩盖投影缺列。

### 问题 19：磁盘门禁误用内存阈值，调低内存阈值会意外放宽磁盘门禁

- **发生阶段**：实施期 · 门禁策略修正。
- **现象与日志**：`Check("disk", ..., disk >= settings.min_free_gb)`——磁盘检查引用了内存红线变量。因实际磁盘 272GB 未暴露，但语义错误。
- **根本原因**：配置项复制粘贴时未区分"内存红线"与"磁盘红线"。
- **解决方案**：新增独立配置 `min_disk_gb`（环境变量 `ADMIN_MIN_DISK_GB`），磁盘检查改用它。
- **防再犯措施**：**阈值变量名必须带单位与对象**（`min_disk_gb` / `min_free_gb`）；门禁断言与提示文案的阈值来源一一对应。

### 问题 20：单镜重跑被空闲的 web :3000 阻塞

- **发生阶段**：实施期 · 一键重跑端点首次端到端验证。
- **现象与日志**：提交重跑后任务直接 failed，门禁报 `web=FAIL, lumenx=FAIL`，但单镜渲染只依赖 ComfyUI。
- **根本原因**：整片启动与单镜重跑共用全 5 服务健康检查，无关服务可用性被当成必要条件。
- **解决方案**：`preflight(single_shot=True)` 只保留 `comfyui` 检查，叠加磁盘/内存；整片仍查全服务 + 40GB 红线。
- **防再犯措施**：**前置检查按"本次操作实际依赖"裁剪**，不能图省事共用最严集合；新增门禁项时标注它服务的场景。

### 问题 21：验证脚本绕过公开 API 直写 SQL，列名写错导致测试中断

- **发生阶段**：实施期 · 快照清理验证脚本。
- **现象与日志**：`sqlite3.OperationalError: table app_settings has no column named val`（实际 schema 为 `key, value_json, updated_at`）。
- **根本原因**：测试脚本凭印象拼 SQL，未走被测模块的公开方法。
- **解决方案**：测试脚本改用 `db.set_setting(key, value)`，避开列名。
- **防再犯措施**：**测试脚本优先调用被测模块的公开方法**，不要自己写 SQL 直连表结构；schema 演进时测试才不会先于产品崩掉。

### 本轮新增防错三问（追加到 §5「防错五连问」）

6. **ID 生成器有随机源吗？** —— 同一事务内创建多个快照/备份，秒级时间戳是否可能碰撞？
7. **双写路径成对验证了吗？** —— 删 DB 记录的同时磁盘文件是否真删？`dict.get()` 是否掩盖了投影缺列？
8. **门禁按场景裁剪了吗？** —— 前置检查是否包含本次操作根本不依赖的服务？单镜是否被整片红线误伤？
