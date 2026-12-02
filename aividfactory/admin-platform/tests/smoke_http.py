"""HTTP 冒烟测试：对 127.0.0.1:9011 的真机端点验证。

前置：后端已用隔离目录启动（见 admin-platform/README.md）。
安全边界（重要）：
  - 不调用 queue:start（会启动真实 worker / caffeinate / ComfyUI）
  - 不调用 ops/purge（会真实清空 ComfyUI 显存与 Ollama 驻留模型）
  - 创建项目会真实调用一次 LLM（keep_alive:0，调用后自动卸载）

用法：
  python3 tests/smoke_http.py            # 系统 Python 即可，只需 requests
  python3 tests/smoke_http.py --base http://127.0.0.1:9011
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

try:
    import requests
except ImportError:
    print("需要 requests: pip install requests")
    sys.exit(2)

BASE = "http://127.0.0.1:9011"
RESULT: list[dict[str, Any]] = []
PID: str | None = None
SID: str | None = None


def record(name: str, status: str, detail: str = "") -> None:
    RESULT.append({"name": name, "status": status, "detail": detail})
    icon = {"PASS": "PASS", "PARTIAL": "PART", "FAIL": "FAIL"}[status]
    print(f"  [{icon}] {name}" + (f" — {detail}" if detail else ""))


def call(name: str, method: str, path: str, *, payload: Any = None,
         params: dict | None = None, expect_ok: bool | None = True,
         timeout: int = 30) -> Any:
    """发起请求并按统一 ApiResponse 判定。expect_ok=None 表示只验证 HTTP 200。"""
    try:
        r = requests.request(method, BASE + path, json=payload, params=params, timeout=timeout)
        if r.status_code != 200:
            record(name, "FAIL", f"HTTP {r.status_code}: {r.text[:90]}")
            return None
        body = r.json()
        if expect_ok is None:
            record(name, "PASS", "HTTP 200")
            return body
        ok = body.get("ok")
        if ok is expect_ok:
            detail = ""
            if not ok:
                detail = (body.get("error") or {}).get("code", "")
            record(name, "PASS", detail)
        else:
            record(name, "FAIL", f"ok={ok}, body={json.dumps(body, ensure_ascii=False)[:110]}")
        return body.get("data")
    except Exception as e:
        record(name, "FAIL", f"{type(e).__name__}: {str(e)[:90]}")
        return None


def wait_ready(timeout: int = 15) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            requests.get(BASE + "/", timeout=2)
            return True
        except Exception:
            time.sleep(0.4)
    return False


def main() -> int:
    global BASE, PID, SID
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    args = ap.parse_args()
    BASE = args.base.rstrip("/")

    print(f"=== AIVidFactory Admin API 冒烟测试 @ {BASE} ===")
    if not wait_ready():
        print("服务未就绪，请先启动后端")
        return 2
    print("服务就绪\n")

    print("[1/6] 只读端点")
    call("GET /", "GET", "/", expect_ok=None)
    call("GET /api/settings", "GET", "/api/settings")
    call("GET /api/ops/health", "GET", "/api/ops/health")
    call("GET /api/ops/resources", "GET", "/api/ops/resources")
    preflight = call("POST /api/ops:preflight", "POST", "/api/ops:preflight", payload={})
    call("GET /api/ops/logs", "GET", "/api/ops/logs")
    call("GET /api/ops/weights", "GET", "/api/ops/weights")
    call("GET /api/projects（空）", "GET", "/api/projects")
    call("GET /api/outputs（空）", "GET", "/api/outputs")
    if preflight:
        print(f"       巡检结论: {preflight.get('overall')}（当前内存基线不足属预期）")

    print("\n[2/6] 创建项目（真实 LLM，keep_alive:0）")
    proj = call("POST /api/projects", "POST", "/api/projects",
                payload={"name": "冒烟测试", "mold": "kids",
                         "story_text": "夏夜，一个小女孩和萤火虫的故事，三个镜头。"},
                timeout=150)
    if proj and proj.get("id"):
        PID = proj["id"]
        print(f"       project_id={PID} stage={proj.get('stage')}")

    if PID:
        print("\n[3/6] 项目 · 剧本 · 配置")
        detail = call("GET /api/projects/{pid}", "GET", f"/api/projects/{PID}")
        call("GET /api/projects/{pid}/queue", "GET", f"/api/projects/{PID}/queue")
        call("POST /api/projects/{pid}/config:preview", "POST",
             f"/api/projects/{PID}/config:preview",
             payload={"narration": "测试旁白", "loudness_lufs": -16})
        call("POST /api/projects/{pid}/snapshots", "POST",
             f"/api/projects/{PID}/snapshots", payload={"note": "smoke-v1"})
        snaps = call("GET /api/projects/{pid}/snapshots", "GET",
                     f"/api/projects/{PID}/snapshots")
        if snaps:
            print(f"       快照版本: {[s.get('version') for s in snaps]}")
        call("GET /api/projects/{pid}/snapshots:diff", "GET",
             f"/api/projects/{PID}/snapshots:diff",
             params={"from_version": 1, "to_version": 1})
        call("POST /api/projects/{pid}/snapshots:rollback", "POST",
             f"/api/projects/{PID}/snapshots:rollback",
             payload={"version": 1, "confirm_token": "smoke-token"})
        # 用 queue 视图里的 shot id 做后续单镜端点测试
        q = call("GET /api/projects/{pid}/queue（取 shot id）", "GET",
                 f"/api/projects/{PID}/queue")
        if q and q.get("shots"):
            SID = q["shots"][0].get("id")

        print("\n[4/6] 单镜重跑与重置（只准备临时 state，不启动 worker）")
        if SID:
            call(f"POST /shots/{SID}:rerun", "POST",
                 f"/api/projects/{PID}/shots/{SID}:rerun",
                 payload={"trial": True, "note": "smoke"})
            call(f"POST /shots/{SID}:reset", "POST",
                 f"/api/projects/{PID}/shots/{SID}:reset",
                 payload={"confirm_token": "smoke-token"}, expect_ok=None)
        else:
            record("单镜端点", "PARTIAL", "未取得 shot id")
        call("POST /config:trial-render", "POST",
             f"/api/projects/{PID}/config:trial-render",
             payload={"shot_id": SID or "shot_01", "config": {}})

        print("\n[5/6] SSE 事件流")
        try:
            with requests.get(f"{BASE}/api/events", params={"project_id": PID,
                                                            "Last-Event-ID": 0},
                              stream=True, timeout=(3, 8)) as resp:
                got: list[str] = []
                for line in resp.iter_lines(decode_unicode=True):
                    if line and line.startswith("event:"):
                        got.append(line.split(":", 1)[1].strip())
                    if len(got) >= 2:
                        break
                if resp.status_code != 200:
                    record("GET /api/events", "FAIL", f"HTTP {resp.status_code}")
                elif got:
                    record("GET /api/events", "PASS", f"收到事件: {got}")
                else:
                    record("GET /api/events", "PARTIAL", "连接成功但窗口内无事件")
        except Exception as e:
            record("GET /api/events", "PARTIAL", f"{type(e).__name__}: {str(e)[:70]}")

        print("\n[6/6] 收尾（软删 + 归档不存在 ID 的错误契约）")
        call("POST /api/outputs/{oid}:archive（不存在）", "POST",
             "/api/outputs/not-exist:archive", payload={"archive": True},
             expect_ok=False)
        call("DELETE /api/projects/{pid}（软删）", "DELETE", f"/api/projects/{PID}")
        call("GET /api/projects/{pid}（软删后）", "GET", f"/api/projects/{PID}",
             expect_ok=False)

    # 汇总
    total = len(RESULT)
    passed = sum(1 for r in RESULT if r["status"] == "PASS")
    partial = sum(1 for r in RESULT if r["status"] == "PARTIAL")
    failed = sum(1 for r in RESULT if r["status"] == "FAIL")
    print(f"\n=== 汇总: {total} 项 | PASS {passed} | PARTIAL {partial} | FAIL {failed} ===")
    if failed:
        print("失败项:")
        for r in RESULT:
            if r["status"] == "FAIL":
                print(f"  - {r['name']}: {r['detail']}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
