"""TTSAdapter：复用 audio_service.py 的帧对齐（C-06 / BR-005）。"""
from __future__ import annotations

import sys
from pathlib import Path

from ..config import Settings, load_settings

_SRC = Path(__file__).resolve().parents[3] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from aividfactory.audio_service import (  # noqa: E402
    align_frames_for_duration,
    synthesize_and_align,
    VALID_FRAME_BUCKETS,
)


class TTSAdapter:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self.url = self.settings.tts_url

    def frames_for_duration(self, audio_sec: float, fps: int | None = None,
                            padding_sec: float = 0.4) -> int:
        """ceil((时长+0.4)×fps) 向上对齐到合法档位——实测已验证。"""
        return align_frames_for_duration(audio_sec, fps=fps or self.settings.fps,
                                         padding_sec=padding_sec,
                                         buckets=VALID_FRAME_BUCKETS)

    def synthesize_align(self, text: str, voice_id: str, out_wav: str,
                         fps: int | None = None) -> dict:
        """先测 TTS 时长定帧，再定 Remotion durationInFrames（BR-005）。"""
        return synthesize_and_align(self.url, text, voice_id, out_wav,
                                    fps=fps or self.settings.fps, padding_sec=0.4)
