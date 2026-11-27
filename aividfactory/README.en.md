# aividfactory

> Pure-local AI Video Factory architecture, engineering SOP, and modular tooling for **Apple Silicon (M5 Max / 64GB Unified Memory)**.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![中文](https://img.shields.io/badge/lang-简体中文-blue.svg)](./README.md)

**aividfactory** packages an end-to-end offline AI video production blueprint into a clean open-source repository. By combining **ComfyUI** orchestration with the native **`h3-metal`** Metal engine, local **Ollama/MLX** scripting, **Qwen3-TTS / Fish Speech** dubbing, **Remotion** motion graphics, and **VideoToolbox** hardware encoding, it targets **2–5 minutes of finished 1080p video per day** (and up to **5–10 minutes/day** for science explainers) completely offline.

> **Project Status**: Currently provides the complete architectural blueprint, M1–M5 verification scripts, configuration templates, and Python core modules/skeletons ready for local hardware bring-up and `lumenx-comfyui` integration.

---

## Core Architecture

```mermaid
flowchart LR
    UI["Web Workbench (Next.js 14 / lumenx-comfyui)"] --> API["FastAPI Orchestrator"]
    API -->|Script & Storyboard| LLM["Ollama / MLX (keep_alive: 0 unload)"]
    API -->|Science 60% MG| Remotion["Remotion CLI (1080p / 24fps)"]
    API -->|Image & Video| Comfy["ComfyUI (/free memory purge)"]
    Comfy -->|Wild H3C Nodes| H3["h3-metal (Pure Metal Engine)"]
    API -->|Voiceover| TTS["Local TTS (Qwen3-TTS / Fish Speech)"]
    H3 --> Post["realesrgan-ncnn-vulkan + FFmpeg videotoolbox"]
    Remotion --> Post
    TTS --> Post
```

### Three Pluggable Production Molds

| Mold | Product Type | Generation & Routing Strategy | Upscale & Post-Processing |
| :--- | :--- | :--- | :--- |
| **Mold A (`science`)** | Science / Explainer | **40% `FastH3`** dynamic shots + **60% Remotion** motion graphics | Remotion native 1080p/24fps + H3 light sharpen, unified 24fps |
| **Mold B (`drama`)** | AI Comic / Short Drama | Character sheets + **Ref2VA** with previous-shot last-frame chaining | General RealESRGAN + cinematic LUT |
| **Mold C (`kids`)** | Kids Animation *(First Pilot)* | 480p clay/storybook style with locked characters via **Ref2VA** | `realesr-animevideov3 -s 2` to crisp 1080p |

---

## Key Engineering Safeguards (64GB Unified Memory)

1. **Stage Decoupling & Memory Purge**: Never hold LLM, Flux, and H3 simultaneously in 64GB unified memory. Unload Ollama immediately (`keep_alive: 0`), call ComfyUI `POST /free` between Stage A (images) and Stage B (video), and lock `MAX_VIDEO_CONCURRENCY=1`.
2. **Weight Isolation & Symlink Deduplication**: Do not mix `FL2VA` and `Ref2VA` in a single generation. Share text encoder & VAE components (~62 GB) via symlinks; keep ~140–160 GB SSD free for `Ref2VA` + `FastH3-4step`.
3. **Black-Screen Guardrail**: `h3-metal` can occasionally exit `0` with an all-black video under memory pressure. Every clip is checked with `ffprobe` and `ffmpeg blackdetect`.
4. **TTS-to-Frame Alignment & Overnight Queue**: Align H3 frame counts to valid buckets (`[49, 73, 97, 121]`) from measured TTS duration, and run overnight batches under `caffeinate -i -m` with `queue_state.json` resume support.

---

## Milestone Roadmap (M1–M5)

| Milestone | Scope | Hard Acceptance Gate (DoD) |
| :--- | :--- | :--- |
| **M1** | `h3-metal` compile + weight symlink dedup | `./h3 --info` passes; RSS ≤ 48 GB; 0 black-screen clips (`scripts/verify_m1.sh`) |
| **M2** | ComfyUI + `wild-h3c-comfyui` + memory purge | 3 consecutive rounds of `Ollama → unload → /free → H3`; free RAM within ±3 GB (`scripts/verify_m2.py`) |
| **M3** | `lumenx-comfyui` fork + 30s Kids Animation pilot | 6-shot character consistency; single-image redraw works; 0 black frames |
| **M4** | Local TTS + `realesrgan-ncnn-vulkan` + VideoToolbox | No clipped speech (0.2–0.8s tail); loudness `-16 ~ -14 LUFS`; 30s encode ≤ 15s (`scripts/master_render.sh`) |
| **M5** | Remotion Science branch + overnight queue | 4 H3 + 6 MG seamless 24fps; Ctrl+C resume; 24-shot overnight ≤ 20% slowdown |

See [docs/IMPLEMENTATION_MANUAL.md](./docs/IMPLEMENTATION_MANUAL.md) for the complete step-by-step execution guide.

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
