from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import APIRouter


router = APIRouter(prefix="/api", tags=["运行"])


@dataclass
class RuntimeControllerDependencies:
    """运行控制器依赖。

    运行域负责 CARLA 后台服务、连接状态和平台状态快照。
    """

    status_snapshot: Callable[[], dict]
    status_full_snapshot: Callable[[], dict]
    runtime_status: Callable[[], dict]
    start_runtime: Callable[[], dict]
    stop_runtime: Callable[[], dict]
    restart_runtime: Callable[[], dict]
    submit_connect: Callable[[], dict]
    server_version: Callable[[], str | None] = lambda: None


runtime_controller_dependencies: RuntimeControllerDependencies | None = None


def configure_dependencies(value: RuntimeControllerDependencies):
    """由启动入口注入运行域依赖。"""

    global runtime_controller_dependencies
    runtime_controller_dependencies = value


def require_runtime_controller_dependencies() -> RuntimeControllerDependencies:
    if runtime_controller_dependencies is None:
        raise RuntimeError("运行控制器依赖未初始化")
    return runtime_controller_dependencies


@router.get("/status")
def status():
    return require_runtime_controller_dependencies().status_snapshot()


@router.get("/status/full")
def status_full():
    return require_runtime_controller_dependencies().status_full_snapshot()


@router.get("/runtime/status")
def api_runtime_status():
    return require_runtime_controller_dependencies().runtime_status()


@router.get("/runtime/version")
def api_runtime_version():
    """Report the running server's version, obtained via the connected RPC client."""
    try:
        version = require_runtime_controller_dependencies().server_version()
    except (RuntimeError, OSError):
        version = None
    return {"serverVersion": version}


@router.post("/runtime/start")
def api_runtime_start():
    return require_runtime_controller_dependencies().start_runtime()


@router.post("/runtime/stop")
def api_runtime_stop():
    return require_runtime_controller_dependencies().stop_runtime()


@router.post("/runtime/restart")
def api_runtime_restart():
    return require_runtime_controller_dependencies().restart_runtime()


@router.post("/connect")
def api_connect():
    return require_runtime_controller_dependencies().submit_connect()
