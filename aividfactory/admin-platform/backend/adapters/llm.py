"""LLMAdapter：封装 Ollama 剧本生成、<think> 剥离与卸载校验。

实测 2026-12-02：qwen3:14b 简单指令 7.7s 返回干净 JSON，keep_alive:0 生效（/api/ps 空）。
复杂剧本长文本是否触发 <think> 待实施阶段复验（FIX-03）。
"""
from __future__ import annotations

import json
import re
from typing import Any

import requests

from ..config import Settings, load_settings
from .base import AdapterError, InvokeResult, ProbeResult

THINK_RE = re.compile(r"<think>.*?</think>", re.S)
FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$")

SYSTEM_PROMPT = """你是视频分镜编剧。只输出一个 JSON 对象，不要任何解释、不要 markdown 代码块。
结构：
{
  "episode_id": "小写字母数字下划线",
  "mold": "science|drama|kids",
  "fps": 24,
  "resolution": "1920x1080",
  "characters": [{"id":"...", "voice_id":"Vivian", "ref_images":[]}],
  "shots": [
    {"id":"shot_01", "render_type":"motion_graphic|h3_video|h3_ref2va",
     "character_ids":[], "prompt":"英文画面描述", "dialogue":"中文台词",
     "seed":101, "chain_prev_frame":false,
     "composition":"ScienceCard", "props":{}}
  ]
}
注意：science 模具 characters 必须为空数组，render_type 只能是 motion_graphic 或 h3_video；
drama/kids 的 render_type 必须是 h3_ref2va 且角色引用有效。
"""


class LLMAdapter:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()

    def health(self) -> ProbeResult:
        try:
            r = requests.get(f"{self.settings.llm_url}/api/tags", timeout=4)
            return ProbeResult(r.status_code == 200, f"HTTP {r.status_code}")
        except Exception as e:
            return ProbeResult(False, f"{type(e).__name__}: {e}")

    def verify_empty(self) -> ProbeResult:
        """FR-SCR-03 / AC-04：/api/ps 必须为空数组。"""
        try:
            r = requests.get(f"{self.settings.llm_url}/api/ps", timeout=5)
            r.raise_for_status()
            models = r.json().get("models", [])
            return ProbeResult(not models, f"loaded={[m.get('name') for m in models]}")
        except Exception as e:
            return ProbeResult(False, f"{type(e).__name__}: {e}")

    @staticmethod
    def strip_think(content: str) -> str:
        """剥离 <think>...</think> 与 markdown 围栏（AC-03）。"""
        cleaned = THINK_RE.sub("", content).strip()
        return FENCE_RE.sub("", cleaned).strip()

    def generate_script(self, story_text: str, mold: str) -> dict[str, Any]:
        """生成 EpisodeSpec dict；生成后立即 keep_alive:0 卸载。"""
        url = f"{self.settings.llm_url}/v1/chat/completions"
        try:
            resp = requests.post(
                url,
                json={
                    "model": self.settings.llm_model,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"mold={mold}\n故事：{story_text}"},
                    ],
                    "temperature": 0,
                    "keep_alive": 0,
                    "stream": False,
                },
                timeout=120,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            cleaned = self.strip_think(content)
            data = json.loads(cleaned)
            data["mold"] = mold  # 以用户选择的模具为准，防止模型改写
            return data
        except json.JSONDecodeError as e:
            raise AdapterError("E_LLM_BAD_JSON", f"LLM output not valid JSON: {e}",
                               {"raw_tail": content[-200:] if "content" in locals() else ""}) from e
        except Exception as e:
            raise AdapterError("E_ADAPTER_ERROR", f"LLM call failed: {type(e).__name__}: {e}") from e
        finally:
            self.unload()

    def unload(self) -> InvokeResult:
        try:
            requests.post(
                f"{self.settings.llm_url}/api/generate",
                json={"model": self.settings.llm_model, "keep_alive": 0},
                timeout=10,
            )
            verified = self.verify_empty()
            return InvokeResult(verified.ok, "unloaded" if verified.ok else verified.detail)
        except Exception as e:
            return InvokeResult(False, f"{type(e).__name__}: {e}")
