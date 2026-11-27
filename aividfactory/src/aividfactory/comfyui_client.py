"""ComfyUI client extensions for multi-image Ref2VA chaining, memory purge, and black-screen guardrails."""

from __future__ import annotations

import copy
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List


def _requests():
    """Import requests lazily so offline pure-Python utilities require no third-party deps."""
    import requests
    return requests


def extract_last_frame(video_path: str, out_png: str) -> str:
    """Extract the final frame of a generated clip to chain into the next shot's Ref2VA inputs."""
    cmd = [
        "ffmpeg",
        "-y",
        "-sseof",
        "-0.1",
        "-i",
        video_path,
        "-update",
        "1",
        "-frames:v",
        "1",
        "-q:v",
        "2",
        out_png,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_png


def is_black_video(video_path: str, threshold_sec: float = 1.5, pix_th: float = 0.10) -> bool:
    """Detect false-success all-black videos using ffmpeg blackdetect."""
    cmd = [
        "ffmpeg",
        "-i",
        video_path,
        "-vf",
        f"blackdetect=d={threshold_sec}:pix_th={pix_th}",
        "-an",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return "black_start" in res.stderr


def upload_image_to_comfy(comfy_url: str, local_path: str, timeout: int = 60) -> str:
    """Upload a local reference PNG to ComfyUI's input directory and return the stored filename."""
    path = Path(local_path)
    with path.open("rb") as f:
        resp = _requests().post(
            f"{comfy_url.rstrip('/')}/upload/image",
            files={"image": (path.name, f, "image/png")},
            data={"overwrite": "true"},
            timeout=timeout,
        )
    resp.raise_for_status()
    return str(resp.json()["name"])


def comfy_free_memory(comfy_url: str, settle_seconds: float = 3.0) -> None:
    """Unload all models and free device memory in ComfyUI."""
    resp = _requests().post(
        f"{comfy_url.rstrip('/')}/free",
        json={"unload_models": True, "free_memory": True},
        timeout=30,
    )
    resp.raise_for_status()
    if settle_seconds > 0:
        time.sleep(settle_seconds)


def build_ref2va_payload(
    wf_template: Dict[str, Any],
    node_map: Dict[str, Any],
    prompt: str,
    ref_image_names: List[str],
    frames: int = 49,
    seed: int = 0,
) -> Dict[str, Any]:
    """Inject prompt, frame count, seed, and ordered character/last-frame reference images into Ref2VA JSON."""
    wf = copy.deepcopy(wf_template)
    prompt_node_id = str(node_map["prompt_node_id"])
    frames_node_id = str(node_map.get("frames_node_id", prompt_node_id))
    seed_node_id = str(node_map.get("seed_node_id", prompt_node_id))

    wf[prompt_node_id]["inputs"]["prompt"] = prompt
    wf[frames_node_id]["inputs"]["frames"] = frames
    wf[seed_node_id]["inputs"]["seed"] = seed

    for idx, img_node_id in enumerate(node_map.get("ref_image_node_ids", [])):
        if idx < len(ref_image_names):
            wf[str(img_node_id)]["inputs"]["image"] = ref_image_names[idx]
    return wf


def submit_and_wait(
    comfy_url: str,
    workflow_payload: Dict[str, Any],
    poll_interval: float = 2.0,
    max_wait_seconds: float = 1800.0,
) -> Dict[str, Any]:
    """Queue a ComfyUI API workflow and poll /history until success or failure."""
    base = comfy_url.rstrip("/")
    req = _requests()
    res = req.post(f"{base}/prompt", json={"prompt": workflow_payload}, timeout=30)
    res.raise_for_status()
    prompt_id = res.json()["prompt_id"]

    deadline = time.monotonic() + max_wait_seconds
    while time.monotonic() < deadline:
        hist = req.get(f"{base}/history/{prompt_id}", timeout=30).json()
        if prompt_id in hist:
            status = hist[prompt_id].get("status", {}).get("status_str")
            if status != "success":
                raise RuntimeError(f"ComfyUI prompt {prompt_id} failed: {json.dumps(hist[prompt_id])}")
            return hist[prompt_id]
        time.sleep(poll_interval)
    raise TimeoutError(f"ComfyUI prompt {prompt_id} timed out after {max_wait_seconds}s")
