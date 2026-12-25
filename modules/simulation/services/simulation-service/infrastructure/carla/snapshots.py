"""Actor/status snapshots (extracted verbatim from bootstrap).

Runtime collaborators are injected by bootstrap via bind() before serving;
bootstrap re-exports every name. No behavior change.
"""
from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Any

from application.runtime.vehicle_geometry import GeometryReadbackCache

state = None
carla = None
_camera_geometry = None
_live_video_encoder = None
_pipeline_metrics = None
CARLA_HOST = CARLA_PORT = CARLA_ROOT = None


def _unbound(*_args, **_kwargs):
    raise RuntimeError("snapshots.bind() not called")


clear_runtime_session = _unbound
log_backend_exception = _unbound
operation_queue_snapshot = _unbound
platform_snapshot = _unbound
runtime_status = _unbound
safety_status = _unbound
connection_health_snapshot = _unbound
sensor_telemetry_snapshot = _unbound


def bind(**collaborators):
    globals().update(collaborators)


_geometry_readback = GeometryReadbackCache(ttl_seconds=2.0)


def actor_snapshot(actor: Any | None, transform: Any = None, velocity: Any = None,
                   frame_id: int | None = None):
    """构造 actor 快照。

    `transform` / `velocity` 可由调用方传入：右屏检测框一次要取上百个 actor，
    逐个 `actor.get_transform()` 是上百次 CARLA RPC（串行排队，几百毫秒），
    改由 `world.get_snapshot()` 一次取全量再分发，避免把 /api/status 拖到超时。
    """
    if not actor:
        return None
    try:
        if transform is None:
            transform = actor.get_transform()
        if velocity is None:
            velocity = actor.get_velocity()
        speed = math.sqrt(velocity.x**2 + velocity.y**2 + velocity.z**2)
        result = {
            "id": actor.id,
            "type": actor.type_id,
            "location": {
                "x": round(transform.location.x, 2),
                "y": round(transform.location.y, 2),
                "z": round(transform.location.z, 2),
            },
            "rotation": {
                "pitch": round(transform.rotation.pitch, 2),
                "yaw": round(transform.rotation.yaw, 2),
                "roll": round(transform.rotation.roll, 2),
            },
            "speed_mps": round(speed, 2),
            "speed_kmh": round(speed * 3.6, 2),
        }
        if actor is getattr(state, "ego", None):
            result.update(control=None, control_source=None)
            try:
                # CARLA Vehicle::GetControl reads the client's latest
                # ActorSnapshot control cache. Never query physics/control
                # RPCs or collect controls for every surrounding Actor.
                reader = getattr(actor, "get_control", None)
                if actor.type_id.startswith("vehicle.") and callable(reader):
                    control = reader()
                    numbers = {key: getattr(control, key, None) for key in ("steer", "throttle", "brake")}
                    valid = all(isinstance(value, (int, float)) and not isinstance(value, bool)
                                and math.isfinite(value) for value in numbers.values())
                    valid = valid and -1.0 <= numbers["steer"] <= 1.0 and all(
                        0.0 <= numbers[key] <= 1.0 for key in ("throttle", "brake"))
                    flags = {key: getattr(control, key, None) for key in ("reverse", "hand_brake")}
                    if valid and all(isinstance(value, bool) for value in flags.values()):
                        result.update(control={**{key: float(value) for key, value in numbers.items()}, **flags},
                                      control_source="carla_vehicle_control")
            except Exception:
                # An unavailable control observation cannot erase the valid
                # ego pose or be replaced by a fabricated straight-ahead zero.
                pass
            # 车辆几何/物理参数引擎回读（轴距/轮距/质心/轮胎/制动/质量），
            # 2 秒缓存避免逐帧 RPC；读不到时为 None，前端显示未接入。
            result["geometry"] = _geometry_readback.get(
                actor, transform=transform, frame_id=frame_id)
        return result
    except Exception as exc:
        log_backend_exception("actor_snapshot", exc)
        state.last_error = str(exc)
        return None


def truth_frame_snapshot():
    """Read one world frame for all truth poses in the same response."""
    world = state.world
    if world is None:
        return None
    try:
        return world.get_snapshot()
    except Exception:
        return None


def truth_frame_metadata(frame_snapshot):
    if frame_snapshot is None:
        return {"frame_id": None, "simulation_time": None}
    timestamp = getattr(frame_snapshot, "timestamp", None)
    elapsed = getattr(timestamp, "elapsed_seconds", None)
    return {"frame_id": getattr(frame_snapshot, "frame", None),
            "simulation_time": float(elapsed) if elapsed is not None and math.isfinite(float(elapsed)) else None}


def truth_actor_snapshot(actor, frame_snapshot):
    """A missing Actor in an available frame is missing, not a newer RPC pose."""
    if actor is None:
        return None, None
    if frame_snapshot is None:
        return actor_snapshot(actor), None
    try:
        frame = frame_snapshot.find(actor.id)
        if frame is None:
            return None, None
        transform = frame.get_transform()
        snapshot = actor_snapshot(actor, transform=transform, velocity=frame.get_velocity(),
                                  frame_id=getattr(frame_snapshot, "frame", None))
    except Exception:
        return None, None
    if snapshot is not None:
        try:
            # Project the same ActorSnapshot's world acceleration onto the
            # vehicle forward axis. The IMU reports separate, raw specific force.
            acceleration = frame.get_acceleration()
            forward = transform.get_forward_vector()
            longitudinal = acceleration.x * forward.x + acceleration.y * forward.y + acceleration.z * forward.z
            if math.isfinite(longitudinal):
                snapshot.update(longitudinal_acceleration_mps2=longitudinal,
                                acceleration_source="carla_actor_snapshot")
        except (AttributeError, TypeError, ValueError, RuntimeError):
            # Older CARLA builds and invalid samples leave only this metric unavailable.
            pass
    return snapshot, transform


def camera_geometry_snapshot(frame_snapshot=None, ego_transform=None):
    world = state.world
    return _camera_geometry.profile(state.camera, state.ego,
        getattr(world, "id", id(world)), frame_snapshot=frame_snapshot,
        ego_transform=ego_transform) if world is not None else None


def status_snapshot(include_world_details: bool = True):
    runtime = runtime_status()
    connected = state.world is not None and runtime["rpc_port_open"]
    if not runtime["running"]:
        clear_runtime_session()
    maps = []
    current_map = None
    camera_online = state.camera is not None
    if include_world_details and state.client and state.world:
        try:
            maps = [Path(item).stem for item in state.client.get_available_maps()]
            current_map = Path(state.world.get_map().name).stem
            state.last_maps = sorted(set(maps))
            state.last_map = current_map
            camera_online = state.camera is not None
        except Exception as exc:
            state.last_error = str(exc)
            connected = False
    with state.frame_lock:
        has_frame = state.has_frame
    frame_snapshot = truth_frame_snapshot()
    health_reader = globals().get("connection_health_snapshot")
    health = health_reader(runtime, frame_snapshot) if health_reader is not None else {"connected": connected}
    connected = bool(connected and health["connected"])
    ego_snapshot, ego_transform = truth_actor_snapshot(state.ego, frame_snapshot)
    return {
        "connected": connected,
        "connection_health": health,
        "host": CARLA_HOST,
        "port": CARLA_PORT,
        "traffic_manager_port": state.traffic_manager_port,
        "autopilot_enabled": state.autopilot_enabled,
        "carla_root": str(CARLA_ROOT),
        "python_api_loaded": carla is not None,
        "last_error": state.last_error,
        "current_map": current_map or state.last_map,
        "maps": sorted(set(maps)) or state.last_maps,
        **truth_frame_metadata(frame_snapshot),
        "ego": ego_snapshot,
        "actors": detection_snapshot(frame_snapshot=frame_snapshot, ego_transform=ego_transform) if frame_snapshot is not None else [],
        "camera_geometry": camera_geometry_snapshot(frame_snapshot, ego_transform),
        "sensor_telemetry": globals().get("sensor_telemetry_snapshot", lambda **_kwargs: None)(connected=connected),
        "camera_online": camera_online,
        "has_frame": has_frame,
        "connected_at": state.connected_at,
        "runtime": runtime,
        "phase": state.phase,
        "phase_detail": state.phase_detail,
        "operation": state.operation,
        "operation_queue": operation_queue_snapshot(),
        "ai_loop": state.ai_loop,
        "safety": safety_status(),
        "stream": {
            **state.stream_config,
            "encoded_fps": round(state.encoded_fps, 1),
            "frame_bytes": len(state.last_frame or b""),
            "codec": state.h264_codec,
            "encoding": globals()["_live_video_encoder"].snapshot() if "_live_video_encoder" in globals() else None,
        },
        "platform": platform_snapshot(),
    }


# Actor local boxes include real center offsets, orientation and extent. Cache
# by world/Actor rather than type: traffic-light boxes of one type can differ.
_ACTOR_BOX_CACHE: dict[tuple, dict] = {}
_ACTOR_SIZE_LOCK = threading.Lock()


def actor_box_geometry(actor: Any) -> dict | None:
    """Actual local Actor box, cached by world and Actor, never guessed by type.

    Some traffic Actors of the same type have different box centers. A bounded
    Actor cache preserves those offsets without a per-frame bounding_box RPC.
    """
    world = state.world
    key = (getattr(world, "id", id(world)), getattr(actor, "id", None))
    if key[1] is None:
        return None
    with _ACTOR_SIZE_LOCK:
        cached = _ACTOR_BOX_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        box = actor.bounding_box
        location = {k: float(getattr(box.location, k)) for k in ("x", "y", "z")}
        rotation = {k: float(getattr(box.rotation, k)) for k in ("pitch", "yaw", "roll")}
        extent = {k: float(getattr(box.extent, k)) for k in ("x", "y", "z")}
        if not all(math.isfinite(v) for group in (location, rotation, extent) for v in group.values()):
            return None
        if not all(0 < v < 100 for v in extent.values()):
            return None
        result = {"location": location, "rotation": rotation, "extent": extent}
    except Exception:
        return None
    with _ACTOR_SIZE_LOCK:
        _ACTOR_BOX_CACHE[key] = result
        while len(_ACTOR_BOX_CACHE) > 512:
            _ACTOR_BOX_CACHE.pop(next(iter(_ACTOR_BOX_CACHE)))
    return result


def actor_box_size(actor: Any) -> dict[str, float] | None:
    try:
        box = actor_box_geometry(actor)
        if box is None:
            return None
        size = {
            "length": round(box["extent"]["x"] * 2.0, 2),
            "width": round(box["extent"]["y"] * 2.0, 2),
            "height": round(box["extent"]["z"] * 2.0, 2),
        }
    except Exception:
        return None
    return size


def detection_snapshot(radius: float = 95.0, *, frame_snapshot=None, ego_transform=None):
    """右屏检测框用的 actor 列表：世界里所有车辆 / 行人 / 信号灯，排除自车与传感器。

    之前的实现只返回 `state.scenario_actors`（场景编辑器生成的那几个 actor），
    地图自带的车、行人和红绿灯完全不在列表里 —— 左屏看得见、右屏没有，这就是
    「道具车对不上」的直接原因。这里改为遍历世界 actor，并按自车半径裁剪。

    性能：transform / velocity 一律从 `world.get_snapshot()` 里取（一次 RPC 拿到
    全量帧快照），而不是对每个 actor 单独 `get_transform()`。逐个取时上百辆车会
    串行排队几百毫秒，把 /api/status 拖到超时，进而压垮 Windows 上的 asyncio
    accept 循环（WinError 64）。

    同时补上 `size`（来自 `actor.bounding_box` 的真实长宽高），前端不再写死 4.6×2.0×1.6。
    """
    world = state.world
    if world is None:
        return []
    ego = state.ego
    if frame_snapshot is None:
        frame_snapshot = truth_frame_snapshot()
    if ego_transform is None and ego is not None:
        try:
            ego_frame = frame_snapshot.find(ego.id) if frame_snapshot is not None else None
            ego_transform = ego_frame.get_transform() if ego_frame is not None else (
                ego.get_transform() if frame_snapshot is None else None)
        except Exception:
            ego_transform = None
    # An available frame lacking the current ego cannot be anchored honestly.
    if ego is not None and ego_transform is None:
        return []
    ego_loc = ego_transform.location if ego_transform is not None else None
    radius_sq = radius * radius
    out = []
    try:
        for actor in world.get_actors():
            type_id = getattr(actor, "type_id", "") or ""
            if not (type_id.startswith("vehicle.")
                    or type_id.startswith("walker.")
                    or type_id.startswith("traffic.")):
                continue
            if ego is not None and actor.id == ego.id:
                continue
            transform = None
            velocity = None
            if frame_snapshot is not None:
                try:
                    actor_frame = frame_snapshot.find(actor.id)
                    if actor_frame is not None:
                        transform = actor_frame.get_transform()
                        velocity = actor_frame.get_velocity()
                except Exception:
                    transform = None
            if transform is None and frame_snapshot is not None:
                continue
            if transform is None:
                try:
                    transform = actor.get_transform()
                except Exception:
                    continue
            if ego_loc is not None:
                dx = transform.location.x - ego_loc.x
                dy = transform.location.y - ego_loc.y
                if dx * dx + dy * dy > radius_sq:
                    continue
            item = actor_snapshot(actor, transform=transform, velocity=velocity)
            if item is None:
                continue
            if type_id.startswith("traffic.traffic_light"):
                try:
                    item["traffic_light_state"] = str(actor.get_state()).rsplit(".", 1)[-1]
                except Exception:
                    pass
            box = actor_box_geometry(actor)
            if box is not None:
                item["bounding_box"] = box
                item["size"] = {"length": round(box["extent"]["x"] * 2, 2),
                                "width": round(box["extent"]["y"] * 2, 2),
                                "height": round(box["extent"]["z"] * 2, 2)}
            out.append(item)
    except Exception as exc:
        log_backend_exception("detection_snapshot", exc)
    return out


def fast_vehicle_snapshot():
    """Read only one genuine cached world frame and its bound ego.

    CARLA get_snapshot/get_control are client-cache getters. No Actor list,
    geometry, sensor summary, runtime process probing or platform assembly is
    allowed on this lane. A duplicate world frame never renews capture time.
    """
    world, ego = state.world, state.ego
    world_id = str(getattr(world, "id", ""))
    if world is None:
        return {"world_id": world_id, "connected": False, "ego": None,
                "frame_id": None, "simulation_time": None}
    frame = world.get_snapshot()
    frame_id = getattr(frame, "frame", None)
    if isinstance(frame_id, bool) or not isinstance(frame_id, int) or frame_id < 0:
        raise ValueError("Fast vehicle observation has no genuine world frame")
    health_reader = globals().get("connection_health_snapshot")
    health = health_reader(getattr(state, "runtime_cache", {}), frame, include_sensors=False, expected_world=world)
    actor, _ = truth_actor_snapshot(ego, frame)
    # A session can change while native getters release the GIL. Never publish
    # an old-world observation under the newly selected world/vehicle identity.
    if state.world is not world or state.ego is not ego:
        raise ValueError("Fast vehicle source changed during collection")
    return {"world_id": world_id, "connected": health["connected"],
            "ego": actor, **truth_frame_metadata(frame)}


def actors_snapshot():
    """周围 Actor 真值高频通道：一次缓存帧取全部位姿，不做逐 Actor RPC。

    右屏/雷达视图的 Actor 框原先跟着 `state` 主题走，两秒才刷新一次，于是
    前车明明已经开到前方，绿框还停两秒前的位置。这里只读一帧
    `world.get_snapshot()`（客户端缓存）与客户端 Actor 名册，把同帧的自车
    位姿一起带出去 —— 消费端不需要再拿 0.25 s 的自车位姿去配 10 Hz 的
    Actor 列表。
    """
    world, ego = state.world, state.ego
    world_id = str(getattr(world, "id", ""))
    empty = {"world_id": world_id, "ego_id": getattr(ego, "id", None),
             "frame_id": None, "simulation_time": None, "ego": None, "actors": []}
    if world is None:
        return empty
    frame = truth_frame_snapshot()
    if frame is None:
        return empty
    ego_actor, ego_transform = truth_actor_snapshot(ego, frame)
    if ego is not None and ego_transform is None:
        # 帧里没有当前自车就无法诚实摆放 Actor 框，宁可空一帧也不套旧锚点。
        return {**empty, **truth_frame_metadata(frame)}
    started = time.perf_counter()
    actors = detection_snapshot(frame_snapshot=frame, ego_transform=ego_transform)
    metrics = globals().get("_pipeline_metrics")
    if metrics is not None:
        metrics.observe("actors_collection", time.perf_counter() - started)
    # 原生 getter 会释放 GIL，采集期间可能已经换了世界/自车。
    if state.world is not world or state.ego is not ego:
        raise ValueError("Fast Actor source changed during collection")
    return {"world_id": world_id, "ego_id": getattr(ego, "id", None),
            **truth_frame_metadata(frame), "ego": ego_actor, "actors": actors}


def realtime_status_snapshot():
    def measured(stage, callback):
        metrics = globals().get("_pipeline_metrics")
        if metrics is None:
            return callback()
        started = time.perf_counter()
        try:
            return callback()
        finally:
            metrics.observe(stage, time.perf_counter() - started)
    runtime = measured("world_runtime", runtime_status)
    with state.frame_lock:
        has_frame = state.has_frame
        frame_bytes = len(state.last_frame or b"")
    frame_snapshot = measured("world_snapshot", truth_frame_snapshot)
    health_reader = globals().get("connection_health_snapshot")
    health = (health_reader(runtime, frame_snapshot) if health_reader is not None else
              {"connected": state.world is not None and runtime["rpc_port_open"]})
    ego_snapshot, ego_transform = truth_actor_snapshot(state.ego, frame_snapshot)
    actors = measured("world_actors", lambda: detection_snapshot(
        frame_snapshot=frame_snapshot, ego_transform=ego_transform)) if frame_snapshot is not None else []
    camera_geometry = measured("world_camera_geometry", lambda: camera_geometry_snapshot(frame_snapshot, ego_transform))
    platform = measured("world_platform", platform_snapshot)
    return {
        "connected": health["connected"],
        "connection_health": health,
        "host": CARLA_HOST,
        "port": CARLA_PORT,
        "traffic_manager_port": state.traffic_manager_port,
        "autopilot_enabled": state.autopilot_enabled,
        "carla_root": str(CARLA_ROOT),
        "python_api_loaded": carla is not None,
        "last_error": state.last_error,
        "current_map": state.last_map,
        "maps": state.last_maps,
        **truth_frame_metadata(frame_snapshot),
        "ego": ego_snapshot,
        "actors": actors,
        "camera_geometry": camera_geometry,
        "sensor_telemetry": globals().get("sensor_telemetry_snapshot", lambda **_kwargs: None)(
            connected=health["connected"]),
        "camera_online": state.camera is not None,
        "has_frame": has_frame,
        "connected_at": state.connected_at,
        "runtime": runtime,
        "phase": state.phase,
        "phase_detail": state.phase_detail,
        "operation": state.operation,
        "operation_queue": operation_queue_snapshot(),
        "ai_loop": state.ai_loop,
        "safety": safety_status(),
        "stream": {
            **state.stream_config,
            "encoded_fps": round(state.encoded_fps, 1),
            "frame_bytes": frame_bytes,
            "codec": state.h264_codec,
            "encoding": globals()["_live_video_encoder"].snapshot() if "_live_video_encoder" in globals() else None,
        },
        "platform": platform,
    }


