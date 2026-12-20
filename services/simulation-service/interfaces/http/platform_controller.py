from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import APIRouter
from pydantic import BaseModel


router = APIRouter(prefix="/api", tags=["平台"])


class BsmInjectionRequest(BaseModel):
    target: str = "VUT-01"
    x: float = 0.0
    y: float = 0.0
    speed: float = 0.0
    heading: float = 0.0
    timestamp: float | None = None


class AiEndpointRequest(BaseModel):
    name: str = "Default AI Endpoint"
    mode: str = "online"
    protocol: str = "REST"
    endpoint: str = "http://127.0.0.1:9000/infer"
    enabled: bool = False


class CreateTestTaskRequest(BaseModel):
    name: str = "Untitled test"
    scenario: str = "Town10HD_Opt"
    batch_count: int = 1
    description: str = ""


class SaveScenarioTemplateRequest(BaseModel):
    name: str = "Scenario"
    map_name: str = "Town10HD_Opt"
    weather: str = "ClearNoon"
    vehicles: int = 4
    notes: str = ""


class ConfigureUserRequest(BaseModel):
    username: str = "tester"
    role: str = "tester"


@dataclass
class PlatformControllerDependencies:
    """平台控制器依赖。

    平台域负责 BSM、AI 接口、测试任务、场景模板和用户配置。
    """

    inject_bsm: Callable[[dict], dict]
    upsert_ai_endpoint: Callable[[dict], dict]
    create_task: Callable[[dict], dict]
    save_scenario: Callable[[dict], dict]
    add_user: Callable[[dict], dict]


platform_controller_dependencies: PlatformControllerDependencies | None = None


def configure_dependencies(value: PlatformControllerDependencies):
    """由启动入口注入平台域依赖。"""

    global platform_controller_dependencies
    platform_controller_dependencies = value


def require_platform_controller_dependencies() -> PlatformControllerDependencies:
    if platform_controller_dependencies is None:
        raise RuntimeError("平台控制器依赖未初始化")
    return platform_controller_dependencies


@router.post("/bsm")
def inject_bsm(command: BsmInjectionRequest):
    return require_platform_controller_dependencies().inject_bsm(command.model_dump())


@router.post("/ai")
def upsert_ai_endpoint(command: AiEndpointRequest):
    return require_platform_controller_dependencies().upsert_ai_endpoint(command.model_dump())


@router.post("/task")
def create_task(command: CreateTestTaskRequest):
    return require_platform_controller_dependencies().create_task(command.model_dump())


@router.post("/scenario")
def save_scenario(command: SaveScenarioTemplateRequest):
    return require_platform_controller_dependencies().save_scenario(command.model_dump())


@router.post("/user")
def add_user(command: ConfigureUserRequest):
    return require_platform_controller_dependencies().add_user(command.model_dump())
