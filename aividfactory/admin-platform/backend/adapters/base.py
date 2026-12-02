"""适配器统一返回类型与错误语义。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class AdapterError(Exception):
    def __init__(self, kind: str, message: str, detail: dict | None = None):
        super().__init__(message)
        self.kind = kind
        self.detail = detail or {}


@dataclass
class ProbeResult:
    ok: bool
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class InvokeResult:
    ok: bool
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)
