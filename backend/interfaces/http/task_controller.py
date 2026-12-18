from __future__ import annotations

import logging
import time
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from functools import wraps
import inspect
from threading import Lock
from typing import Any, Callable, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from application.task_app_service import TaskAppService
from application.runtime.brake_pad import TRACK
from application.runtime.carla_runtime_provider import sensor_listener_state


logger = logging.getLogger("aistar.backend.task_controller")
router = APIRouter(prefix="/api", tags=["任务场景"])


EgoBlueprint = Literal["vehicle.tesla.model3", "vehicle.nissan.patrol"]


class SpawnEgoVehicleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    blueprint_filter: EgoBlueprint = "vehicle.tesla.model3"
    autopilot: bool = False


class SpawnInEmptyWorldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_world_id: str = Field(pattern=r"^(0|[1-9][0-9]{0,19})$")
    blueprint_filter: EgoBlueprint = "vehicle.tesla.model3"
    expected_connected_at: float | None = Field(default=None, strict=True, allow_inf_nan=False, gt=0)
    operation_id: UUID = Field(default_factory=uuid4)


class VerifiedSpawnRequest(SpawnInEmptyWorldRequest):
    blueprint_filter: EgoBlueprint
    expected_connected_at: float = Field(strict=True, allow_inf_nan=False, gt=0)
    operation_id: UUID


class CreateRoadTestScenarioRequest(BaseModel):
    ego_filter: EgoBlueprint = "vehicle.tesla.model3"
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
    read_spawn_state: Callable[[], dict]
    rollback_spawn: Callable[[Any, dict], None]
    checkpoint_session: Callable[[], None]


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
        with require_task_controller_dependencies().mutation_gate.legacy(exclusive=True):
            return function(*args, **kwargs)
    wrapped.__signature__ = inspect.signature(function, eval_str=True)
    return wrapped


# The same exclusive gate serializes world mutation. Readers only see immutable
# copies of operation receipts and never take the native mutation slot.
_receipts: OrderedDict[str, dict] = OrderedDict()
_receipt_lock = Lock()


def _publish(receipt):
    with _receipt_lock:
        _receipts[receipt["operationId"]] = deepcopy(receipt)
        while len(_receipts) > 256:
            _receipts.popitem(last=False)


def spawn_is_settled(world):
    """A pending or uncertain native creation must never become a resume point."""
    world_id = str(world.id)
    with _receipt_lock:
        return not any(r["state"] in {"pending", "unknown"} and r["worldId"] == world_id
                       for r in _receipts.values())


def require_settled_spawn(world):
    """Older creation URLs must not bypass an unresolved operation."""
    if not spawn_is_settled(world):
        raise HTTPException(409, "本世界有未确认的创建结果，禁止重复写入")


@router.get("/spawn/if-empty/operations/{operation_id}")
def spawn_receipt(operation_id: UUID):
    with _receipt_lock:
        result = deepcopy(_receipts.get(str(operation_id)))
    if not result:
        raise HTTPException(404, "缺少创建回执，请只读核对世界，不要重新提交")
    return result


def _empty_world(deps, world, command):
    if world is None or str(world.id) != command.expected_world_id or deps.current_world() is not world:
        raise HTTPException(409, "当前世界已变化，请刷新后重新确认")
    state = deps.read_spawn_state()
    if command.expected_connected_at is not None and state["connectedAt"] != command.expected_connected_at:
        raise HTTPException(409, "引擎连接已变化，请刷新后重新确认")
    if (deps.get_ego_vehicle() is not None or state["collision"] is not None or state["sensors"]
            or state["controlled"] or len(world.get_actors().filter("vehicle.*")) > 0):
        raise HTTPException(409, "当前世界有车辆、控制会话或残留挂载，禁止替换")
    require_settled_spawn(world)
    library = world.get_blueprint_library()
    matches = [item for item in library.filter(command.blueprint_filter) if item.id == command.blueprint_filter]
    if len(matches) != 1 or not matches[0].has_attribute("role_name"):
        raise HTTPException(409, "指定车辆蓝图不可用，禁止回退到其他车型")
    if not all(state["enabled"].values()):
        raise HTTPException(409, "存在不支持的传感器，无法确认完整挂载")
    native_map = world.get_map()
    points = native_map.get_spawn_points()
    # The controlled straight has no town spawn order. Keep its drop point
    # identical across engine builds, without changing other imported roads.
    export = getattr(native_map, "to_opendrive", None)
    if callable(export) and export() == TRACK:
        waypoint = native_map.get_waypoint_xodr(7, -1, 20.)
        if waypoint is None:
            raise HTTPException(409, "制动场地缺少已核验的起点")
        point = waypoint.transform
        location = point.location
        location.y = .5
        location.z += .45
        point.location = location
        points = [point]
    if not points:
        raise HTTPException(409, "没有可用的车辆生成点")
    return state, matches[0], points


@router.get("/spawn/if-empty/check")
def check_empty_spawn(blueprint_filter: EgoBlueprint,
                      expected_world_id: str = Query(pattern=r"^(0|[1-9][0-9]{0,19})$"),
                      expected_connected_at: float = Query(gt=0, allow_inf_nan=False)):
    deps = require_task_controller_dependencies()
    with deps.mutation_gate.legacy(exclusive=True):
        world = deps.current_world()
        command = SpawnInEmptyWorldRequest(expected_world_id=expected_world_id,
            blueprint_filter=blueprint_filter, expected_connected_at=expected_connected_at)
        before, _, points = _empty_world(deps, world, command)
        return {"ok": True, "worldId": str(world.id), "connectedAt": before["connectedAt"],
                "blueprint": blueprint_filter, "spawnPoints": len(points),
                "sensors": _expected_sensors(before)}


def _expected_sensors(before):
    return {**before["enabled"], "collision": "sensor.other.collision", "camera": "sensor.camera.rgb"}


def _read_spawn(deps, world, before, ego, blueprint):
    current = deps.read_spawn_state()
    if (deps.current_world() is not world or str(world.id) != before["worldId"]
            or deps.get_ego_vehicle() is not ego or current["controlled"]
            or current["connectedAt"] != before["connectedAt"] or current["enabled"] != before["enabled"]):
        raise RuntimeError("创建期间世界、车辆或传感器配置已变化")
    actor = world.get_actor(ego.id)
    if (not actor or not actor.is_alive or actor.type_id != blueprint or actor.id != ego.id
            or actor.attributes.get("role_name") != "hero" or ego.type_id != blueprint):
        raise RuntimeError("自车原生身份回读不一致")
    sensors = {**current["sensors"], "collision": current["collision"], "camera": current["camera"]}
    expected = _expected_sensors(before)
    if sensors.keys() != expected.keys():
        raise RuntimeError("挂载的传感器与启用配置不符")
    result = {}
    ids = {ego.id}
    for key, model in expected.items():
        attached = sensors[key]
        native = world.get_actor(attached.id) if attached is not None else None
        if (not native or not native.is_alive or native.id in ids or native.id != attached.id
                or native.type_id != model or sensor_listener_state(attached) is not True
                or not native.parent or native.parent.id != ego.id):
            raise RuntimeError(f"{key} 传感器身份、父级或监听状态回读失败")
        ids.add(native.id)
        result[key] = {"id": native.id, "type": model, "parentId": ego.id}
    snapshot = deps.build_actor_snapshot(ego)
    if not snapshot or snapshot.get("id") != ego.id or snapshot.get("type") != blueprint:
        raise RuntimeError("自车状态快照与原生身份不一致")
    return snapshot, result


def _spawn_transaction(deps, world, command):
    operation_id = str(command.operation_id)
    with _receipt_lock:
        if operation_id in _receipts:
            raise HTTPException(409, "操作号已使用，请只读查询原回执")
    before, blueprint, points = _empty_world(deps, world, command)
    before["worldId"] = command.expected_world_id
    blueprint.set_attribute("role_name", "hero")
    receipt = {"operationId": operation_id, "worldId": str(world.id),
               "connectedAt": before["connectedAt"], "blueprint": blueprint.id, "state": "pending"}
    deps.record_event("ego_spawn", "空世界自车创建预检通过", dict(receipt))
    _publish(receipt)
    ego = None
    uncertain = False
    try:
        for point in points:
            if deps.current_world() is not world or str(world.id) != command.expected_world_id:
                raise RuntimeError("已切换世界")
            uncertain = True
            ego = world.try_spawn_actor(blueprint, point)
            uncertain = False
            if ego is not None:
                break
        if ego is None:
            raise RuntimeError("车辆生成点均不可用")
        receipt["actorId"] = ego.id
        if ego.type_id != blueprint.id or deps.current_world() is not world:
            raise RuntimeError("生成车型或世界身份不一致")
        deps.set_ego_vehicle(ego)
        deps.append_actor(ego)
        deps.set_autopilot_enabled(False)
        if deps.attach_ego_collision_sensor() is not True:
            raise RuntimeError("碰撞传感器挂载失败")
        deps.reattach_runtime_sensors()
        if deps.spawn_camera(True) is not True:
            raise RuntimeError("相机挂载失败")
        snapshot, sensors = _read_spawn(deps, world, before, ego, blueprint.id)
        deps.set_last_error(None)
        success = {**receipt, "ok": True, "state": "committed", "ego": snapshot, "sensors": sensors}
        deps.record_event("ego_spawn", "自车及已启用传感器挂载回读通过", success)
        _publish(success)
        return success
    except Exception as exc:
        logger.exception("自车创建未完成")
        message = str(exc)
        if ego is not None:
            try:
                if deps.current_world() is not world or str(world.id) != command.expected_world_id:
                    raise RuntimeError("世界已切换，禁止跨世界清理")
                deps.rollback_spawn(ego, before)
                if world.get_actor(ego.id) is not None or deps.get_ego_vehicle() is not None:
                    raise RuntimeError("回滚后原生自车仍存在")
            except Exception as failure:
                uncertain = True
                message += f"；回滚未确认：{failure}"
        result = {**receipt, "ok": False, "state": "unknown" if uncertain else "rolledBack", "error": message}
        _publish(result)
        deps.set_last_error(message)
        deps.record_event("ego_spawn", "自车创建结果未知" if uncertain else "自车创建失败，未保留自车", result)
        return result


@router.post("/spawn/if-empty/verified")
def spawn_verified(command: VerifiedSpawnRequest):
    return spawn_in_empty_world(command)


@router.post("/spawn/if-empty")
def spawn_in_empty_world(command: SpawnInEmptyWorldRequest):
    dependencies = require_task_controller_dependencies()
    # Reserve the mutation slot across both preconditions and the native spawn.
    with dependencies.mutation_gate.legacy(exclusive=True):
        world = dependencies.current_world()
        if world is None or str(world.id) != command.expected_world_id:
            raise HTTPException(409, "当前世界已变化，请刷新后重新确认")
        if dependencies.get_ego_vehicle() is not None:
            raise HTTPException(409, "当前地图已存在自车，请刷新车辆状态")
        if any(vehicle.attributes.get("role_name") in {"hero", "ego_vehicle"}
               for vehicle in world.get_actors().filter("vehicle.*")):
            raise HTTPException(409, "当前世界已有未接管的自车，请先恢复原有会话")
        result = _spawn_transaction(dependencies, world, command)
        # Camera setup also requests a checkpoint before native readback. Publish
        # only after commit, or after a verified return to the spectator camera.
        if result["state"] in {"committed", "rolledBack"}:
            dependencies.checkpoint_session()
        return result


@router.post("/spawn")
@_world_mutation
def spawn_ego_vehicle(command: SpawnEgoVehicleRequest):
    """生成被测车辆。"""

    controller_dependencies = require_task_controller_dependencies()
    world = controller_dependencies.ensure_world()
    carla_module = controller_dependencies.get_carla_module()
    if not world or carla_module is None:
        return {"ok": False, "error": controller_dependencies.get_last_error()}
    require_settled_spawn(world)
    try:
        blueprints = world.get_blueprint_library().filter(command.blueprint_filter)
        if len(blueprints) != 1 or blueprints[0].id != command.blueprint_filter:
            return {"ok": False, "error": "指定车辆蓝图不可用，禁止自动替换车型"}
        blueprint = blueprints[0]
        if blueprint.has_attribute("role_name"):
            blueprint.set_attribute("role_name", "hero")

        spawn_points = world.get_map().get_spawn_points()
        if not spawn_points:
            return {"ok": False, "error": "没有可用的车辆生成点"}
        controller_dependencies.cleanup_actor(controller_dependencies.get_ego_vehicle())
        controller_dependencies.set_ego_vehicle(None)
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
    require_settled_spawn(world)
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
