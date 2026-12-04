"""Read-only gateway observation; this controller owns no CARLA operations."""
from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Callable

from fastapi import APIRouter
from fastapi.responses import JSONResponse


router = APIRouter(prefix="/api/engine", tags=["引擎网关"])
logger = logging.getLogger("aistar.backend.engine_session")


@dataclass
class EngineSessionControllerDependencies:
    session_snapshot: Callable[[], dict]


engine_session_controller_dependencies: EngineSessionControllerDependencies | None = None


def configure_dependencies(value: EngineSessionControllerDependencies):
    global engine_session_controller_dependencies
    engine_session_controller_dependencies = value


@router.get("/session")
def engine_session():
    dependencies = engine_session_controller_dependencies
    try:
        if dependencies is None:
            raise RuntimeError("Engine session dependencies are not initialized")
        return dependencies.session_snapshot()
    except Exception:
        logger.warning("Local engine session observation is unavailable", exc_info=True)
        return JSONResponse(status_code=503, content={"status": "fault",
            "code": "engine_session_unavailable", "message": "本地引擎会话缓存读取失败"})
