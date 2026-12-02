# aividfactory

> Pure-local AI Video Factory architecture, engineering SOP, acceptance checklist, and troubleshooting guide for **Apple Silicon (M5 Max / 64GB Unified Memory)**.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![中文](https://img.shields.io/badge/lang-简体中文-blue.svg)](./README.md)

**aividfactory** packages an end-to-end offline AI video production blueprint into a clean open-source subproject under AstraX. By combining **ComfyUI** orchestration with the native **`h3-metal`** Metal engine, local **Ollama/MLX** scripting, **Qwen3-TTS / Fish Speech** dubbing, **Remotion** motion graphics, and **VideoToolbox** hardware encoding, it targets **2–5 minutes of finished 1080p video per day** (and up to **5–10 minutes/day** for science explainers) completely offline.

---

## Documentation Structure

0. **[USER-MANUAL.md](./docs/USER-MANUAL.md)** — Complete end-to-end user manual (setup, service startup, Workbench UI, CLI overnight batch queue, TTS/upscaling, and troubleshooting).
0+. **[MAINTENANCE-MANUAL.md](./docs/MAINTENANCE-MANUAL.md)** — System maintenance manual (health checks, memory/disk/symlink maintenance, queue state recovery, upgrades, and emergency SOPs).
1. **[01-ARCHITECTURE-DESIGN.md](./docs/01-ARCHITECTURE-DESIGN.md)** — Structural design plan, three-mold abstraction (`science` / `drama` / `kids`), system topology, four-stage decoupling, and storage budget.
2. **[02-IMPLEMENTATION-PLAN.md](./docs/02-IMPLEMENTATION-PLAN.md)** — Master M1–M5 roadmap and step-by-step implementation SOP.
3. **[03-ACCEPTANCE-CHECKLIST.md](./docs/03-ACCEPTANCE-CHECKLIST.md)** — Hard DoD gates, verification commands/scripts, interactive checklists, and Apple M5 Max + 64GB observed benchmark log.
4. **[04-TROUBLESHOOTING-AND-LESSONS.md](./docs/04-TROUBLESHOOTING-AND-LESSONS.md)** — 16 real-world pitfalls, root causes, fixes, and preventative checklists.

Also included: [GITLAB_ARTICLE_GUIDE.md](./docs/GITLAB_ARTICLE_GUIDE.md).

---

## Quick Verification

```bash
python3 -m unittest discover -s tests -v
```

---

## Upstream Credits & Ecosystem

- **Inference Engine**: [`zuiho-kai/h3-metal`](https://github.com/zuiho-kai/h3-metal) (based on `antirez/h3.c`)
- **ComfyUI Node Bridge**: [`skaiy/wild-h3c-comfyui`](https://github.com/skaiy/wild-h3c-comfyui)
- **Workbench UI / Backend**: [`brokenmoonbeam/lumenx-comfyui`](https://github.com/brokenmoonbeam/lumenx-comfyui)
- **Pipeline & Workflow References**: `BitraAI/ai-film-director`, `ZC89757/story-claw`, `janishar/h3c-studio`, `rookiestar28/MiniMaxH3-Studio`
