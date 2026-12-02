"""四阶段门禁 FSM（BR-001~004, AC-20）。纯函数，便于单测。

实测修正：science 模具建项时 stage 初始化为 2，跳过资产锁定阶段（BR-016）。
"""
from __future__ import annotations

from dataclasses import dataclass

STAGES = {1: "剧本生成", 2: "资产锁定", 3: "渲染队列", 4: "后期成片"}

TRANSITIONS = {
    (1, 2): ("G1", "llm_unloaded", "E_GATE_LLM_NOT_UNLOADED"),
    (2, 3): ("G2", "comfy_freed_and_memory_ok", "E_GATE_PURGE_INCOMPLETE"),
    (3, 4): ("G3", "all_shots_done_and_no_black", "E_GATE_SHOTS_INCOMPLETE"),
}


@dataclass
class Decision:
    allowed: bool
    code: str = "OK"
    gate: str | None = None
    reason: str = ""


def can_transition(current: int, target: int, probes: dict[str, bool]) -> Decision:
    if target < 1 or target > 4:
        return Decision(False, "E_BAD_REQUEST", reason="invalid stage")
    if target <= current:
        return Decision(True, "NO_OP")
    if target - current > 1:
        return Decision(False, "SKIP_STAGE", reason="cannot skip stages")
    for step in range(current, target):
        gate, check, err_code = TRANSITIONS[(step, step + 1)]
        if not probes.get(check, False):
            return Decision(False, err_code, gate, f"gate {gate} failed: {check}")
    return Decision(True, "OK")
