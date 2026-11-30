from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter
from pydantic import BaseModel


router = APIRouter(prefix="/api", tags=["地图"])


class LoadMapRequest(BaseModel):
    town: str = "Town10HD_Opt"


class SetWeatherRequest(BaseModel):
    preset: str = "ClearNoon"


@dataclass
class MapControllerDependencies:
    """地图控制器依赖。

    地图域负责地图列表、地图切换、天气、重置和蓝图查询。
    """

    ensure_world: Callable[[], Any | None]
    get_client: Callable[[], Any | None]
    get_carla_module: Callable[[], Any | None]
    get_last_error: Callable[[], str | None]
    submit_map_load: Callable[[str], dict]
    set_weather: Callable[[str], dict]
    reset_world: Callable[[], dict]


map_controller_dependencies: MapControllerDependencies | None = None


def configure_dependencies(value: MapControllerDependencies):
    """由启动入口注入地图域依赖。"""

    global map_controller_dependencies
    map_controller_dependencies = value


def require_map_controller_dependencies() -> MapControllerDependencies:
    if map_controller_dependencies is None:
        raise RuntimeError("地图控制器依赖未初始化")
    return map_controller_dependencies


@router.get("/maps")
def maps():
    controller_dependencies = require_map_controller_dependencies()
    world = controller_dependencies.ensure_world()
    client = controller_dependencies.get_client()
    if not world or not client:
        return {"ok": False, "error": controller_dependencies.get_last_error(), "maps": []}
    return {"ok": True, "maps": sorted({Path(item).stem for item in client.get_available_maps()})}


@router.post("/map")
def load_map(command: LoadMapRequest):
    return require_map_controller_dependencies().submit_map_load(command.town)


@router.post("/weather")
def set_weather(command: SetWeatherRequest):
    return require_map_controller_dependencies().set_weather(command.preset)


@router.post("/reset")
def reset_world():
    return require_map_controller_dependencies().reset_world()


@router.get("/blueprints")
def blueprints():
    controller_dependencies = require_map_controller_dependencies()
    world = controller_dependencies.ensure_world()
    if not world:
        return {"ok": False, "error": controller_dependencies.get_last_error(), "blueprints": []}
    items = [bp.id for bp in world.get_blueprint_library().filter("vehicle.*")]
    return {"ok": True, "blueprints": sorted(items)}
