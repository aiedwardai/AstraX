# GitLab 技术文章写作指南与参考模板

> 本文档说明如何将 [01. 结构设计规划](./01-ARCHITECTURE-DESIGN.md)、[02. 一级规划与实施](./02-IMPLEMENTATION-PLAN.md)、[03. 检查验收文档](./03-ACCEPTANCE-CHECKLIST.md) 与 [04. 问题复盘与避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md) 转化为一篇高可读性、适合团队沉淀或技术分享的 **GitLab 文章**（适用于 GitLab Wiki、GitLab Pages 博客、或项目深度技术文档）。

---

## 1. 先区分三类 GitLab 文档的角色（避免写混）

同一个项目在 GitLab 里通常有三种载体，职责不要混在一起：

| 载体位置 | 面向读者 | 核心诉求 | 建议篇幅与内容 |
| :--- | :--- | :--- | :--- |
| **仓库 `README.md`** | 协作者 / 新人 / 未来的自己 | 5 分钟看懂这是什么、怎么跑起来 | 一句话定位 + Mermaid 架构图 + 硬件门槛 + 快速启动入口 + 链接到实施手册 |
| **GitLab Wiki / 工程文章** | 团队研发 / 技术评审 / 技术读者 | 看懂 **为什么这么设计**、踩了什么坑、怎么验证 | **决策复盘 + 架构取舍 + 关键防坑机制 + M1–M5 验收标准**（重点推荐按此体裁写“文章”） |
| **`docs/01`–`04` 核心工程文档** | 一线实施人 / 审校人 | 结构、实施、验收、避坑各司其职 | 完整体系（架构规划 / 实施 SOP / DoD 检查表 / 问题复盘） |

> **核心原则**：**GitLab 文章不要写成“命令大全”**。把大段脚本和安装步骤留在实施手册里，文章正文用**“问题 → 取舍 → 机制 → 验收证据”**来叙事，代码只贴 10–20 行最核心的逻辑骨架，其余通过相对路径链接过去。

---

## 2. GitLab 文章的标题与结构设计

### 2.1 标题备选（“硬件约束 + 核心手段 + 业务结果”）

- **工程复盘风（推荐）**：《在 64GB M5 Max 上搭建纯本地 AI 视频工厂：架构取舍、防 OOM 实践与验收体系》
- **开源拼装风**：《不造轮子：基于 h3-metal + ComfyUI + LumenX 拼装纯本地 AI 视频生产线》
- **问题驱动风**：《从 480p 到日产 5 分钟成片：Apple Silicon 本地多模态视频工厂落地手记》

### 2.2 推荐文章骨架（7 个章节）

1. **TL;DR 摘要与关键指标卡**：用 3 句话交代硬件（M5 Max 64GB）、约束（纯离线、不爆内存）、目标（日产 2–5 分钟、覆盖三类视频），附关键基准参考值（如单镜 ~18.2s 热启动、三模式去重后 ~261GB SSD 占用）。
2. **业务需求与“三模具”抽象**：解释为什么不把科普、漫剧、少儿动画做成三套系统，而是抽象成“一套底座 + 三套模具”（附对比表，突出“科普动静 4:6”和“少儿 480p + 动漫超分”的性价比逻辑）。
3. **架构选型与开源复用策略**：
   - 讲清楚“为什么没有选纯 PyTorch MPS，也没有完全手写 CLI 胶水”，而是用 `wild-h3c-comfyui` 把 ComfyUI 编排和 `h3-metal` 原生速度合体。
   - 讲清楚为什么基于 `lumenx-comfyui` 二开而不是从零写前端/队列。
   - 使用 **GitLab 原生 Mermaid** 绘制系统架构图（比 ASCII 图在 GitLab 网页端展示效果更好）。
4. **最值得分享的 4 个工程避坑点（文章干货核心）**：
   - **坑 1：64GB 统一内存隐形 OOM**（Ollama 常驻、ComfyUI 显存缓存、并发 > 1）→ 阶段解耦 + `keep_alive: 0` + `/free` + 串行锁。
   - **坑 2：多镜头一致性与权重拆分** → `Ref2VA` 与 `FL2VA` 不混用、固定角色照 + 上一镜末帧作为 `--ref-image`、共享组件软链接去重。
   - **坑 3：“退出码 0 但全黑”的假成功** → `ffmpeg blackdetect` 自动校验兜底。
   - **坑 4：TTS 音画错位与通宵休眠** → 帧档位向上对齐 + `realesrgan-ncnn-vulkan` 隔离显存 + `caffeinate` + `queue_state.json` 断点续传。
5. **可量化的“一票否决”验收体系（M1–M5）**：
   - 用一张总表列出 M1–M5 的交付物与硬性 DoD（如 RSS ≤ 48GB、基线 ±3GB 回落、黑屏率 0%、-16 ~ -14 LUFS、24 镜通宵衰减 ≤ 20%）。
   - 贴入 GitLab Task List（`- [ ]`），方便直接在 GitLab 中追踪落地进度。
6. **实测记录与已验证边界（留白区，随执行补齐）**：
   - 明确区分“方案预设/社区参考值”与“本机实际跑出来的数据”（例如 M1 实测耗时与 RSS、M5 夜间 24 镜耗时曲线），避免把预期值写成已测结果。
7. **参考资料与工程入口**：链接回仓库的 `docs/01`–`04` 系列文档及各上游 GitHub 仓库。

---

## 3. 善用 GitLab 原生 Markdown 特性

1. **Mermaid 流程图 / 时序图**：GitLab 原生渲染 ```` ```mermaid ```` 代码块，非常适合画“阶段 A 人工审核 ➔ 清场 ➔ 阶段 B 夜间串行”的状态流。
2. **折叠块（`<details>`）**：若必须在文章中放脚本（如 `verify_m1.sh` 或 `verify_m2.py`），用 HTML `<details><summary>点击展开完整脚本</summary>...</details>` 收起，保证正文阅读流畅。
3. **任务清单（Task Lists）**：使用 `- [ ] M1：...` 在 GitLab Wiki / Issue 中形成可勾选进度条。
4. **文档内链**：用相对路径链接仓库文件（如 `[使用手册](./USER-MANUAL.md)`、`[实施规划](./02-IMPLEMENTATION-PLAN.md)`、`[验收清单](./03-ACCEPTANCE-CHECKLIST.md)`、`[避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)`），确保代码更新与文章解耦。

---

## 4. 可直接套用的 GitLab 文章模板（Markdown 草稿）

````markdown
# 在 64GB M5 Max 上搭建纯本地 AI 视频工厂：架构取舍与防 OOM 实践

> **TL;DR**：基于 `h3-metal` + `wild-h3c-comfyui` + `lumenx-comfyui` 二开，在 Apple M5 Max（64GB）上搭建全离线视频流水线，通过“480p 生成 + 本地超分 + 阶段内存清场 + 三模具路由”，实现科普、漫剧与少儿动画的无人值守夜间生产。  
> 详细规划与脚本见：[使用手册](./USER-MANUAL.md) · [01 结构规划](./01-ARCHITECTURE-DESIGN.md) · [02 实施计划](./02-IMPLEMENTATION-PLAN.md) · [03 验收清单](./03-ACCEPTANCE-CHECKLIST.md) · [04 避坑指南](./04-TROUBLESHOOTING-AND-LESSONS.md)

## 一、我们要解决什么问题？

（简述 3 个硬约束：纯离线隐私/零 API 成本、64GB 统一内存上限、日产 2–5 分钟稳定产能）

## 二、业务抽象：一套底座，三套“产品模具”

| 模具 | 适用内容 | 核心生产策略 | 后处理与画质策略 |
| :--- | :--- | :--- | :--- |
| 模具 A：科普 | 信息密度高 | 40% H3 动态 + 60% Remotion 图解 | 统一 24fps + TTS + 字幕 |
| 模具 B：漫剧 | 多镜头连续叙事 | 角色定妆照 + Ref2VA + 末帧接力 | 通用超分 + LUT |
| 模具 C：少儿动画 | 高风格化低幼内容 | 480p 绘本/粘土风 + 固定主角 | `realesr-animevideov3` 升 1080p |

## 三、总体架构与技术取舍

```mermaid
flowchart LR
    UI["Web 工作台 (Next.js 14)"] --> API["总控后端 (FastAPI)"]
    API -->|剧本/分镜| LLM["Ollama / MLX (用完 keep_alive=0)"]
    API -->|科普静态 60%| Remotion["Remotion CLI (1080p/24fps)"]
    API -->|生图与视频| Comfy["ComfyUI (/free 清场)"]
    Comfy -->|Wild H3C 节点| H3["h3-metal (纯 Metal 引擎)"]
    API -->|配音| TTS["Qwen3-TTS / Fish Speech"]
    H3 --> Post["realesrgan-ncnn-vulkan + FFmpeg videotoolbox"]
    Remotion --> Post
    TTS --> Post
```

（用 2–3 段说明：为什么用 `wild-h3c-comfyui` 融合路线 1/2；为什么基于 `lumenx-comfyui` 二开而非从零搭建）

## 四、落地中最容易踩的 4 个工程坑

1. **隐形 OOM 杀手**：LLM、Flux 与 H3 抢占 64GB 内存 → 阶段 A/B 强制解耦 + `keep_alive: 0` + `/free`。
2. **多镜头一致性与磁盘去重**：`Ref2VA` 不与 `FL2VA` 混用，末帧走 `--ref-image`；以 `FL2VA` 为底座向 `Ref2VA` 建软链接，省约 72GB。
3. **黑屏“假成功”**：`h3-metal` 偶发返回码 0 但全黑 → 必过 `ffmpeg blackdetect`。
4. **音画错位与通宵休眠**：TTS 时长向上对齐 `[49, 73, 97, 121]` 帧档位；`caffeinate -i -m` + `queue_state.json` 断点续传。

## 五、分阶段 Milestone 与验收红线（DoD）

- [ ] **M1 算力底座**：`h3-metal` 编译 + 权重去重，峰值 RSS ≤ 48GB，0 黑屏
- [ ] **M2 内存清场**：`Ollama -> 卸载 -> /free -> H3` 连续 3 轮，可用内存回落至基线 ±3GB
- [ ] **M3 样片闭环**：`lumenx-comfyui` 二开，模具 C 6 镜头 30s 样片角色一致、单图重绘可用
- [ ] **M4 成片质量**：TTS 帧对齐 + 动漫超分 + 硬件压制（≤ 15s），响度 -16 ~ -14 LUFS
- [ ] **M5 正式投产**：Remotion 混剪 + 强杀断点续传 + 24 镜头通宵压测衰减 ≤ 20%

<details>
<summary>点击查看 M1–M5 核心验收命令索引（详见实施手册）</summary>

- M1：`./verify_m1.sh`
- M2：`python3 verify_m2.py`
- M4：`ffmpeg -i final_1080p.mp4 -af ebur128 -f null -`
- M5：`caffeinate -i -m python3 night_worker.py`

</details>

## 六、本机实测数据记录（待执行后填入）

| 检查项 | 目标红线 | 本机实测值 | 状态 |
| :--- | :--- | :--- | :--- |
| 去重后模型目录占用 | ~261GB（三模式完整去重） | _待测试_ | ⬜ |
| FastH3 480p 热启动耗时 | ≤ 40s | _待测试_ | ⬜ |
| M1 Ref2VA 峰值 RSS | ≤ 48GB | _待测试_ | ⬜ |
| M5 24 镜头通宵衰减 | ≤ 20% | _待测试_ | ⬜ |
````
