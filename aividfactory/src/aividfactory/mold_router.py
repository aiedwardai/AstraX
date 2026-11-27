"""Three-mold shot router for Science (A), Drama (B), and Kids Animation (C)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Tuple


@dataclass(frozen=True)
class RouteTarget:
    """Resolved backend route and post-processing policy for a single shot."""

    mold: str
    render_type: str
    backend: str
    workflow_key: str
    postprocess: str
    target_fps: int = 24


MOLD_ROUTES: Dict[Tuple[str, str], RouteTarget] = {
    ("science", "motion_graphic"): RouteTarget(
        mold="science",
        render_type="motion_graphic",
        backend="remotion",
        workflow_key="remotion_mg",
        postprocess="none_native_1080p",
    ),
    ("science", "h3_video"): RouteTarget(
        mold="science",
        render_type="h3_video",
        backend="comfyui",
        workflow_key="video_fasth3",
        postprocess="light_sharpen_24fps",
    ),
    ("drama", "h3_ref2va"): RouteTarget(
        mold="drama",
        render_type="h3_ref2va",
        backend="comfyui",
        workflow_key="video_ref2va",
        postprocess="realesrgan_x4plus_lut",
    ),
    ("kids", "h3_ref2va"): RouteTarget(
        mold="kids",
        render_type="h3_ref2va",
        backend="comfyui",
        workflow_key="video_ref2va",
        postprocess="realesr_animevideov3_s2",
    ),
}


def resolve_shot_route(mold: str, render_type: str) -> RouteTarget:
    """Look up the rendering backend and post-processing policy for a mold/render_type pair."""
    key = (mold.strip().lower(), render_type.strip().lower())
    if key not in MOLD_ROUTES:
        raise ValueError(f"Unsupported mold/render_type combination: {key}")
    return MOLD_ROUTES[key]


def dispatch_shot(
    shot: Dict[str, Any],
    mold: str,
    runners: Dict[str, Callable[[Dict[str, Any], RouteTarget], str]],
) -> str:
    """Resolve a shot's route and invoke the matching backend runner."""
    render_type = str(shot.get("render_type", ""))
    route = resolve_shot_route(mold, render_type)
    if route.backend not in runners:
        raise KeyError(f"No runner registered for backend '{route.backend}'")
    return runners[route.backend](shot, route)
