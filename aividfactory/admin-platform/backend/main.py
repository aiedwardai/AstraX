"""AIVidFactory Admin Platform · FastAPI 入口。

启动（从 admin-platform/ 目录，以 backend 包导入）：
  cd admin-platform
  .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 9011

说明：全部子模块使用 backend 包内相对导入，必须从 admin-platform/ 启动，
不可从 backend/ 目录以 main:app 启动（会导致相对导入越界）。
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import deps
from backend.api.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时开启快照清理后台线程（A-06）；run_on_start 已在 deps 初始化时执行过一轮。
    deps.cleanup().start()
    yield
    deps.cleanup().stop()


app = FastAPI(
    title="AIVidFactory Admin Platform API",
    version="1.0.0",
    description="本机离线生产控制台：编排现有服务，不重写推理引擎。",
    lifespan=lifespan,
)

# 仅本机访问；CORS 允许 127.0.0.1:9010 的本地前端
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:9010", "http://127.0.0.1:9011"],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Confirm-Token", "X-Request-Id", "Last-Event-ID"],
)

app.include_router(router)


@app.get("/")
def root():
    return {"service": "aividfactory-admin-api", "version": "1.0.0", "docs": "/docs"}
