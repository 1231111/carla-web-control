from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from functools import wraps
import inspect
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from application.task_app_service import TaskAppService


logger = logging.getLogger("aistar.backend.task_controller")
router = APIRouter(prefix="/api", tags=["任务场景"])


class SpawnEgoVehicleRequest(BaseModel):
    blueprint_filter: str = "vehicle.tesla.model3"
    autopilot: bool = False


class SpawnInEmptyWorldRequest(BaseModel):
    expected_world_id: str = Field(min_length=1, max_length=32)


class CreateRoadTestScenarioRequest(BaseModel):
    ego_filter: str = "vehicle.tesla.model3"
    autopilot: bool = False
    pedestrians: bool = True
    obstacles: bool = True
    signs: bool = True
    npc_vehicles: int = Field(1, ge=0, le=4)


@dataclass
class TaskControllerDependencies:
    """任务场景控制器依赖。

    当前阶段仍复用启动编排模块中的 CARLA 操作函数。控制器只负责业务入口，
    后续可以逐步把这些函数迁移到 infrastructure/carla 适配器。
    """

    task_service: TaskAppService
    ensure_world: Callable[[], Any | None]
    current_world: Callable[[], Any | None]
    get_carla_module: Callable[[], Any | None]
    get_ego_vehicle: Callable[[], Any | None]
    set_ego_vehicle: Callable[[Any | None], None]
    append_actor: Callable[[Any], None]
    cleanup_actor: Callable[[Any | None], None]
    cleanup_scenario_actors: Callable[[], None]
    attach_ego_collision_sensor: Callable[[], bool]
    reattach_runtime_sensors: Callable[[], None]
    get_traffic_manager: Callable[[], Any | None]
    get_traffic_manager_port: Callable[[], int]
    set_autopilot_enabled: Callable[[bool], None]
    spawn_camera: Callable[[bool], bool]
    build_actor_snapshot: Callable[[Any | None], dict | None]
    road_waypoint_ahead: Callable[[Any, float], Any | None]
    shifted_transform: Callable[..., Any]
    find_blueprint: Callable[[Any, list[str]], Any | None]
    spawn_actor_safe: Callable[[Any, Any, Any, str, list[dict]], Any | None]
    record_event: Callable[[str, str, dict | None], None]
    set_last_error: Callable[[str | None], None]
    get_last_error: Callable[[], str | None]
    mutation_gate: Any


task_controller_dependencies: TaskControllerDependencies | None = None


def configure_dependencies(value: TaskControllerDependencies):
    """由启动入口注入任务场景依赖，避免控制器反向导入启动编排模块。"""

    global task_controller_dependencies
    task_controller_dependencies = value


def require_task_controller_dependencies() -> TaskControllerDependencies:
    if task_controller_dependencies is None:
        raise RuntimeError("任务场景控制器依赖未初始化")
    return task_controller_dependencies


def _world_mutation(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with require_task_controller_dependencies().mutation_gate.legacy(allow_safety=True):
            return function(*args, **kwargs)
    wrapped.__signature__ = inspect.signature(function, eval_str=True)
    return wrapped


@router.post("/spawn/if-empty")
def spawn_in_empty_world(command: SpawnInEmptyWorldRequest):
    dependencies = require_task_controller_dependencies()
    # Reserve the mutation slot across both preconditions and the native spawn.
    # The new client can safely talk to old gateways: they return 404 for this URL.
    with dependencies.mutation_gate.legacy(exclusive=True):
        world = dependencies.current_world()
        if world is None or str(world.id) != command.expected_world_id:
            raise HTTPException(409, "当前世界已变化，请刷新后重新确认")
        if dependencies.get_ego_vehicle() is not None:
            raise HTTPException(409, "当前地图已存在自车，请刷新车辆状态")
        if any(vehicle.attributes.get("role_name") in {"hero", "ego_vehicle"}
               for vehicle in world.get_actors().filter("vehicle.*")):
            raise HTTPException(409, "当前世界已有未接管的自车，请先恢复原有会话")
        return spawn_ego_vehicle(SpawnEgoVehicleRequest(autopilot=False))


@router.post("/spawn")
@_world_mutation
def spawn_ego_vehicle(command: SpawnEgoVehicleRequest):
    """生成被测车辆。"""

    controller_dependencies = require_task_controller_dependencies()
    world = controller_dependencies.ensure_world()
    carla_module = controller_dependencies.get_carla_module()
    if not world or carla_module is None:
        return {"ok": False, "error": controller_dependencies.get_last_error()}
    try:
        controller_dependencies.cleanup_actor(controller_dependencies.get_ego_vehicle())
        controller_dependencies.set_ego_vehicle(None)
        blueprints = world.get_blueprint_library().filter(command.blueprint_filter)
        if not blueprints:
            blueprints = world.get_blueprint_library().filter("vehicle.*")
        blueprint = blueprints[0]
        if blueprint.has_attribute("role_name"):
            blueprint.set_attribute("role_name", "hero")

        spawn_points = world.get_map().get_spawn_points()
        ego_vehicle = None
        for offset in range(len(spawn_points)):
            point = spawn_points[(int(time.time()) + offset) % len(spawn_points)]
            ego_vehicle = world.try_spawn_actor(blueprint, point)
            if ego_vehicle is not None:
                break
        if ego_vehicle is None:
            return {"ok": False, "error": "没有可用的车辆生成点"}

        if command.autopilot:
            traffic_manager = controller_dependencies.get_traffic_manager()
            if traffic_manager is not None:
                ego_vehicle.set_autopilot(True, controller_dependencies.get_traffic_manager_port())
                controller_dependencies.set_autopilot_enabled(True)
        else:
            controller_dependencies.set_autopilot_enabled(False)

        controller_dependencies.set_ego_vehicle(ego_vehicle)
        controller_dependencies.append_actor(ego_vehicle)
        controller_dependencies.attach_ego_collision_sensor()
        controller_dependencies.reattach_runtime_sensors()
        controller_dependencies.spawn_camera(True)
        controller_dependencies.set_last_error(None)
        return {"ok": True, "ego": controller_dependencies.build_actor_snapshot(ego_vehicle)}
    except Exception as exc:
        logger.exception("生成被测车辆失败")
        controller_dependencies.set_last_error(str(exc))
        return {"ok": False, "error": str(exc)}


@router.post("/scenario/standard-road")
@_world_mutation
def create_standard_road_test_scenario(command: CreateRoadTestScenarioRequest):
    """在原生 CARLA 世界生成标准道路测试场景。"""

    controller_dependencies = require_task_controller_dependencies()
    world = controller_dependencies.ensure_world()
    carla_module = controller_dependencies.get_carla_module()
    if not world or carla_module is None:
        return {"ok": False, "error": controller_dependencies.get_last_error()}
    try:
        scenario_spec = controller_dependencies.task_service.build_standard_road_test_spec(
            ego_filter=command.ego_filter,
            pedestrians=command.pedestrians,
            obstacles=command.obstacles,
            signs=command.signs,
            npc_vehicles=command.npc_vehicles,
            autopilot=command.autopilot,
        )
        controller_dependencies.cleanup_scenario_actors()
        ego_vehicle_result = spawn_ego_vehicle(
            SpawnEgoVehicleRequest(
                blueprint_filter=scenario_spec.ego_vehicle_spawn.blueprint_filter,
                autopilot=scenario_spec.autopilot,
            )
        )
        if not ego_vehicle_result.get("ok"):
            return ego_vehicle_result
        ego_vehicle = controller_dependencies.get_ego_vehicle()
        if ego_vehicle is None:
            return {"ok": False, "error": "被测车辆生成失败"}

        library = world.get_blueprint_library()
        ego_transform = ego_vehicle.get_transform()
        spawned_entities: list[dict] = []

        if command.pedestrians:
            waypoint = controller_dependencies.road_waypoint_ahead(ego_transform, 35)
            if waypoint:
                transform = controller_dependencies.shifted_transform(waypoint.transform, right_offset=3.2, z_offset=0.1)
                transform.rotation.yaw = waypoint.transform.rotation.yaw - 90
                walker_blueprint = controller_dependencies.find_blueprint(library, ["walker.pedestrian.0007", "walker.pedestrian.*"])
                controller_dependencies.spawn_actor_safe(world, walker_blueprint, transform, "前方35m行人", spawned_entities)

        if command.obstacles:
            waypoint = controller_dependencies.road_waypoint_ahead(ego_transform, 55)
            if waypoint:
                cone_blueprint = controller_dependencies.find_blueprint(
                    library,
                    ["static.prop.constructioncone", "static.prop.trafficcone*", "static.prop.warningconstruction"],
                )
                barrier_blueprint = controller_dependencies.find_blueprint(
                    library,
                    ["static.prop.streetbarrier", "static.prop.trafficwarning", "static.prop.warningaccident"],
                )
                controller_dependencies.spawn_actor_safe(
                    world,
                    cone_blueprint,
                    controller_dependencies.shifted_transform(waypoint.transform, right_offset=-0.8, z_offset=0.1),
                    "前方55m锥桶",
                    spawned_entities,
                )
                controller_dependencies.spawn_actor_safe(
                    world,
                    barrier_blueprint,
                    controller_dependencies.shifted_transform(waypoint.transform, right_offset=0.8, z_offset=0.1),
                    "前方55m障碍物",
                    spawned_entities,
                )

        if command.signs:
            waypoint = controller_dependencies.road_waypoint_ahead(ego_transform, 80)
            if waypoint:
                sign_blueprint = controller_dependencies.find_blueprint(
                    library,
                    ["static.prop.stopsign", "static.prop.trafficwarning", "static.prop.speedlimit*"],
                )
                sign_transform = controller_dependencies.shifted_transform(waypoint.transform, right_offset=4.2, z_offset=0.1)
                sign_transform.rotation.yaw = waypoint.transform.rotation.yaw - 90
                controller_dependencies.spawn_actor_safe(world, sign_blueprint, sign_transform, "前方80m交通标志", spawned_entities)

        for index in range(command.npc_vehicles):
            distance = 70 + index * 18
            waypoint = controller_dependencies.road_waypoint_ahead(ego_transform, distance)
            if not waypoint:
                continue
            vehicle_blueprint = controller_dependencies.find_blueprint(library, ["vehicle.audi.a2", "vehicle.lincoln.mkz_2017", "vehicle.*"])
            npc_transform = controller_dependencies.shifted_transform(waypoint.transform, right_offset=0.0, z_offset=0.3)
            controller_dependencies.spawn_actor_safe(world, vehicle_blueprint, npc_transform, f"前方{distance}m NPC车辆", spawned_entities)

        controller_dependencies.spawn_camera(True)
        controller_dependencies.record_event(
            "scenario",
            "标准道路测试场景已生成：被测车辆前方100m内布置行人、障碍物、标志和NPC车辆",
            {"actors": spawned_entities},
        )
        controller_dependencies.set_last_error(None)
        return {
            "ok": True,
            "ego": controller_dependencies.build_actor_snapshot(controller_dependencies.get_ego_vehicle()),
            "actors": spawned_entities,
        }
    except Exception as exc:
        logger.exception("生成标准道路测试场景失败")
        controller_dependencies.set_last_error(str(exc))
        return {"ok": False, "error": str(exc)}
