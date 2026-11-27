#!/usr/bin/env python3
"""M2 verification script: 3-round Ollama -> unload -> ComfyUI /free -> Wild H3 memory leak check."""

from __future__ import annotations

import json
import os
import subprocess
import time
import requests

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
OLLAMA_MODEL = os.getenv("LLM_MODEL", "qwen3:14b")
COMFY_URL = os.getenv("COMFYUI_BASE_URL", "http://127.0.0.1:8188")
WORKFLOW_H3 = os.getenv("WORKFLOW_H3", "./workflows/h3_fasth3_api.json")


def get_free_mem_gb() -> float:
    """Estimate available macOS memory (free + inactive pages) via vm_stat."""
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


def run_ollama_and_unload(prompt: str) -> None:
    """Generate storyboard text via Ollama and immediately unload the model."""
    r = requests.post(
        OLLAMA_URL,
        json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False},
        timeout=120,
    )
    r.raise_for_status()
    requests.post(
        OLLAMA_URL,
        json={"model": OLLAMA_MODEL, "keep_alive": 0},
        timeout=30,
    ).raise_for_status()


def comfy_free_memory() -> None:
    """Ask ComfyUI to unload all cached models and free device memory."""
    r = requests.post(
        f"{COMFY_URL}/free",
        json={"unload_models": True, "free_memory": True},
        timeout=30,
    )
    r.raise_for_status()
    time.sleep(3)


def run_comfy_workflow(json_path: str, prompt_text: str) -> dict:
    """Submit a ComfyUI API workflow JSON and poll until completion."""
    with open(json_path, "r", encoding="utf-8") as f:
        wf = json.load(f)

    for _, node in wf.items():
        inputs = node.get("inputs", {})
        if "prompt" in inputs and isinstance(inputs["prompt"], str):
            inputs["prompt"] = prompt_text
            break

    res = requests.post(f"{COMFY_URL}/prompt", json={"prompt": wf}, timeout=30)
    res.raise_for_status()
    pid = res.json()["prompt_id"]

    while True:
        hist = requests.get(f"{COMFY_URL}/history/{pid}", timeout=30).json()
        if pid in hist:
            status = hist[pid].get("status", {}).get("status_str")
            if status != "success":
                raise RuntimeError(f"ComfyUI task failed: {hist[pid]}")
            return hist[pid]
        time.sleep(2)


def main() -> None:
    baseline = get_free_mem_gb()
    print(f"初始可用内存基线: {baseline} GB")

    for i in range(1, 4):
        t0 = time.time()
        print(f"\n--- 第 {i}/3 轮压测 ---")
        run_ollama_and_unload("用一句话写一个可爱的3D卡通小狐狸在森林里跳跃的英文视频提示词")
        print(f"  Ollama 卸载后可用内存: {get_free_mem_gb()} GB")

        comfy_free_memory()
        print(f"  ComfyUI /free 后可用内存: {get_free_mem_gb()} GB")

        run_comfy_workflow(WORKFLOW_H3, f"Cute 3D clay fox jumping in sunny forest, shot {i}")
        comfy_free_memory()
        elapsed = round(time.time() - t0, 1)
        after = get_free_mem_gb()
        print(f"  ✅ 第 {i} 轮完成 | 耗时: {elapsed}s | 结束可用内存: {after} GB")


if __name__ == "__main__":
    main()
