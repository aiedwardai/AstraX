"""Local TTS synthesis and H3 frame-bucket alignment utilities."""

from __future__ import annotations

import math
import subprocess
from typing import Dict, Sequence


# Valid H3 frame buckets at 24fps (~2.0s, 3.0s, 4.0s, 5.0s).
VALID_FRAME_BUCKETS: Sequence[int] = (49, 73, 97, 121)


def get_audio_duration(wav_path: str) -> float:
    """Measure audio duration in seconds using ffprobe."""
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            wav_path,
        ]
    ).decode().strip()
    return float(out)


def align_frames_for_duration(
    audio_sec: float,
    fps: int = 24,
    padding_sec: float = 0.4,
    buckets: Sequence[int] = VALID_FRAME_BUCKETS,
) -> int:
    """Pick the smallest valid H3 frame bucket covering audio duration + breathing room."""
    if audio_sec < 0:
        raise ValueError("audio_sec must be non-negative")
    needed_frames = math.ceil((audio_sec + padding_sec) * fps)
    for bucket in buckets:
        if bucket >= needed_frames:
            return bucket
    return buckets[-1]


def synthesize_and_align(
    tts_url: str,
    text: str,
    voice_id: str,
    out_wav: str,
    fps: int = 24,
    padding_sec: float = 0.4,
) -> Dict[str, object]:
    """Synthesize dry TTS audio via local HTTP API and compute target H3 video frames."""
    import requests

    resp = requests.post(tts_url, json={"text": text, "voice_id": voice_id}, timeout=60)
    resp.raise_for_status()
    with open(out_wav, "wb") as f:
        f.write(resp.content)

    dur = get_audio_duration(out_wav)
    target_frames = align_frames_for_duration(dur, fps=fps, padding_sec=padding_sec)
    return {
        "wav_path": out_wav,
        "audio_sec": round(dur, 2),
        "target_frames": target_frames,
    }
