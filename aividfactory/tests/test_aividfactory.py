"""Unit tests for pure Python orchestration logic in aividfactory."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aividfactory.audio_service import align_frames_for_duration
from aividfactory.comfyui_client import build_ref2va_payload
from aividfactory.mold_router import dispatch_shot, resolve_shot_route
from aividfactory.night_worker import load_state, run_queue, save_state


class TestAudioAlignment(unittest.TestCase):
    def test_align_frames_picks_smallest_valid_bucket(self) -> None:
        self.assertEqual(align_frames_for_duration(1.2, fps=24, padding_sec=0.4), 49)
        self.assertEqual(align_frames_for_duration(2.5, fps=24, padding_sec=0.4), 73)
        self.assertEqual(align_frames_for_duration(3.7, fps=24, padding_sec=0.4), 121)
        self.assertEqual(align_frames_for_duration(6.0, fps=24, padding_sec=0.4), 121)

    def test_align_frames_rejects_negative_duration(self) -> None:
        with self.assertRaises(ValueError):
            align_frames_for_duration(-0.1)


class TestRef2VAPayload(unittest.TestCase):
    def test_build_ref2va_payload_does_not_mutate_template(self) -> None:
        template = {
            "10": {"inputs": {"prompt": "old", "frames": 49, "seed": 1}},
            "11": {"inputs": {"image": "a.png"}},
            "12": {"inputs": {"image": "b.png"}},
            "13": {"inputs": {"image": "c.png"}},
        }
        node_map = {
            "prompt_node_id": "10",
            "frames_node_id": "10",
            "seed_node_id": "10",
            "ref_image_node_ids": ["11", "12", "13"],
        }
        payload = build_ref2va_payload(
            template,
            node_map,
            prompt="new prompt",
            ref_image_names=["char1.png", "prev_last.png"],
            frames=73,
            seed=42,
        )
        self.assertEqual(payload["10"]["inputs"]["prompt"], "new prompt")
        self.assertEqual(payload["10"]["inputs"]["frames"], 73)
        self.assertEqual(payload["10"]["inputs"]["seed"], 42)
        self.assertEqual(payload["11"]["inputs"]["image"], "char1.png")
        self.assertEqual(payload["12"]["inputs"]["image"], "prev_last.png")
        self.assertEqual(payload["13"]["inputs"]["image"], "c.png")
        self.assertEqual(template["10"]["inputs"]["prompt"], "old")


class TestMoldRouter(unittest.TestCase):
    def test_science_routes(self) -> None:
        mg = resolve_shot_route("science", "motion_graphic")
        self.assertEqual(mg.backend, "remotion")
        h3 = resolve_shot_route("science", "h3_video")
        self.assertEqual(h3.workflow_key, "video_fasth3")

    def test_kids_route_and_dispatch(self) -> None:
        called = []

        def fake_comfy(shot, route):
            called.append((shot["id"], route.postprocess))
            return "out.mp4"

        out = dispatch_shot(
            {"id": "shot_01", "render_type": "h3_ref2va"},
            mold="kids",
            runners={"comfyui": fake_comfy},
        )
        self.assertEqual(out, "out.mp4")
        self.assertEqual(called, [("shot_01", "realesr_animevideov3_s2")])

    def test_unsupported_route_raises(self) -> None:
        with self.assertRaises(ValueError):
            resolve_shot_route("unknown", "h3_video")


class TestNightWorker(unittest.TestCase):
    def test_resume_skips_done_and_retries_black_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "queue_state.json"
            initial = {
                "shots": [
                    {"id": "s1", "status": "done", "output": "s1.mp4"},
                    {"id": "s2", "status": "pending"},
                    {"id": "s3", "status": "pending"},
                ]
            }
            save_state(state_path, initial)

            attempts = {"s2": 0, "s3": 0}
            free_calls = []

            def fake_dispatch(shot):
                sid = shot["id"]
                attempts[sid] += 1
                if sid == "s2" and attempts[sid] == 1:
                    return "black.mp4"
                if sid == "s3":
                    raise RuntimeError("oom")
                return f"{sid}.mp4"

            summary = run_queue(
                state_path,
                dispatch_fn=fake_dispatch,
                free_memory_fn=lambda: free_calls.append(1),
                black_check_fn=lambda path: path == "black.mp4",
                max_retries=1,
            )

            final_state = load_state(state_path)
            self.assertEqual(summary["done"], 2)
            self.assertEqual(summary["failed"], 1)
            self.assertEqual(attempts["s2"], 2)
            self.assertEqual(attempts["s3"], 2)
            self.assertEqual(len(free_calls), 2)
            self.assertEqual(final_state["shots"][0]["output"], "s1.mp4")
            self.assertEqual(final_state["shots"][1]["status"], "done")
            self.assertEqual(final_state["shots"][2]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
