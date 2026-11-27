"""Resumable overnight batch queue runner with automatic retries and black-screen checks."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from aividfactory.audio_service import align_frames_for_duration, synthesize_and_align
from aividfactory.comfyui_client import (
    build_fasth3_payload,
    build_ref2va_payload,
    comfy_free_memory,
    download_history_media,
    extract_last_frame,
    is_black_video,
    submit_and_wait,
    upload_image_to_comfy,
)
from aividfactory.mold_router import RouteTarget, dispatch_shot

DEFAULT_MAX_RETRIES = 2


def load_state(state_file: Path) -> Dict[str, Any]:
    """Load persisted queue state JSON."""
    return json.loads(state_file.read_text(encoding="utf-8"))


def save_state(state_file: Path, state: Dict[str, Any]) -> None:
    """Persist queue state JSON atomically via UTF-8 text write."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_file.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(state_file)


def init_queue_state_from_episode(episode: Dict[str, Any]) -> Dict[str, Any]:
    """Build an initial queue state dictionary from an episode specification."""
    return {
        "episode_id": episode.get("episode_id", "episode"),
        "mold": episode.get("mold", "kids"),
        "fps": int(episode.get("fps", 24)),
        "characters": {c["id"]: c for c in episode.get("characters", [])},
        "shots": [
            {**shot, "status": "pending"}
            for shot in episode.get("shots", [])
        ],
    }


def run_queue(
    state_file: Path,
    dispatch_fn: Callable[[Dict[str, Any]], str],
    free_memory_fn: Optional[Callable[[], None]] = None,
    black_check_fn: Callable[[str], bool] = is_black_video,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> Dict[str, Any]:
    """Process pending shots sequentially, resuming from the last unfinished shot."""
    state = load_state(state_file)
    t_all = time.time()

    for shot in state.get("shots", []):
        if shot.get("status") == "done":
            continue

        for attempt in range(1, max_retries + 2):
            shot["status"] = "running"
            save_state(state_file, state)
            try:
                t0 = time.time()
                out_mp4 = dispatch_fn(shot)
                if black_check_fn(out_mp4):
                    raise RuntimeError(f"Black-screen clip detected for shot {shot.get('id')}")
                shot["status"] = "done"
                shot["output"] = out_mp4
                shot["elapsed_sec"] = round(time.time() - t0, 1)
                shot.pop("last_error", None)
                save_state(state_file, state)
                break
            except Exception as exc:
                shot["last_error"] = str(exc)
                if attempt > max_retries:
                    shot["status"] = "failed"
                    save_state(state_file, state)
                    print(f"⚠️ Shot {shot.get('id')} failed and skipped: {exc}")
                else:
                    print(f"🔄 Retrying shot {shot.get('id')} (attempt {attempt}/{max_retries})...")
                    if free_memory_fn is not None:
                        free_memory_fn()

    done_cnt = sum(1 for s in state.get("shots", []) if s.get("status") == "done")
    fail_cnt = sum(1 for s in state.get("shots", []) if s.get("status") == "failed")
    total_min = round((time.time() - t_all) / 60.0, 1)
    summary = {
        "total_minutes": total_min,
        "done": done_cnt,
        "failed": fail_cnt,
    }
    print(f"\n=== 夜间队列报告 ===\n总耗时: {total_min} 分钟 | 成功: {done_cnt} | 失败: {fail_cnt}")
    return summary


def build_production_dispatcher(
    state: Dict[str, Any],
    workflow_mapping: Dict[str, Any],
    comfy_url: str,
    output_dir: Path,
    remotion_dir: Optional[Path] = None,
    tts_url: Optional[str] = None,
) -> Callable[[Dict[str, Any]], str]:
    """Create a multi-mold shot dispatcher connecting ComfyUI, Remotion MG, and optional local TTS."""
    mold = str(state.get("mold", "kids"))
    fps = int(state.get("fps", 24))
    chars = state.get("characters", {})
    last_frame_holder: Dict[str, Optional[str]] = {"png": None}

    for prev in state.get("shots", []):
        if prev.get("status") == "done" and prev.get("last_frame_png") and Path(prev["last_frame_png"]).exists():
            last_frame_holder["png"] = prev["last_frame_png"]

    def _run_comfy(shot: Dict[str, Any], route: RouteTarget) -> str:
        sid = str(shot["id"])
        frames = int(shot.get("frames", 49))
        if tts_url and shot.get("dialogue"):
            wav_out = output_dir / "audio" / f"{sid}.wav"
            wav_out.parent.mkdir(parents=True, exist_ok=True)
            voice_id = "Vivian"
            cids = shot.get("character_ids", [])
            if cids and cids[0] in chars:
                voice_id = chars[cids[0]].get("voice_id", voice_id)
            tts_info = synthesize_and_align(tts_url, shot["dialogue"], voice_id, str(wav_out), fps=fps)
            frames = int(tts_info["target_frames"])
            shot["tts_wav"] = str(wav_out)
            shot["frames"] = frames

        wf_path = Path(workflow_mapping[route.workflow_key])
        wf_template = json.loads(wf_path.read_text(encoding="utf-8"))
        node_map = workflow_mapping.get("node_map", {}).get(route.workflow_key, {"prompt_node_id": "10"})
        seed = int(shot.get("seed", 42))
        prompt = str(shot.get("prompt", ""))

        if route.workflow_key == "video_ref2va":
            ref_paths: List[str] = []
            for cid in shot.get("character_ids", []):
                ref_paths.extend(chars.get(cid, {}).get("ref_images", []))
            if shot.get("chain_prev_frame") and last_frame_holder["png"]:
                ref_paths.append(last_frame_holder["png"])
            uploaded = [upload_image_to_comfy(comfy_url, p) for p in ref_paths[:2]]
            if len(uploaded) == 1:
                uploaded.append(uploaded[0])
            payload = build_ref2va_payload(
                wf_template, node_map, prompt=prompt, ref_image_names=uploaded, frames=frames, seed=seed, fps=fps
            )
        else:
            payload = build_fasth3_payload(
                wf_template, node_map, prompt=prompt, frames=frames, seed=seed, fps=fps
            )

        hist = submit_and_wait(comfy_url, payload)
        out_mp4 = output_dir / "clips" / f"{sid}.mp4"
        download_history_media(comfy_url, hist, str(out_mp4))
        last_png = output_dir / "frames" / f"{sid}_last.png"
        last_png.parent.mkdir(parents=True, exist_ok=True)
        extract_last_frame(str(out_mp4), str(last_png))
        shot["last_frame_png"] = str(last_png)
        last_frame_holder["png"] = str(last_png)
        return str(out_mp4)

    def _run_remotion(shot: Dict[str, Any], route: RouteTarget) -> str:
        sid = str(shot["id"])
        out_mp4 = output_dir / "clips" / f"{sid}.mp4"
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        comp = str(shot.get("composition", "ScienceCard"))
        props = json.dumps(shot.get("props", {"title": shot.get("prompt", sid), "subtitle": shot.get("dialogue", "")}))
        workdir = str(remotion_dir or Path.cwd())
        cmd = ["npx", "remotion", "render", comp, str(out_mp4), "--fps", str(route.target_fps), "--props", props]
        chrome_path = os.getenv("REMOTION_BROWSER_EXECUTABLE") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if Path(chrome_path).exists():
            cmd.extend(["--browser-executable", chrome_path])
        subprocess.run(cmd, cwd=workdir, check=True)
        return str(out_mp4)

    def _dispatch(shot: Dict[str, Any]) -> str:
        return dispatch_shot(shot, mold=mold, runners={"comfyui": _run_comfy, "remotion": _run_remotion})

    return _dispatch


def main() -> None:
    parser = argparse.ArgumentParser(description="Resumable AIVidFactory overnight queue runner")
    parser.add_argument("--episode", type=Path, help="Path to episode JSON specification")
    parser.add_argument("--state", type=Path, required=True, help="Path to persistent queue_state.json")
    parser.add_argument("--mapping", type=Path, required=True, help="Path to workflow_mapping.json")
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    parser.add_argument("--tts-url", default=None)
    parser.add_argument("--remotion-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=Path("./output"))
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    args = parser.parse_args()

    if not args.state.exists():
        if not args.episode:
            raise SystemExit("--episode is required when --state does not exist yet")
        episode = json.loads(args.episode.read_text(encoding="utf-8"))
        save_state(args.state, init_queue_state_from_episode(episode))

    state = load_state(args.state)
    mapping = json.loads(args.mapping.read_text(encoding="utf-8"))
    dispatcher = build_production_dispatcher(
        state=state,
        workflow_mapping=mapping,
        comfy_url=args.comfy_url,
        output_dir=args.output_dir,
        remotion_dir=args.remotion_dir,
        tts_url=args.tts_url,
    )
    summary = run_queue(
        args.state,
        dispatch_fn=dispatcher,
        free_memory_fn=lambda: comfy_free_memory(args.comfy_url),
        max_retries=args.max_retries,
    )
    if summary["failed"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
