from __future__ import annotations

import array
import asyncio
import glob
import io
import csv
import json
import logging
import math
import os
import queue
import random
import socket
import subprocess
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.responses import StreamingResponse
from PIL import Image
from pydantic import BaseModel, Field

try:
    import av  # PyAV：H.264 硬件编码（QSV），用于高清流畅推流
    _HAS_AV = True
except Exception:  # pragma: no cover - PyAV 未安装时优雅降级到 MJPEG
    av = None
    _HAS_AV = False

from application.ego_vehicle_control_service import EgoVehicleControlService
from application.task_app_service import TaskAppService
from domain.simulation_entity.models import ManualEgoVehicleControlCommand
from infrastructure.carla.opendrive_geometry import OpenDriveGeometry
from infrastructure.carla.traffic_manager_adapter import CarlaTrafficManagerAdapter
from interfaces.http import ego_vehicle_controller
from interfaces.http.ego_vehicle_controller import EgoVehicleControllerDependencies
from interfaces.http import task_controller
from interfaces.http.task_controller import TaskControllerDependencies
from interfaces.http import runtime_controller
from interfaces.http.runtime_controller import RuntimeControllerDependencies
from interfaces.http import map_controller
from interfaces.http.map_controller import MapControllerDependencies
from interfaces.http import peripheral_controller
from interfaces.http.peripheral_controller import PeripheralControllerDependencies
from interfaces.http import platform_controller
from interfaces.http.platform_controller import PlatformControllerDependencies
from interfaces.http import result_controller
from interfaces.http.result_controller import ResultControllerDependencies
from interfaces.websocket import realtime_gateway
from interfaces.websocket.realtime_gateway import RealtimeGatewayDependencies
from shared.config import load_carla_settings
from shared.errors import TrafficManagerBindError


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("aistar.backend")


CARLA_ROOT = Path(os.environ.get("CARLA_ROOT", r"D:\CARLA\CARLA_0.9.16")).resolve()
CARLA_HOST = os.environ.get("CARLA_HOST", "127.0.0.1")
CARLA_PORT = int(os.environ.get("CARLA_PORT", "2000"))
CARLA_TM_PORT = int(os.environ.get("CARLA_TM_PORT", "8100"))
AUTO_START_CARLA = os.environ.get("AISTAR_AUTO_START_CARLA", "0").lower() in {"1", "true", "yes", "on"}
AUTO_CONNECT_CARLA = os.environ.get("AISTAR_AUTO_CONNECT_CARLA", "1").lower() in {"1", "true", "yes", "on"}
CARLA_EXE = CARLA_ROOT / "CarlaUE4.exe"
DATA_DIR = Path(os.environ.get("AISTAR_DATA_DIR", Path(__file__).resolve().parent / "data")).resolve()
DATA_FILE = DATA_DIR / "platform_state.json"
ASSET_DIR = DATA_DIR / "assets"
PEDESTRIAN_ASSET_DIR = ASSET_DIR / "pedestrians"
ENTITY_MODEL_ASSET_DIR = ASSET_DIR / "entity-models"
CARLA_SERVER_ARGS = [
    # 画质保持 Epic：传感器画面（光影/反射）不受损，清晰度不降。
    # 卡顿不靠降画质解决，靠离屏渲染去掉无用的主窗口渲染开销——
    # 没人看服务器窗口，GPU 只渲染传感器画面；再配合硬件编码与
    # 浏览器硬解推流，高清也能流畅。若弱显卡上 Epic 离屏仍吃力，
    # 再用 start_carla_performance.bat（Low 离屏）兜底。
    "-quality-level=Epic",
    f"-carla-rpc-port={CARLA_PORT}",
    "-RenderOffScreen",
    "-nosound",
    "-benchmark",
    "-fps=30",
    # 服务器窗口分辨率降到最小，离屏渲染时减少无谓的 UI 渲染开销。
    "-ResX=640",
    "-ResY=360",
]
CARLA_SETTINGS = load_carla_settings()
traffic_manager_adapter = CarlaTrafficManagerAdapter(CARLA_SETTINGS)


def load_carla_module():
    try:
        import carla  # type: ignore

        return carla
    except Exception:
        candidates = []
        candidates += glob.glob(str(CARLA_ROOT / "PythonAPI" / "carla" / "dist" / "carla-*.egg"))
        candidates += glob.glob(str(CARLA_ROOT / "PythonAPI" / "carla" / "dist" / "carla-*.whl"))
        for package in candidates:
            if package not in sys.path:
                sys.path.append(package)
        try:
            import carla  # type: ignore

            return carla
        except Exception:
            return None


carla = load_carla_module()


class LegacyManualEgoVehicleControlRequest(BaseModel):
    throttle: float = Field(0.0, ge=0.0, le=1.0)
    steer: float = Field(0.0, ge=-1.0, le=1.0)
    brake: float = Field(0.0, ge=0.0, le=1.0)
    reverse: bool = False
    hand_brake: bool = False


class LegacySetWeatherRequest(BaseModel):
    preset: str = "ClearNoon"


class LegacySpawnEgoVehicleRequest(BaseModel):
    blueprint_filter: str = "vehicle.tesla.model3"
    autopilot: bool = False


class LegacyCreateRoadTestScenarioRequest(BaseModel):
    ego_filter: str = "vehicle.tesla.model3"
    autopilot: bool = False
    pedestrians: bool = True
    obstacles: bool = True
    signs: bool = True
    npc_vehicles: int = Field(1, ge=0, le=4)


class LegacyLoadMapRequest(BaseModel):
    town: str = "Town10HD_Opt"


class LegacyBsmInjectionRequest(BaseModel):
    target: str = "VUT-01"
    timestamp: float | None = None
    x: float = 0.0
    y: float = 0.0
    speed: float = 0.0
    heading: float = 0.0


class LegacyAiEndpointRequest(BaseModel):
    name: str = "Default AI Endpoint"
    mode: str = "online"
    protocol: str = "REST"
    endpoint: str = "http://127.0.0.1:9000/infer"
    enabled: bool = True


class LegacyConfigureSensorRequest(BaseModel):
    sensor_type: str = "camera"
    enabled: bool = True
    noise: float = 0.0
    dropout: float = 0.0
    fault: str = "none"


class LegacyCreateTestTaskRequest(BaseModel):
    name: str = "Untitled test"
    scenario: str = "Town10HD_Opt"
    batch_count: int = Field(1, ge=1, le=500)
    description: str = ""


class LegacySaveScenarioTemplateRequest(BaseModel):
    name: str = "Scenario"
    map_name: str = "Town10HD_Opt"
    weather: str = "ClearNoon"
    vehicles: int = 4
    notes: str = ""


class LegacyConfigureUserRequest(BaseModel):
    username: str = "tester"
    role: str = "tester"


class LegacyConfigureVideoStreamRequest(BaseModel):
    preset: str = "balanced"


class ScenarioEntityPlacementRequest(BaseModel):
    """可视化场景编辑器传来的单类实体生成参数。"""

    entity_type: str = "pedestrian"
    blueprint_filter: str = ""
    label: str = ""
    distance_ahead: float = Field(35.0, ge=-50.0, le=300.0)
    lateral_offset: float = Field(0.0, ge=-20.0, le=20.0)
    z_offset: float = Field(0.2, ge=-2.0, le=10.0)
    yaw_offset: float = Field(0.0, ge=-360.0, le=360.0)
    count: int = Field(1, ge=1, le=20)
    spacing: float = Field(8.0, ge=0.0, le=50.0)
    behavior: str = "static"
    speed: float = Field(0.0, ge=0.0, le=80.0)


class ParameterizedScenarioRequest(BaseModel):
    """页面参数化生成道路测试场景的请求。"""

    name: str = "参数化道路测试场景"
    map_name: str = ""
    weather: str = "ClearNoon"
    friction: float = Field(0.8, ge=0.1, le=0.9)
    ego_filter: str = "vehicle.tesla.model3"
    autopilot: bool = False
    entities: list[ScenarioEntityPlacementRequest] = Field(default_factory=list)


class AiClosedLoopRequest(BaseModel):
    """AI 闭环运行配置。当前先支持 REST 推理接口。"""

    endpoint: str = "http://127.0.0.1:9000/infer"
    protocol: str = "REST"
    hz: float = Field(5.0, ge=1.0, le=20.0)
    enabled: bool = True


@dataclass
class CarlaState:
    client: Any | None = None
    world: Any | None = None
    ego: Any | None = None
    camera: Any | None = None
    camera_anchor: Any | None = None
    collision_sensor: Any | None = None
    traffic_manager: Any | None = None
    traffic_manager_port: int = CARLA_TM_PORT
    autopilot_enabled: bool = False
    actors: list[Any] = field(default_factory=list)
    scenario_actors: list[Any] = field(default_factory=list)
    sensor_actors: dict[str, Any] = field(default_factory=dict)
    last_frame: bytes | None = None
    frame_lock: threading.Lock = field(default_factory=threading.Lock)
    last_error: str | None = None
    connected_at: float | None = None
    last_maps: list[str] = field(default_factory=list)
    last_map: str | None = None
    bsm_events: list[dict] = field(default_factory=list)
    ai_endpoints: list[dict] = field(default_factory=list)
    sensors: dict[str, dict] = field(default_factory=dict)
    pedestrian_assets: list[dict] = field(default_factory=list)
    entity_model_assets: list[dict] = field(default_factory=list)
    tasks: list[dict] = field(default_factory=list)
    scenarios: list[dict] = field(default_factory=list)
    users: list[dict] = field(default_factory=lambda: [
        {"username": "admin", "role": "admin"},
        {"username": "tester", "role": "tester"},
        {"username": "developer", "role": "developer"},
    ])
    event_log: list[dict] = field(default_factory=list)
    stream_config: dict = field(default_factory=lambda: {
        # 默认 balanced 档（1280x720@20fps）：高清不降质。卡顿从编码与
        # 播放链路解决，不靠降分辨率；页面上的视频流档位可随时切换。
        "preset": "balanced",
        "width": 1280,
        "height": 720,
        "fps": 20,
        "quality": 74,
        "fov": 86,
    })
    last_frame_time: float = 0.0
    frame_count: int = 0
    encoded_fps: float = 0.0
    fps_window_started: float = field(default_factory=time.time)
    # 编码进行中标志：防止 CARLA 传感器线程里 CPU 编码堆积，丢帧降延迟。
    encoding_in_progress: bool = False
    # 视频流订阅时间戳：MJPEG / H.264 消费者最近一次取帧的时间。
    # camera_callback 只在有人在看时才做 JPEG / H.264 编码，无人观看
    # 时跳过编码，避免每帧双份编码白白烧 CPU（尤其无 QSV 的软编）。
    mjpg_last_pull: float = 0.0
    h264_last_pull: float = 0.0
    # 是否收到过相机帧（不依赖 last_frame 是否存有 JPEG，H.264 模式下也成立）。
    has_frame: bool = False
    # H.264 硬编码推流（PyAV + QSV）。h264_encoder 由 stream 线程持有；
    # h264_packet_queue 缓存 TS 分片（有界），供 /api/camera.h264 消费。
    h264_enabled: bool = False
    h264_lock: threading.Lock = field(default_factory=threading.Lock)
    h264_packet_queue: queue.Queue = field(default_factory=lambda: queue.Queue(maxsize=8))
    h264_encoder: Any | None = None
    # 当前 H.264 编码器（h264_qsv / h264_nvenc / h264_amf / libx264 / "" 未创建），
    # 供状态接口展示，方便确认高清走的是硬编还是软编。
    h264_codec: str = ""
    runtime_cache: dict = field(default_factory=dict)
    runtime_cache_at: float = 0.0
    phase: str = "未启动"
    phase_detail: str = "等待启动 CARLA 后台服务"
    operation: dict | None = None
    operation_queue: list[dict] = field(default_factory=list)
    operation_history: list[dict] = field(default_factory=list)
    ai_loop: dict = field(default_factory=lambda: {
        "enabled": False,
        "protocol": "REST",
        "endpoint": "http://127.0.0.1:9000/infer",
        "hz": 5.0,
        "last_latency_ms": None,
        "last_command": None,
        "last_error": None,
        "last_tick_at": None,
    })
    ai_loop_stop_event: threading.Event = field(default_factory=threading.Event)
    ai_loop_thread: threading.Thread | None = None
    frozen_camera_frame: bytes | None = None
    emergency_stop_active: bool = False
    emergency_stop_reason: str = ""
    # 激光雷达点云缓存（双屏 RViz 视图用）。lidar_callback 在 CARLA 传感器
    # 线程里写入，GET /api/lidar 读取；只缓存最新一帧，下采样到 4000 点。
    lidar_points: list = field(default_factory=list)
    lidar_lock: threading.Lock = field(default_factory=threading.Lock)
    lidar_updated_at: float = 0.0
    lidar_frame: int = 0
    state_lock: threading.RLock = field(default_factory=threading.RLock)
    # 连接生命周期锁：串行化 connect/disconnect，避免 CARLA 崩溃时
    # 多线程（HTTP/重连守护/AI闭环）并发读写 state.client/state.world 竞态。
    connection_lock: threading.Lock = field(default_factory=threading.Lock)


state = CarlaState()
carla_queue: queue.Queue[tuple[dict, Callable[[], dict]]] = queue.Queue()


def get_ego_vehicle():
    return state.ego


def set_ego_vehicle(actor):
    state.ego = actor


def append_runtime_actor(actor):
    state.actors.append(actor)


def set_autopilot_enabled(enabled: bool):
    state.autopilot_enabled = enabled


def get_autopilot_enabled():
    return state.autopilot_enabled


def set_last_error(message: str | None):
    state.last_error = message


def get_last_frame():
    # MJPEG 消费者在取帧：记下时间，供 camera_callback 判断是否需要 JPEG 编码。
    state.mjpg_last_pull = time.time()
    with state.frame_lock:
        return state.last_frame


def get_h264_chunk() -> bytes | None:
    """从 H.264 队列取一个 TS 分片，供 /api/camera.h264 消费。"""
    # H.264 消费者在取帧：记下时间，供 camera_callback 判断是否需要 H.264 编码。
    state.h264_last_pull = time.time()
    if not state.h264_enabled or state.h264_encoder is None:
        return None
    try:
        return state.h264_packet_queue.get(timeout=0.5)
    except queue.Empty:
        return None


def lidar_callback(data):
    """CARLA 激光雷达回调：缓存最新一帧点云（自车局部坐标，右手系）。

    只做轻量工作：解析原始字节 + 等间隔下采样到 4000 点。
    回调运行在 CARLA 传感器线程里，绝不能抛异常、不能做重型计算，
    否则会拖慢传感器回调甚至丢帧。

    坐标系约定：CARLA 用的是 UE 坐标系 x 前向、**y 右向**、z 向上，激光雷达点云
    位于 sensor 局部坐标系，方向与车辆坐标系一致。这一点用俯视相机做过实测校验：
    把点云按 `y > 0 → 车身右侧` 叠到自车正上方 45m 的俯视相机画面里，点正好落在
    右侧树冠上，所以 y 本身就是「右向」，**不能取负**。

    前端 three.js 是右手系（x 前、y 右、z 上），其俯视相机沿 +x 看时屏幕右对应 -y，
    因此在渲染层用 `worldGroup.scale.y = -1` 统一做一次镜像。数据层保持 CARLA 原始
    语义，与 /api/lidar/road 的道路几何、/api/legacy/status 的 actor 位置一致。
    """
    try:
        raw = getattr(data, "raw_data", None)
        if raw is None:
            raw = getattr(data, "data", None)
        if raw is None:
            return
        # CARLA 的 raw_data 在 Python 3.12 下是 memoryview（字节视图），
        # 必须按字节解析成 float32 数组，不能逐元素 float()——
        # 否则会把单个字节（0~255）当成坐标，点云全部变成乱码整数。
        if isinstance(raw, (bytes, bytearray, memoryview)):
            floats = array.array("f")
            floats.frombytes(bytes(raw))
            if sys.byteorder == "big":
                floats.byteswap()
        else:
            floats = array.array("f", [float(v) for v in raw])
        point_count = len(floats) // 4
        if point_count == 0:
            return
        # 下采样目标 20000 点：128通道 lidar 每帧约 1.5万点，道路/建筑/车辆形态清晰。
        step = max(1, point_count // 20000)
        points = []
        for index in range(0, point_count, step):
            base = index * 4
            points.append([
                round(float(floats[base]), 2),
                round(float(floats[base + 1]), 2),  # y 即右向，保持原值
                round(float(floats[base + 2]), 2),
            ])
        with state.lidar_lock:
            state.lidar_points = points
            state.lidar_updated_at = time.time()
            state.lidar_frame += 1
    except Exception as exc:
        log_backend_exception("lidar_callback", exc)


def configure_stream_value(preset: str):
    presets = {
        "fast": {"preset": "fast", "width": 960, "height": 540, "fps": 15, "quality": 66, "fov": 82},
        "balanced": {"preset": "balanced", "width": 1280, "height": 720, "fps": 20, "quality": 74, "fov": 86},
        "sharp": {"preset": "sharp", "width": 1280, "height": 720, "fps": 20, "quality": 82, "fov": 88},
        "ultra": {"preset": "ultra", "width": 1600, "height": 900, "fps": 24, "quality": 88, "fov": 90},
        "2k": {"preset": "2k", "width": 2560, "height": 1440, "fps": 15, "quality": 90, "fov": 90},
    }
    state.stream_config = presets.get(preset, presets["balanced"])
    state.last_frame_time = 0.0
    state.frame_count = 0
    state.encoded_fps = 0.0
    state.fps_window_started = time.time()
    if state.world is not None:
        submit_carla_operation("stream", "重建相机视频流", lambda: {"ok": spawn_camera(attached=state.ego is not None), "stream": state.stream_config})
    record_event("stream", f"视频流模式已设置为 {state.stream_config['preset']}", state.stream_config)
    save_persistent_state()
    return {"ok": True, "stream": state.stream_config}


def apply_ego_emergency_brake(reason: str):
    """对被测车执行安全刹停，并锁住后续油门指令。

    这是仿真测试平台的安全底线：被测车碰撞到行人、车辆或障碍物后，
    后端立即关闭自动驾驶、油门归零、制动拉满，避免继续顶着目标运动。
    """

    if state.ego is None or carla is None:
        return {"ok": False, "error": "请先生成被测车辆"}
    try:
        if state.autopilot_enabled:
            state.ego.set_autopilot(False)
            state.autopilot_enabled = False
        state.ego.apply_control(carla.VehicleControl(throttle=0.0, steer=0.0, brake=1.0, hand_brake=True))
        state.emergency_stop_active = True
        state.emergency_stop_reason = reason
        state.last_error = reason
        record_event("safety", reason, {"ego": actor_snapshot(state.ego)})
        logger.warning("被测车辆安全刹停：%s", reason)
        return {"ok": True, "reason": reason}
    except Exception as exc:
        log_backend_exception("apply_ego_emergency_brake", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


def ego_collision_callback(event):
    """CARLA 碰撞传感器回调：被测车撞到任何物体都触发安全停车。"""

    try:
        other_actor = getattr(event, "other_actor", None)
        other_type = getattr(other_actor, "type_id", "unknown")
        reason = f"安全停车：被测车辆发生碰撞，目标={other_type}"
        apply_ego_emergency_brake(reason)
    except Exception as exc:
        log_backend_exception("ego_collision_callback", exc)


def attach_ego_collision_sensor():
    """给被测车挂载碰撞传感器。"""

    world = ensure_world()
    if not world or carla is None or state.ego is None:
        return False
    cleanup_actor(state.collision_sensor)
    state.collision_sensor = None
    try:
        blueprint = world.get_blueprint_library().find("sensor.other.collision")
        sensor = world.spawn_actor(blueprint, carla.Transform(), attach_to=state.ego)
        sensor.listen(ego_collision_callback)
        state.collision_sensor = sensor
        state.actors.append(sensor)
        return True
    except Exception as exc:
        log_backend_exception("attach_ego_collision_sensor", exc)
        state.last_error = f"碰撞传感器挂载失败：{exc}"
        return False


def ensure_camera_operation():
    if state.world is not None and state.camera is None:
        submit_carla_operation("camera", "创建相机视频流", lambda: {"ok": spawn_camera(attached=state.ego is not None)})


def configure_sensor_value(item: dict):
    sensor_type = item["sensor_type"]
    state.sensors[sensor_type] = item
    if state.world is not None:
        submit_carla_operation("sensor", f"应用{sensor_type}传感器配置", lambda: apply_sensor_configuration(sensor_type))
    record_event("sensor", f"传感器 {sensor_type} 已配置，故障={item['fault']}", item)
    save_persistent_state()
    return {"ok": True, "sensors": list(state.sensors.values())}


def sensor_blueprint_id(sensor_type: str):
    return {
        "camera": "sensor.camera.rgb",
        "lidar": "sensor.lidar.ray_cast",
        "radar": "sensor.other.radar",
        "gnss": "sensor.other.gnss",
        "imu": "sensor.other.imu",
    }.get(sensor_type)


def configure_sensor_blueprint(blueprint, sensor_type: str, config: dict):
    # 只设置 CARLA 蓝图存在的属性，避免不同版本 CARLA 属性差异导致报错。
    def set_if_exists(name: str, value: Any):
        if blueprint.has_attribute(name):
            blueprint.set_attribute(name, str(value))

    if sensor_type == "camera":
        set_if_exists("image_size_x", int(state.stream_config.get("width", 1280)))
        set_if_exists("image_size_y", int(state.stream_config.get("height", 720)))
        set_if_exists("fov", int(state.stream_config.get("fov", 86)))
        set_if_exists("sensor_tick", 1.0 / max(float(state.stream_config.get("fps", 15)), 1.0))
    elif sensor_type == "lidar":
        set_if_exists("range", config.get("range", 80))
        set_if_exists("channels", config.get("channels", 128))
        set_if_exists("points_per_second", config.get("points_per_second", 560000))
        set_if_exists("rotation_frequency", config.get("fps", 10))
        set_if_exists("noise_stddev", config.get("noise", 0.02))
    elif sensor_type == "radar":
        set_if_exists("horizontal_fov", config.get("horizontal_fov", 35))
        set_if_exists("vertical_fov", config.get("vertical_fov", 20))
        set_if_exists("range", config.get("range", 100))
        set_if_exists("sensor_tick", 1.0 / max(float(config.get("fps", 10)), 1.0))
    elif sensor_type in {"gnss", "imu"}:
        set_if_exists("sensor_tick", 1.0 / max(float(config.get("fps", 20)), 1.0))


def sensor_mount_transform(sensor_type: str):
    if carla is None:
        return None
    if sensor_type == "lidar":
        return carla.Transform(carla.Location(x=0.0, z=2.4))
    if sensor_type == "radar":
        return carla.Transform(carla.Location(x=2.4, z=0.75), carla.Rotation(pitch=0.0))
    if sensor_type == "gnss":
        return carla.Transform(carla.Location(x=0.0, z=2.0))
    if sensor_type == "imu":
        return carla.Transform(carla.Location(x=0.0, z=1.2))
    return carla.Transform(carla.Location(x=1.5, z=1.7), carla.Rotation(pitch=-8.0))


def apply_sensor_configuration(sensor_type: str):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error or "CARLA 世界未连接"}
    config = state.sensors.get(sensor_type)
    if not config:
        return {"ok": False, "error": f"未找到 {sensor_type} 传感器配置"}
    if not config.get("enabled", True):
        cleanup_sensor_actor(sensor_type)
        return {"ok": True, "sensor": config, "message": f"{sensor_type} 已禁用"}
    if sensor_type == "camera":
        ok = spawn_camera(attached=state.ego is not None)
        return {"ok": ok, "sensor": config, "message": "相机流已按配置重建" if ok else state.last_error}
    blueprint_id = sensor_blueprint_id(sensor_type)
    if not blueprint_id:
        return {"ok": False, "error": f"不支持的传感器类型：{sensor_type}"}
    try:
        cleanup_sensor_actor(sensor_type)
        blueprint = world.get_blueprint_library().find(blueprint_id)
        configure_sensor_blueprint(blueprint, sensor_type, config)
        attach_to = state.ego if state.ego is not None else None
        transform = sensor_mount_transform(sensor_type)
        actor = world.spawn_actor(blueprint, transform, attach_to=attach_to) if attach_to else world.spawn_actor(blueprint, transform)
        if sensor_type == "lidar":
            actor.listen(lidar_callback)
        else:
            actor.listen(lambda data: None)
        state.sensor_actors[sensor_type] = actor
        state.actors.append(actor)
        return {"ok": True, "sensor": config, "actor": {"id": actor.id, "type": actor.type_id}}
    except Exception as exc:
        log_backend_exception(f"apply_sensor_configuration({sensor_type})", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc), "sensor": config}


def inject_bsm_value(payload: dict):
    payload["timestamp"] = payload["timestamp"] or time.time()
    payload["id"] = f"bsm-{now_ms()}-{len(state.bsm_events) + 1}"
    with state.state_lock:
        state.bsm_events.insert(0, payload)
        state.bsm_events[:] = state.bsm_events[:200]
    record_event("bsm", f"已为 {payload['target']} 注入 BSM，速度={payload['speed']} x={payload['x']} y={payload['y']}", payload)
    save_persistent_state()
    return {"ok": True, "bsm": payload, "events": state.event_log[:20]}


def upsert_ai_endpoint_value(item: dict):
    item["id"] = f"ai-{item['protocol'].lower()}-{abs(hash(item['endpoint'])) % 100000}"
    with state.state_lock:
        existing = next((idx for idx, row in enumerate(state.ai_endpoints) if row["id"] == item["id"]), None)
        if existing is None:
            state.ai_endpoints.append(item)
        else:
            state.ai_endpoints[existing] = item
    record_event("ai", f"AI 接口 {item['name']} 已配置，协议={item['protocol']}", item)
    save_persistent_state()
    return {"ok": True, "ai_endpoints": state.ai_endpoints}


def build_ai_loop_payload():
    return {
        "timestamp": time.time(),
        "ego": actor_snapshot(state.ego),
        "map": state.last_map,
        "autopilot_enabled": state.autopilot_enabled,
        "sensors": list(state.sensors.values()),
        "bsm_events": state.bsm_events[:10],
        "stream": {
            **state.stream_config,
            "encoded_fps": round(state.encoded_fps, 1),
        },
    }


def request_ai_control_command(endpoint: str, payload: dict):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=1.5) as response:
        body = response.read().decode("utf-8")
    result = json.loads(body) if body else {}
    control = result.get("control", result)
    return {
        "throttle": float(control.get("throttle", 0.0)),
        "steer": float(control.get("steer", 0.0)),
        "brake": float(control.get("brake", 0.0)),
        "reverse": bool(control.get("reverse", False)),
        "hand_brake": bool(control.get("hand_brake", False)),
    }


def apply_ai_control_command(command: dict):
    if state.ego is None or carla is None:
        return {"ok": False, "error": "请先生成被测车辆"}
    if state.emergency_stop_active:
        apply_ego_emergency_brake(state.emergency_stop_reason or "安全停车已触发")
        return {"ok": False, "error": state.emergency_stop_reason or "安全停车已触发，请重置场景后继续"}
    result = ego_vehicle_control_service.apply_manual_ego_vehicle_control(
        ManualEgoVehicleControlCommand(
            throttle=max(0.0, min(command.get("throttle", 0.0), 1.0)),
            steer=max(-1.0, min(command.get("steer", 0.0), 1.0)),
            brake=max(0.0, min(command.get("brake", 0.0), 1.0)),
            reverse=bool(command.get("reverse", False)),
            hand_brake=bool(command.get("hand_brake", False)),
        ),
        carla,
    )
    return {"ok": result.ok, "error": result.error}


def ai_closed_loop_worker():
    while not state.ai_loop_stop_event.is_set():
        started_at = time.time()
        try:
            if state.ego is None:
                state.ai_loop["last_error"] = "AI 闭环等待被测车辆生成"
            elif str(state.ai_loop.get("protocol", "REST")).upper() != "REST":
                state.ai_loop["last_error"] = "当前闭环执行先支持 REST，TCP/UDP/ROS 已保留配置入口"
            else:
                command = request_ai_control_command(state.ai_loop["endpoint"], build_ai_loop_payload())
                result = apply_ai_control_command(command)
                latency_ms = round((time.time() - started_at) * 1000, 2)
                state.ai_loop.update({
                    "last_latency_ms": latency_ms,
                    "last_command": command,
                    "last_error": None if result.get("ok") else result.get("error"),
                    "last_tick_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                })
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            logger.exception("AI 闭环调用失败")
            state.ai_loop["last_error"] = str(exc)
            state.last_error = f"AI 闭环调用失败：{exc}"
        except Exception as exc:
            log_backend_exception("ai_closed_loop_worker", exc)
            state.ai_loop["last_error"] = str(exc)
            state.last_error = f"AI 闭环执行失败：{exc}"
        # 按绝对周期限频：下一 tick 时刻 = 本次开始时刻 + interval。
        # 若本次调用已超时（elapsed >= interval），立即进入下一轮，而不是
        # 用 max(0.05, 负数) 导致 50ms 疯狂调用打爆 AI 服务。
        interval = 1.0 / max(float(state.ai_loop.get("hz", 5.0)), 1.0)
        elapsed = time.time() - started_at
        wait_seconds = interval - elapsed
        if wait_seconds > 0:
            state.ai_loop_stop_event.wait(wait_seconds)
    state.ai_loop["enabled"] = False


def start_ai_closed_loop(command: AiClosedLoopRequest):
    state.ai_loop.update({
        "enabled": True,
        "protocol": command.protocol,
        "endpoint": command.endpoint,
        "hz": command.hz,
        "last_error": None,
    })
    state.ai_loop_stop_event.clear()
    if state.ai_loop_thread is None or not state.ai_loop_thread.is_alive():
        state.ai_loop_thread = threading.Thread(target=ai_closed_loop_worker, daemon=True, name="aistar-ai-loop")
        state.ai_loop_thread.start()
    record_event("ai", f"AI 闭环已启动：{command.protocol} {command.endpoint}，频率={command.hz}Hz", dict(state.ai_loop))
    return {"ok": True, "ai_loop": state.ai_loop}


def stop_ai_closed_loop():
    state.ai_loop_stop_event.set()
    state.ai_loop["enabled"] = False
    record_event("ai", "AI 闭环已停止", dict(state.ai_loop))
    return {"ok": True, "ai_loop": state.ai_loop}


def create_task_value(item: dict):
    item["id"] = f"task-{now_ms()}-{len(state.tasks) + 1}"
    item["status"] = "created"
    item["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    item["result"] = {
        "runs": item["batch_count"],
        "bsm_events": len(state.bsm_events),
        "camera_stream": state.last_frame is not None,
        "ai_endpoints": len([row for row in state.ai_endpoints if row.get("enabled")]),
    }
    with state.state_lock:
        state.tasks.insert(0, item)
        state.tasks[:] = state.tasks[:100]
    record_event("task", f"已创建测试任务 {item['name']}，批次数={item['batch_count']}", item)
    save_persistent_state()
    return {"ok": True, "task": item, "tasks": state.tasks[:20]}


def save_scenario_value(item: dict):
    item["id"] = f"scenario-{now_ms()}-{len(state.scenarios) + 1}"
    with state.state_lock:
        state.scenarios.insert(0, item)
        state.scenarios[:] = state.scenarios[:100]
    record_event("scenario", f"场景模板已保存：{item['name']}", item)
    save_persistent_state()
    return {"ok": True, "scenario": item, "scenarios": state.scenarios}


def add_user_value(item: dict):
    with state.state_lock:
        state.users = [row for row in state.users if row["username"] != item["username"]]
        state.users.append(item)
    record_event("user", f"用户 {item['username']} 角色={item['role']} 已配置", item)
    save_persistent_state()
    return {"ok": True, "users": state.users}


def set_weather_value(preset: str):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error}
    presets = {
        "ClearNoon": carla.WeatherParameters.ClearNoon,
        "CloudyNoon": carla.WeatherParameters.CloudyNoon,
        "WetNoon": carla.WeatherParameters.WetNoon,
        "HardRainNoon": carla.WeatherParameters.HardRainNoon,
        "ClearSunset": carla.WeatherParameters.ClearSunset,
        "SoftRainSunset": carla.WeatherParameters.SoftRainSunset,
    }
    world.set_weather(presets.get(preset, carla.WeatherParameters.ClearNoon))
    return {"ok": True, "preset": preset}


def reset_world_value():
    world = ensure_world()
    if not world:
        return {"ok": False, "error": state.last_error}
    cleanup_all()
    spawn_camera(attached=False)
    return {"ok": True}


def submit_map_load_value(town: str):
    return submit_carla_operation("map", f"切换地图 {town}", lambda: load_map_sync(LegacyLoadMapRequest(town=town)))


def report_json_value():
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": status_snapshot(False),
        "platform": platform_snapshot(),
    }


def submit_parameterized_scenario(command: ParameterizedScenarioRequest):
    return submit_carla_operation(
        "scenario",
        f"生成参数化场景：{command.name}",
        lambda: run_parameterized_scenario(command),
    )


def submit_single_scenario_entity(command: ScenarioEntityPlacementRequest):
    return submit_carla_operation(
        "scenario-entity",
        f"生成真实场景实体：{command.label or command.entity_type}",
        lambda: run_single_scenario_entity(command),
    )


def submit_remove_scenario_actor(actor_id: int):
    return submit_carla_operation(
        "scenario-entity-delete",
        f"删除真实场景实体：actor={actor_id}",
        lambda: remove_scenario_actor_by_id(actor_id),
    )


ego_vehicle_control_service = EgoVehicleControlService(
    get_traffic_manager=lambda: get_traffic_manager(),
    get_traffic_manager_port=lambda: state.traffic_manager_port,
    get_ego_vehicle=get_ego_vehicle,
    set_autopilot_state=set_autopilot_enabled,
    get_autopilot_state=get_autopilot_enabled,
    get_emergency_stop=lambda: {"active": state.emergency_stop_active, "reason": state.emergency_stop_reason},
)
task_app_service = TaskAppService()
app = FastAPI(title="AI-STAR CARLA Web Console", version="0.2.0")


@app.on_event("startup")
def startup_auto_start_carla():
    auto_start_carla_after_backend_start()
    # 启动 CARLA 断线自动重连守护线程（此时所有函数已定义）。
    threading.Thread(target=carla_reconnect_guard_loop, name="carla-reconnect-guard", daemon=True).start()


ego_vehicle_controller.configure_dependencies(EgoVehicleControllerDependencies(
    ego_vehicle_control_service=ego_vehicle_control_service,
    get_carla_module=lambda: carla,
    get_ego_vehicle=get_ego_vehicle,
    is_ego_vehicle_autopilot_enabled=get_autopilot_enabled,
    get_traffic_manager_port=lambda: state.traffic_manager_port,
    set_last_error=set_last_error,
    build_actor_snapshot=lambda actor: actor_snapshot(actor),
))
app.include_router(ego_vehicle_controller.router)
task_controller.configure_dependencies(TaskControllerDependencies(
    task_service=task_app_service,
    ensure_world=lambda: ensure_world(),
    get_carla_module=lambda: carla,
    get_ego_vehicle=get_ego_vehicle,
    set_ego_vehicle=set_ego_vehicle,
    append_actor=append_runtime_actor,
    cleanup_actor=lambda actor: cleanup_actor(actor),
    cleanup_scenario_actors=lambda: cleanup_scenario_actors(),
    attach_ego_collision_sensor=attach_ego_collision_sensor,
    get_traffic_manager=lambda: get_traffic_manager(),
    get_traffic_manager_port=lambda: state.traffic_manager_port,
    set_autopilot_enabled=set_autopilot_enabled,
    spawn_camera=lambda attached: spawn_camera(attached=attached),
    build_actor_snapshot=lambda actor: actor_snapshot(actor),
    road_waypoint_ahead=lambda base_transform, distance: road_waypoint_ahead(base_transform, distance),
    shifted_transform=lambda transform, forward_offset=0.0, right_offset=0.0, z_offset=0.2: shifted_transform(transform, forward_offset, right_offset, z_offset),
    find_blueprint=lambda library, patterns: find_blueprint(library, patterns),
    spawn_actor_safe=lambda world, blueprint, transform, label, spawned: spawn_actor_safe(world, blueprint, transform, label, spawned),
    record_event=lambda kind, message, payload=None: record_event(kind, message, payload),
    set_last_error=set_last_error,
    get_last_error=lambda: state.last_error,
))
app.include_router(task_controller.router)
runtime_controller.configure_dependencies(RuntimeControllerDependencies(
    status_snapshot=lambda: status_snapshot(False),
    status_full_snapshot=lambda: status_snapshot(True),
    runtime_status=lambda: runtime_status(),
    start_runtime=lambda: start_carla_runtime(),
    stop_runtime=lambda: stop_carla_runtime(),
    restart_runtime=lambda: restart_carla_runtime(),
    submit_connect=lambda: submit_carla_operation("connect", "连接 CARLA 世界并创建摄像机", lambda: connect_sync(timeout=30)),
))
app.include_router(runtime_controller.router)
map_controller.configure_dependencies(MapControllerDependencies(
    ensure_world=lambda: ensure_world(),
    get_client=lambda: state.client,
    get_carla_module=lambda: carla,
    get_last_error=lambda: state.last_error,
    submit_map_load=submit_map_load_value,
    set_weather=set_weather_value,
    reset_world=reset_world_value,
))
app.include_router(map_controller.router)
peripheral_controller.configure_dependencies(PeripheralControllerDependencies(
    configure_stream=configure_stream_value,
    configure_sensor=configure_sensor_value,
    ensure_camera_operation=ensure_camera_operation,
    get_last_frame=get_last_frame,
    get_h264_chunk=get_h264_chunk,
))
app.include_router(peripheral_controller.router)
platform_controller.configure_dependencies(PlatformControllerDependencies(
    inject_bsm=inject_bsm_value,
    upsert_ai_endpoint=upsert_ai_endpoint_value,
    create_task=create_task_value,
    save_scenario=save_scenario_value,
    add_user=add_user_value,
))
app.include_router(platform_controller.router)
result_controller.configure_dependencies(ResultControllerDependencies(
    report_json=report_json_value,
    get_event_log=lambda: state.event_log,
))
app.include_router(result_controller.router)
realtime_gateway.configure_dependencies(RealtimeGatewayDependencies(
    realtime_status_snapshot=lambda: realtime_status_snapshot(),
    apply_vehicle_control_payload=lambda payload: apply_vehicle_control_payload(payload),
    set_last_error=set_last_error,
))
app.include_router(realtime_gateway.router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def now_ms():
    return int(time.time() * 1000)


def log_backend_exception(context: str, exc: Exception):
    logger.exception("%s failed: %s", context, exc)


def set_phase(phase: str, detail: str = ""):
    with state.state_lock:
        state.phase = phase
        state.phase_detail = detail


def record_event(kind: str, message: str, payload: dict | None = None):
    item = {
        "id": f"evt-{now_ms()}-{len(state.event_log) + 1}",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "message": message,
        "payload": payload or {},
    }
    # event_log 被多个线程（传感器回调、AI 闭环、HTTP）并发读写，必须加锁。
    with state.state_lock:
        state.event_log.insert(0, item)
        state.event_log[:] = state.event_log[:300]
    save_persistent_state()
    return item


def persistent_payload():
    return {
        "bsm_events": state.bsm_events,
        "ai_endpoints": state.ai_endpoints,
        "sensors": state.sensors,
        "pedestrian_assets": state.pedestrian_assets,
        "entity_model_assets": state.entity_model_assets,
        "tasks": state.tasks,
        "scenarios": state.scenarios,
        "users": state.users,
        "event_log": state.event_log,
        "stream_config": state.stream_config,
    }


def save_persistent_state():
    """原子写持久化状态：先写临时文件再 rename，避免并发写坏 JSON。

    多个线程（CARLA 回调、AI 闭环、HTTP 请求）都可能触发保存，直接
    write_text 会互相覆盖/写半截。用锁串行化 + 临时文件原子替换。
    """
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(persistent_payload(), ensure_ascii=False, indent=2)
        tmp = DATA_FILE.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(DATA_FILE)  # 原子替换
    except Exception as exc:
        # 不静默吞掉：记录到日志，便于排障。
        logger.warning("保存平台状态失败: %s", exc)


def load_persistent_state():
    if not DATA_FILE.exists():
        return
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        state.bsm_events = data.get("bsm_events") or []
        state.ai_endpoints = data.get("ai_endpoints") or []
        state.sensors = data.get("sensors") or {}
        state.pedestrian_assets = data.get("pedestrian_assets") or []
        state.entity_model_assets = data.get("entity_model_assets") or []
        state.tasks = data.get("tasks") or []
        state.scenarios = data.get("scenarios") or []
        state.users = data.get("users") or state.users
        state.event_log = data.get("event_log") or []
        state.stream_config.update(data.get("stream_config") or {})
        if int(state.stream_config.get("width", 0)) > 2560 or int(state.stream_config.get("fps", 0)) > 24:
            state.stream_config.update({"preset": "balanced", "width": 1280, "height": 720, "fps": 20, "quality": 74, "fov": 86})
    except Exception as exc:
        state.last_error = f"读取平台状态失败：{exc}"


def submit_carla_operation(name: str, detail: str, func: Callable[[], dict]):
    op = {
        "id": f"op-{uuid.uuid4().hex[:10]}",
        "name": name,
        "detail": detail,
        "status": "queued",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "started_at": None,
        "finished_at": None,
        "result": None,
    }
    with state.state_lock:
        state.operation_queue.append(op)
        op["queue_position"] = len(state.operation_queue)
        if state.operation is None or state.operation.get("status") not in {"queued", "running"}:
            state.operation = op
    set_phase("后台操作排队", detail)
    carla_queue.put((op, func))
    return {
        "ok": True,
        "accepted": True,
        "message": f"{detail} 已进入后台队列，当前排队 {op['queue_position']} 位",
        "operation": op,
        "queue": operation_queue_snapshot(),
    }


def operation_queue_snapshot():
    with state.state_lock:
        return {
            "current": state.operation,
            "waiting": [dict(item) for item in state.operation_queue if item.get("status") == "queued"],
            "history": [dict(item) for item in state.operation_history[:20]],
            "pending_count": len([item for item in state.operation_queue if item.get("status") == "queued"]),
        }


def carla_worker_loop():
    while True:
        op, func = carla_queue.get()
        try:
            with state.state_lock:
                op["status"] = "running"
                op["queue_position"] = 0
                op["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                state.operation_queue = [item for item in state.operation_queue if item["id"] != op["id"]]
                for index, item in enumerate(state.operation_queue, start=1):
                    item["queue_position"] = index
                state.operation = op
            set_phase("后台操作执行中", op["detail"])
            result = func()
            with state.state_lock:
                op["result"] = result
                op["status"] = "succeeded" if result.get("ok", result.get("connected", False)) else "failed"
                op["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                state.operation = op
                state.operation_history.insert(0, dict(op))
                state.operation_history[:] = state.operation_history[:50]
            if op["status"] == "failed":
                set_phase("操作失败", result.get("error") or result.get("last_error") or op["detail"])
            elif state.operation_queue:
                set_phase("后台操作排队", f"等待执行 {len(state.operation_queue)} 个任务")
            else:
                set_phase("就绪", f"{op['detail']} 已完成")
        except Exception as exc:
            log_backend_exception(f"carla_worker_loop({op.get('name', 'operation')})", exc)
            state.last_error = str(exc)
            with state.state_lock:
                op["result"] = {"ok": False, "error": str(exc)}
                op["status"] = "failed"
                op["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                state.operation = op
                state.operation_history.insert(0, dict(op))
                state.operation_history[:] = state.operation_history[:50]
            set_phase("操作失败", str(exc))
        finally:
            carla_queue.task_done()


def carla_processes():
    if os.name != "nt":
        return []
    command = (
        "Get-Process | Where-Object { $_.ProcessName -like 'CarlaUE4*' } | "
        "Select-Object Id,ProcessName,Path | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        payload = json.loads(result.stdout)
        if isinstance(payload, dict):
            payload = [payload]
        return [
            {
                "pid": item.get("Id"),
                "name": item.get("ProcessName"),
                "path": item.get("Path"),
            }
            for item in payload
        ]
    except Exception:
        return []


def carla_processes_fast():
    if os.name != "nt":
        return []
    try:
        output = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.2,
        ).strip()
        if not output or "INFO:" in output:
            return []
        rows = []
        for line in output.splitlines():
            parts = [item.strip().strip('"') for item in line.split('","')]
            if len(parts) >= 2 and parts[0].lower().startswith("carlaue4"):
                rows.append({"pid": int(parts[1]), "name": parts[0], "path": None})
        return rows
    except Exception:
        return []


def is_rpc_port_open(timeout: float = 0.35):
    try:
        with socket.create_connection((CARLA_HOST, CARLA_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def is_port_open(port: int, timeout: float = 0.15):
    try:
        with socket.create_connection((CARLA_HOST, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_traffic_manager_from_adapter():
    """通过基础设施适配器创建或复用 Traffic Manager。

    现有路由仍调用 `get_traffic_manager()`，这里先把端口绑定细节收口到适配器里。
    """

    if state.client is None:
        return None
    if state.traffic_manager is not None:
        state.last_error = None
        return state.traffic_manager
    try:
        handle = traffic_manager_adapter.get_or_create(state.client)
        state.traffic_manager = handle.manager
        state.traffic_manager_port = handle.port
        state.last_error = None
        record_event("runtime", f"Traffic Manager 已绑定端口 {handle.port}", {"port": handle.port})
        return handle.manager
    except TrafficManagerBindError as exc:
        log_backend_exception("get_traffic_manager", exc)
        state.last_error = str(exc)
        return None


def get_traffic_manager():
    return get_traffic_manager_from_adapter()


def runtime_status(force: bool = False):
    now = time.time()
    if not force and state.runtime_cache and now - state.runtime_cache_at < 10.0:
        return state.runtime_cache
    processes = carla_processes_fast()
    rpc_open = is_rpc_port_open(timeout=0.08)
    payload = {
        "running": bool(processes) or rpc_open,
        "rpc_port_open": rpc_open,
        "host": CARLA_HOST,
        "port": CARLA_PORT,
        "processes": processes,
        "pid": processes[0]["pid"] if processes else None,
        "carla_root": str(CARLA_ROOT),
        "executable": str(CARLA_EXE),
        "args": CARLA_SERVER_ARGS,
        "last_error": state.last_error,
    }
    state.runtime_cache = payload
    state.runtime_cache_at = now
    if payload["rpc_port_open"] and state.world is None and state.phase in {"未启动", "启动中"}:
        set_phase("RPC可用", "CARLA RPC 端口已开放，可连接仿真世界")
    if not payload["running"] and state.phase not in {"未启动", "后台操作排队", "后台操作执行中"}:
        set_phase("未启动", "CARLA 后台服务未运行")
    return payload


def clear_runtime_session():
    state.client = None
    state.world = None
    state.ego = None
    state.camera = None
    state.camera_anchor = None
    state.collision_sensor = None
    state.traffic_manager = None
    state.traffic_manager_port = CARLA_TM_PORT
    traffic_manager_adapter.reset()
    state.autopilot_enabled = False
    state.actors.clear()
    state.scenario_actors.clear()
    state.sensor_actors.clear()
    state.connected_at = None
    state.last_frame_time = 0.0
    state.frame_count = 0
    state.encoded_fps = 0.0
    state.frozen_camera_frame = None
    state.emergency_stop_active = False
    state.emergency_stop_reason = ""
    state.fps_window_started = time.time()
    with state.frame_lock:
        state.last_frame = None
    with state.lidar_lock:
        state.lidar_points = []
        state.lidar_updated_at = 0.0
        state.lidar_frame = 0
    if not is_rpc_port_open(timeout=0.08):
        set_phase("未启动", "CARLA RPC 端口未开放")


def start_carla_runtime():
    current = runtime_status(force=True)
    if current["running"]:
        set_phase("RPC可用", "CARLA 后台服务已经启动")
        return {"ok": True, "message": "CARLA 运行服务已经启动", "runtime": current}
    if not CARLA_EXE.exists():
        state.last_error = f"未找到 CARLA 可执行文件：{CARLA_EXE}"
        return {"ok": False, "error": state.last_error, "runtime": runtime_status(force=True)}
    try:
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
        subprocess.Popen(
            [str(CARLA_EXE), *CARLA_SERVER_ARGS],
            cwd=str(CARLA_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        state.last_error = None
        set_phase("启动中", "CARLA 后台服务正在启动，等待 RPC 端口开放")
        record_event("runtime", "CARLA 后台服务已启动", {"exe": str(CARLA_EXE), "args": CARLA_SERVER_ARGS})
        time.sleep(0.8)
        return {"ok": True, "message": "CARLA 后台服务正在启动", "runtime": runtime_status(force=True)}
    except Exception as exc:
        state.last_error = f"启动 CARLA 失败：{exc}"
        return {"ok": False, "error": state.last_error, "runtime": runtime_status(force=True)}


def stop_carla_runtime():
    processes = carla_processes()
    try:
        cleanup_all()
    except Exception:
        clear_runtime_session()
    if os.name == "nt" and processes:
        command = "Get-Process | Where-Object { $_.ProcessName -like 'CarlaUE4*' } | Stop-Process -Force"
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=12,
        )
        if result.returncode != 0:
            state.last_error = result.stderr.strip() or "Failed to stop CARLA processes"
            return {"ok": False, "error": state.last_error, "runtime": runtime_status(force=True)}
        time.sleep(0.8)
    clear_runtime_session()
    state.last_error = None
    set_phase("未启动", "CARLA 后台服务已停止")
    record_event("runtime", "CARLA 后台服务已停止", {"processes": processes})
    return {"ok": True, "message": "CARLA 后台服务已停止", "runtime": runtime_status(force=True)}


def restart_carla_runtime():
    stopped = stop_carla_runtime()
    if not stopped.get("ok"):
        return stopped
    time.sleep(1.0)
    started = start_carla_runtime()
    started["message"] = "CARLA 后台服务已重启" if started.get("ok") else started.get("message")
    return started


def wait_for_carla_rpc_and_connect(timeout: float = 90.0):
    """等待 CARLA RPC 端口可用后自动连接仿真世界。"""

    started_at = time.time()
    while time.time() - started_at < timeout:
        if is_rpc_port_open(timeout=0.35):
            connect_result = connect_sync(timeout=30)
            return {
                "ok": bool(connect_result.get("connected")),
                "runtime": runtime_status(force=True),
                "connect": connect_result,
            }
        time.sleep(1.0)
    state.last_error = f"CARLA RPC 端口 {CARLA_HOST}:{CARLA_PORT} 在 {int(timeout)} 秒内未开放"
    return {"ok": False, "error": state.last_error, "runtime": runtime_status(force=True)}


def auto_start_carla_after_backend_start():
    """后端启动后自动启动 CARLA。

    通过环境变量 AISTAR_AUTO_START_CARLA=1 开启，默认关闭，避免调试后端时误启动重型仿真进程。
    """

    if not AUTO_START_CARLA:
        logger.info("自动启动 CARLA 未开启；设置 AISTAR_AUTO_START_CARLA=1 可开启")
        return
    submit_carla_operation("runtime", "后端启动后自动启动 CARLA", lambda: start_carla_runtime())
    if AUTO_CONNECT_CARLA:
        submit_carla_operation("connect", "等待 CARLA RPC 并自动连接仿真世界", lambda: wait_for_carla_rpc_and_connect())


def ensure_defaults():
    if not state.sensors:
        state.sensors.update({
            "camera": {"sensor_type": "camera", "enabled": True, "noise": 0.0, "dropout": 0.0, "fault": "none"},
            "lidar": {"sensor_type": "lidar", "enabled": True, "range": 80, "channels": 128, "points_per_second": 560000, "fps": 10, "noise": 0.02, "dropout": 0.0, "fault": "none"},
            "radar": {"sensor_type": "radar", "enabled": False, "noise": 0.02, "dropout": 0.0, "fault": "not_configured"},
            "gnss": {"sensor_type": "gnss", "enabled": True, "noise": 0.01, "dropout": 0.0, "fault": "none"},
            "imu": {"sensor_type": "imu", "enabled": False, "noise": 0.01, "dropout": 0.0, "fault": "not_configured"},
        })
    if not state.ai_endpoints:
        state.ai_endpoints.append({
            "id": "ai-rest-default",
            "name": "REST online inference",
            "mode": "online",
            "protocol": "REST",
            "endpoint": "http://127.0.0.1:9000/infer",
            "enabled": False,
        })
    if not state.scenarios:
        state.scenarios.extend([
            {"id": "scenario-highway-follow", "name": "Highway follow", "map_name": "Town04_Opt", "weather": "ClearNoon", "vehicles": 4, "notes": "Following and braking demo"},
            {"id": "scenario-urban-intersection", "name": "Urban intersection", "map_name": "Town03_Opt", "weather": "CloudyNoon", "vehicles": 6, "notes": "Intersection interaction demo"},
            {"id": "scenario-hard-rain", "name": "Hard rain robustness", "map_name": "Town05_Opt", "weather": "HardRainNoon", "vehicles": 4, "notes": "Adverse weather demo"},
        ])


load_persistent_state()
ensure_defaults()
save_persistent_state()
threading.Thread(target=carla_worker_loop, name="carla-worker", daemon=True).start()


def connect(timeout: float = 8.0):
    global carla
    with state.connection_lock:
        if carla is None:
            carla = load_carla_module()
        if carla is None:
            state.last_error = f"未找到 CARLA Python API。CARLA_ROOT={CARLA_ROOT}"
            set_phase("连接失败", state.last_error)
            return False
        try:
            set_phase("正在连接世界", f"连接 {CARLA_HOST}:{CARLA_PORT}")
            client = carla.Client(CARLA_HOST, CARLA_PORT)
            client.set_timeout(timeout)
            state.client = client
            state.world = client.get_world()
            state.last_map = Path(state.world.get_map().name).stem
            state.last_maps = sorted({Path(item).stem for item in state.client.get_available_maps()})
            state.connected_at = time.time()
            state.last_error = None
            set_phase("相机创建中", "正在创建 CARLA RGB 摄像机")
            ensure_camera()
            # 双屏 RViz 视图需要激光雷达：连接成功后同步创建；失败只记日志，
            # 不影响连接。场景运行后 apply_sensor_configuration 还会按自车
            # 重新挂载一次（run_parameterized_scenario 里已有该循环）。
            try:
                apply_sensor_configuration("lidar")
            except Exception as exc:
                log_backend_exception("connect:apply_sensor_configuration(lidar)", exc)
            with state.frame_lock:
                has_frame = state.has_frame
            set_phase("摄像机流已就绪" if has_frame else "等待摄像机帧", "CARLA 世界已连接")
            return True
        except Exception as exc:
            log_backend_exception("connect", exc)
            state.client = None
            state.world = None
            state.last_error = f"无法连接 CARLA {CARLA_HOST}:{CARLA_PORT}：{exc}"
            set_phase("连接失败", state.last_error)
            return False


def ensure_world(timeout: float = 2.0):
    if state.world is None:
        connect(timeout=timeout)
    return state.world


def _carla_connection_healthy() -> bool:
    """轻量探测 CARLA 连接是否仍存活（不发重请求，避免拖慢主流程）。"""
    if state.world is None or state.client is None:
        return False
    try:
        # 一次便宜的 RPC 调用，失败即认为连接断开。
        state.world.get_settings()
        return True
    except Exception:
        return False


def carla_reconnect_guard_loop():
    """后台守护线程：CARLA 服务器崩溃/重启后自动重连。

    Intel Arc 等非 NVIDIA GPU 上 CARLA 服务器会周期性崩溃，若不自动
    重连，前端会一直卡在「未连接」。本线程每 8 秒探测一次，断开则
    重连，恢复相机与场景，避免人工干预。
    """
    reconnect_cooldown = 0.0
    while True:
        time.sleep(8.0)
        # 用户从未连接过（idle）时不主动连接，交给启动逻辑/手动操作。
        if state.world is None and state.connected_at is None:
            continue
        now = time.time()
        if _carla_connection_healthy():
            continue
        if now < reconnect_cooldown:
            continue
        # CARLA 重启需要 1-3 分钟加载地图，探测到 RPC 端口开放再重连。
        if not is_rpc_port_open(timeout=0.5):
            set_phase("等待 CARLA 重启", "检测到 CARLA 已断开，等待服务重启")
            continue
        logger.info("检测到 CARLA 断开，自动重连中...")
        set_phase("自动重连", "CARLA 服务已恢复，正在重新连接")
        try:
            ok = connect_sync(timeout=30).get("connected", False)
            if ok:
                logger.info("CARLA 自动重连成功")
                # 重连后恢复相机。
                ensure_camera_operation()
        except Exception as exc:
            logger.exception("CARLA 自动重连失败: %s", exc)
        reconnect_cooldown = now + 15.0


def cleanup_actor(actor):
    if actor is not None:
        try:
            actor.destroy()
        except Exception:
            pass


def cleanup_camera():
    cleanup_actor(state.camera)
    cleanup_actor(state.camera_anchor)
    state.camera = None
    state.camera_anchor = None
    state.frozen_camera_frame = None
    state.has_frame = False
    # 关闭旧的 H.264 编码器，避免每次重建相机都泄漏一个 PyAV 编解码上下文。
    if state.h264_encoder is not None:
        try:
            state.h264_encoder.close()
        except Exception:
            pass
        state.h264_encoder = None
    state.h264_enabled = False
    state.h264_codec = ""
    with state.frame_lock:
        state.last_frame = None


def cleanup_sensor_actor(sensor_type: str):
    actor = state.sensor_actors.pop(sensor_type, None)
    cleanup_actor(actor)


def cleanup_sensor_actors():
    for actor in list(state.sensor_actors.values()):
        cleanup_actor(actor)
    state.sensor_actors.clear()


def camera_fault_config():
    return state.sensors.get("camera") or {}


class H264StreamEncoder:
    """H.264 硬件编码 + MPEG-TS 封装，用于高清流畅推流。

    相比原来的 MJPEG（每帧独立 JPEG），H.264 帧间压缩能把带宽降一个
    数量级，配合浏览器 <video> 标签硬解，2K 也能流畅。编码器按顺序
    自动探测：Intel QSV → NVIDIA NVENC → AMD AMF，三个硬件编码都
    不可用才回退 libx264 软编——高清下软编是卡顿主因，必须优先硬编。
    """

    def __init__(self, width: int, height: int, fps: int, bitrate: int = 4_000_000):
        self.width = width
        self.height = height
        self.fps = fps
        self.bitrate = bitrate
        self._encoder = None
        self._stream = None
        self._buf = None
        self._container = None
        self._pts = 0
        self._pix_fmt = "nv12"
        # 实际选中的编码器名（_open 探测后填入）。
        self.codec_name = ""

    def _open(self):
        if self._encoder is not None:
            return
        # 按顺序试硬件编码：创建 + 打开都成功才算可用。只测 create 不够，
        # 有的机器上 create 能成功但 open 会失败（例如 FFmpeg 编了 QSV
        # 但本机无 Intel GPU），那时必须继续往下试，不能直接判死刑。
        # 全部失败才用 libx264 软编。
        pix_fmt_for = lambda name: "nv12" if name in ("h264_qsv", "h264_nvenc") else "yuv420p"
        enc = None
        for candidate in ("h264_qsv", "h264_nvenc", "h264_amf", "libx264"):
            try:
                trial = av.CodecContext.create(candidate, "w")
                trial.width = self.width
                trial.height = self.height
                trial.pix_fmt = pix_fmt_for(candidate)
                trial.bit_rate = self.bitrate
                trial.framerate = self.fps
                trial.gop_size = self.fps  # 每秒一个关键帧，便于快速起播/断线恢复
                if candidate == "libx264":
                    # 软编用最低延迟配置：去掉 B 帧与前瞻，首帧立刻出包，
                    # 否则前几帧 encode() 都返回空，直播起播慢且延迟大。
                    trial.options = {"preset": "ultrafast", "tune": "zerolatency"}
                trial.open()
                enc = trial
                self.codec_name = candidate
                break
            except Exception:
                continue
        if enc is None:
            raise RuntimeError("无可用的 H.264 编码器")
        self._pix_fmt = pix_fmt_for(self.codec_name)
        self._buf = io.BytesIO()
        self._container = av.open(self._buf, mode="w", format="mpegts")
        stream = self._container.add_stream(self.codec_name, rate=self.fps)
        stream.width = self.width
        stream.height = self.height
        stream.pix_fmt = self._pix_fmt
        stream.bit_rate = self.bitrate
        self._encoder = enc
        self._stream = stream

    def encode(self, image) -> bytes | None:
        """编码一帧 CARLA 相机图像，返回一个 TS 分片。"""
        if av is None:
            return None
        try:
            self._open()
        except Exception:
            return None
        try:
            raw = bytes(image.raw_data)
            frame = av.VideoFrame(self.width, self.height, "bgra")
            frame.planes[0].update(raw)
            frame = frame.reformat(width=self.width, height=self.height,
                                   format=self._pix_fmt)
            frame.pts = self._pts
            self._pts += 1
            packets = self._encoder.encode(frame)
            if not packets:
                return None
            for packet in packets:
                packet.stream = self._stream
                self._container.mux(packet)
            # 取出本次编码产生的 TS 字节，并复位缓冲区。
            self._buf.seek(0)
            data = self._buf.read()
            self._buf.seek(0)
            self._buf.truncate(0)
            return data if data else None
        except Exception:
            return None

    def close(self):
        try:
            if self._container is not None:
                self._container.close()
        except Exception:
            pass
        self._container = None
        self._encoder = None
        self.codec_name = ""


def camera_callback(image):
    try:
        now = time.time()
        min_interval = 1.0 / max(float(state.stream_config.get("fps", 15)), 1.0)
        if now - state.last_frame_time < min_interval:
            return
        state.last_frame_time = now

        # 编码节流：如果上一帧编码还没完成（CPU 编码慢于目标帧率），
        # 直接丢弃当前帧，避免在 CARLA 传感器回调线程里堆积编码任务，
        # 否则会导致画面延迟越来越大、整体界面卡顿。
        if state.encoding_in_progress:
            return
        state.encoding_in_progress = True
        try:
            config = camera_fault_config()
            dropout = max(0.0, min(float(config.get("dropout", 0.0) or 0.0), 0.95))
            fault = str(config.get("fault", "none") or "none").lower()
            if dropout > 0 and random.random() < dropout:
                return
            # 按需编码：没人看 MJPEG 就不做 JPEG 编码，没人看 H.264 就不做
            # H.264 编码；两者都没人看时直接跳过（只记一帧到达）。
            # 故障注入（黑屏/冻结/噪声）时仍走 JPEG 路径，保证故障画面正确。
            jpeg_needed = (now - state.mjpg_last_pull < 3.0) or fault != "none"
            h264_needed = bool(state.h264_enabled and _HAS_AV and (now - state.h264_last_pull < 3.0))
            state.has_frame = True
            if not jpeg_needed and not h264_needed:
                return
            if jpeg_needed:
                if fault in {"offline", "失灵", "断开", "black", "黑屏", "遮挡"}:
                    frame = Image.new("RGB", (image.width, image.height), (2, 4, 6))
                elif fault in {"freeze", "冻结"} and state.frozen_camera_frame is not None:
                    with state.frame_lock:
                        state.last_frame = state.frozen_camera_frame
                    return
                else:
                    # CARLA RGB 相机 raw_data 是 BGRA 排列，直接一步转成 RGB，
                    # 省掉原来 frombytes("RGBA") + convert("RGB") 的二次拷贝。
                    raw = bytes(image.raw_data)
                    frame = Image.frombytes("RGB", (image.width, image.height), raw, "raw", "BGRX")
                    if fault in {"noise", "噪声"}:
                        # 用轻量像素扰动表达相机噪声，避免引入高开销图像处理库。
                        frame = frame.effect_spread(max(1, int(float(config.get("noise", 0.05) or 0.05) * 12)))

                out = io.BytesIO()
                frame.save(
                    out,
                    format="JPEG",
                    quality=int(state.stream_config.get("quality", 82)),
                    subsampling=2,
                    optimize=False,
                )
                encoded = out.getvalue()
                if fault in {"freeze", "冻结"}:
                    state.frozen_camera_frame = encoded
                with state.frame_lock:
                    state.last_frame = encoded
            # H.264 推流：只在有人看 /api/camera.h264 时编码；QSV 硬编码开销极小
            # （~3ms），无 QSV 时 libx264 软编很贵，更不能无人观看还每帧编码。
            # 分片入有界队列，无消费者时队列满会自动丢旧帧，不会内存泄漏。
            if h264_needed:
                try:
                    ts_chunk = state.h264_encoder.encode(image)
                    if ts_chunk:
                        try:
                            state.h264_packet_queue.put_nowait(ts_chunk)
                        except queue.Full:
                            # 消费者跟不上（或无人订阅）时丢旧帧，避免堆积。
                            try:
                                state.h264_packet_queue.get_nowait()
                                state.h264_packet_queue.put_nowait(ts_chunk)
                            except (queue.Empty, queue.Full):
                                pass
                except Exception:
                    pass
            if state.phase in {"等待摄像机帧", "相机创建中", "后台操作执行中"}:
                set_phase("摄像机流已就绪", "CARLA 摄像机图像正在推送")
            state.frame_count += 1
            if now - state.fps_window_started >= 1.0:
                state.encoded_fps = state.frame_count / (now - state.fps_window_started)
                state.frame_count = 0
                state.fps_window_started = now
        finally:
            state.encoding_in_progress = False
    except Exception as exc:
        state.last_error = f"Camera frame error: {exc}"


def spectator_transform():
    if carla is None:
        return None
    return carla.Transform(
        carla.Location(x=-46.0, y=18.0, z=28.0),
        carla.Rotation(pitch=-32.0, yaw=-28.0, roll=0.0),
    )


def ego_follow_camera_transform():
    if carla is None:
        return None
    # 第三人称跟车视角：相机位于被测车后上方，既能看到车身，也能看到车头前方道路。
    return carla.Transform(
        carla.Location(x=-6.5, y=0.0, z=2.8),
        carla.Rotation(pitch=-14.0, yaw=0.0, roll=0.0),
    )


def spawn_camera(attached: bool = False):
    world = ensure_world()
    if not world or carla is None:
        return False
    cleanup_camera()
    blueprint = world.get_blueprint_library().find("sensor.camera.rgb")
    blueprint.set_attribute("image_size_x", str(int(state.stream_config.get("width", 960))))
    blueprint.set_attribute("image_size_y", str(int(state.stream_config.get("height", 540))))
    blueprint.set_attribute("fov", str(int(state.stream_config.get("fov", 86))))
    blueprint.set_attribute("sensor_tick", str(1.0 / max(float(state.stream_config.get("fps", 15)), 1.0)))
    try:
        if attached and state.ego is not None:
            transform = ego_follow_camera_transform()
            state.camera = world.spawn_actor(blueprint, transform, attach_to=state.ego)
        else:
            transform = spectator_transform()
            state.camera_anchor = world.spawn_actor(world.get_blueprint_library().find("sensor.other.gnss"), transform)
            state.camera = world.spawn_actor(blueprint, carla.Transform(), attach_to=state.camera_anchor)
            state.actors.append(state.camera_anchor)
        state.camera.listen(camera_callback)
        state.actors.append(state.camera)
        # 初始化 H.264 硬编码器（分辨率与相机一致）。
        # 码率随分辨率缩放：720p 约 4.6Mbps，2K 约 14Mbps，固定 4Mbps 在高清下会糊。
        if _HAS_AV:
            try:
                sw = int(state.stream_config.get("width", 1280))
                sh = int(state.stream_config.get("height", 720))
                sfps = max(1, int(state.stream_config.get("fps", 20)))
                bitrate = max(4_000_000, min(20_000_000, int(sw * sh * sfps * 0.25)))
                state.h264_encoder = H264StreamEncoder(
                    width=sw,
                    height=sh,
                    fps=sfps,
                    bitrate=bitrate,
                )
                # 立即打开编码器做硬件探测，失败当场回退，编码器名写入状态供页面展示。
                state.h264_encoder._open()
                state.h264_codec = state.h264_encoder.codec_name
                state.h264_enabled = True
                logger.info("H.264 编码器：%s，%dx%d@%dfps，码率 %d bps", state.h264_codec, sw, sh, sfps, bitrate)
            except Exception as exc:
                state.h264_encoder = None
                state.h264_codec = ""
                state.h264_enabled = False
                logger.warning("H.264 编码器初始化失败，将只有 MJPEG 可用：%s", exc)
        set_phase("等待摄像机帧", "摄像机已创建，等待第一帧图像")
        return True
    except Exception as exc:
        state.last_error = f"相机生成失败：{exc}"
        return False


def ensure_camera():
    if state.world is None or carla is None:
        return False
    if state.camera is None:
        return spawn_camera(attached=state.ego is not None)
    return True


def road_waypoint_ahead(base_transform, distance: float):
    world = ensure_world()
    if not world:
        return None
    try:
        waypoint = world.get_map().get_waypoint(base_transform.location, project_to_road=True)
        options = waypoint.next(distance)
        return options[0] if options else waypoint
    except Exception as exc:
        state.last_error = f"计算前方道路点失败：{exc}"
        return None


def shifted_transform(transform, forward_offset: float = 0.0, right_offset: float = 0.0, z_offset: float = 0.2):
    forward = transform.get_forward_vector()
    right = transform.get_right_vector()
    location = transform.location + forward * forward_offset + right * right_offset
    location.z += z_offset
    return carla.Transform(location, transform.rotation)


def road_transform_with_ego_lateral_offset(waypoint_transform, ego_transform, right_offset: float = 0.0, z_offset: float = 0.2):
    """按被测车自身左右方向修正道路生成点。

    Web 页面里的“左/右”来自被测车后方相机视角。使用道路 waypoint 的右方向时，
    在弯道、路口或广场类地图里可能出现左右反直觉，所以这里统一按被测车自身坐标解释横向偏移。
    """

    ego_right = ego_transform.get_right_vector()
    location = waypoint_transform.location + ego_right * right_offset
    location.z += z_offset
    return carla.Transform(location, waypoint_transform.rotation)


def find_blueprint(library, patterns: list[str]):
    for pattern in patterns:
        matches = list(library.filter(pattern))
        if matches:
            return matches[0]
    return None


def default_blueprint_patterns_for_entity(entity_type: str, blueprint_filter: str = ""):
    if blueprint_filter:
        return [blueprint_filter]
    return {
        "ego": ["vehicle.tesla.model3", "vehicle.*"],
        "vehicle": ["vehicle.audi.a2", "vehicle.lincoln.mkz_2017", "vehicle.*"],
        "npc_vehicle": ["vehicle.audi.a2", "vehicle.lincoln.mkz_2017", "vehicle.*"],
        "pedestrian": ["walker.pedestrian.0007", "walker.pedestrian.*"],
        "obstacle": ["static.prop.constructioncone", "static.prop.trafficcone*", "static.prop.streetbarrier", "static.prop.warningconstruction", "static.prop.warningaccident", "static.prop.*barrier*"],
        "traffic_sign": ["traffic.stop", "traffic.yield", "traffic.speed_limit.*", "static.prop.stopsign", "static.prop.speedlimit*", "static.prop.trafficwarning", "static.prop.*sign*"],
        "traffic_light": ["traffic.traffic_light*", "static.prop.trafficlight*", "static.prop.streetlight", "static.prop.trafficwarning", "static.prop.*light*"],
    }.get(entity_type, ["static.prop.*"])


def apply_friction_to_world(friction: float):
    # CARLA 的摩擦更严谨做法是 OpenDRIVE/材质或轮胎模型；这里先保存为事件，供测试报告和 AI 输入使用。
    state.runtime_cache["road_friction"] = round(float(friction), 2)
    record_event("environment", f"道路附着系数已设置为 {state.runtime_cache['road_friction']}", {"friction": state.runtime_cache["road_friction"]})


def spawn_actor_safe(world, blueprint, transform, label: str, spawned: list[dict]):
    if blueprint is None:
        spawned.append({"label": label, "ok": False, "reason": "未找到蓝图"})
        return None
    offsets = [
        (0.0, 0.0),
        (2.0, 0.0),
        (-2.0, 0.0),
        (4.0, 0.0),
        (-4.0, 0.0),
        (0.0, 0.8),
        (0.0, -0.8),
        (2.0, 0.8),
        (2.0, -0.8),
    ]
    last_reason = "生成点被占用"
    for forward_offset, right_offset in offsets:
        try:
            candidate_transform = shifted_transform(transform, forward_offset=forward_offset, right_offset=right_offset, z_offset=0.0)
            actor = world.try_spawn_actor(blueprint, candidate_transform)
            if actor is None:
                continue
            state.actors.append(actor)
            state.scenario_actors.append(actor)
            spawned.append({"label": label, "ok": True, "id": actor.id, "type": actor.type_id})
            logger.info("真实场景实体已生成：label=%s id=%s type=%s", label, actor.id, actor.type_id)
            return actor
        except Exception as exc:
            last_reason = str(exc)
            logger.warning("实体生成失败：%s，原因：%s", label, exc)
    spawned.append({"label": label, "ok": False, "type": getattr(blueprint, "id", ""), "reason": last_reason})
    return None


def spawn_parameterized_entity(world, library, ego_transform, entity: ScenarioEntityPlacementRequest, spawned: list[dict]):
    patterns = default_blueprint_patterns_for_entity(entity.entity_type, entity.blueprint_filter)
    blueprint = find_blueprint(library, patterns)
    for index in range(entity.count):
        distance = entity.distance_ahead + index * entity.spacing
        waypoint = road_waypoint_ahead(ego_transform, distance)
        if not waypoint:
            spawned.append({"label": entity.label or entity.entity_type, "ok": False, "reason": f"前方 {distance}m 未找到道路点"})
            continue
        transform = road_transform_with_ego_lateral_offset(waypoint.transform, ego_transform, right_offset=entity.lateral_offset, z_offset=entity.z_offset)
        transform.rotation.yaw = waypoint.transform.rotation.yaw + entity.yaw_offset
        label = entity.label or f"{entity.entity_type} 前方{distance:g}m"
        if entity.count > 1:
            label = f"{label} #{index + 1}"
        actor = spawn_actor_safe(world, blueprint, transform, label, spawned)
        if actor and entity.entity_type in {"vehicle", "npc_vehicle"} and entity.behavior == "autopilot":
            try:
                traffic_manager = get_traffic_manager()
                if traffic_manager is not None:
                    actor.set_autopilot(True, state.traffic_manager_port)
            except Exception as exc:
                logger.warning("NPC车辆自动驾驶设置失败：%s", exc)


def run_parameterized_scenario(command: ParameterizedScenarioRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error or "CARLA 世界未连接"}
    try:
        if command.map_name and command.map_name != state.last_map:
            load_result = load_map_sync(LegacyLoadMapRequest(town=command.map_name))
            if not load_result.get("ok"):
                return load_result
            world = ensure_world()
        set_weather_value(command.weather)
        apply_friction_to_world(command.friction)
        cleanup_scenario_actors()
        cleanup_actor(state.ego)
        state.ego = None
        ego_result = spawn_vehicle(LegacySpawnEgoVehicleRequest(blueprint_filter=command.ego_filter, autopilot=command.autopilot))
        if not ego_result.get("ok"):
            return ego_result
        if state.ego is None:
            return {"ok": False, "error": "被测车辆生成失败"}
        library = world.get_blueprint_library()
        ego_transform = state.ego.get_transform()
        spawned: list[dict] = []
        entities = command.entities or [
            ScenarioEntityPlacementRequest(entity_type="pedestrian", label="前方行人", distance_ahead=35, lateral_offset=3.2, yaw_offset=-90),
            ScenarioEntityPlacementRequest(entity_type="obstacle", label="前方障碍物", distance_ahead=55, lateral_offset=0.8),
            ScenarioEntityPlacementRequest(entity_type="traffic_sign", label="前方交通标志", distance_ahead=80, lateral_offset=4.2, yaw_offset=-90),
            ScenarioEntityPlacementRequest(entity_type="npc_vehicle", label="前方NPC车辆", distance_ahead=70, count=1, behavior="static"),
        ]
        for entity in entities:
            spawn_parameterized_entity(world, library, ego_transform, entity, spawned)
        for sensor_type in list(state.sensors.keys()):
            apply_sensor_configuration(sensor_type)
        spawn_camera(attached=True)
        scenario_record = {
            "id": f"scenario-run-{now_ms()}",
            "name": command.name,
            "map_name": command.map_name or state.last_map,
            "weather": command.weather,
            "friction": command.friction,
            "entities": [item.model_dump() for item in entities],
            "actors": spawned,
        }
        state.scenarios.insert(0, scenario_record)
        state.scenarios[:] = state.scenarios[:100]
        record_event("scenario", f"参数化场景已生成：{command.name}，实体={len([item for item in spawned if item.get('ok')])}", scenario_record)
        save_persistent_state()
        state.last_error = None
        return {"ok": True, "scenario": scenario_record, "ego": actor_snapshot(state.ego), "actors": spawned}
    except Exception as exc:
        log_backend_exception("run_parameterized_scenario", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


def run_single_scenario_entity(command: ScenarioEntityPlacementRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error or "CARLA 世界未连接"}
    if state.ego is None:
        return {"ok": False, "error": "请先连接 CARLA 并生成被测车辆后，再添加真实场景实体"}
    try:
        library = world.get_blueprint_library()
        spawned: list[dict] = []
        spawn_parameterized_entity(world, library, state.ego.get_transform(), command, spawned)
        ok_count = len([item for item in spawned if item.get("ok")])
        record_event(
            "scenario",
            f"已追加真实场景实体：{command.label or command.entity_type}，成功={ok_count}",
            {"entity": command.model_dump(), "actors": spawned},
        )
        save_persistent_state()
        state.last_error = None if ok_count else (spawned[0].get("reason") if spawned else "实体生成失败")
        return {"ok": ok_count > 0, "actors": spawned, "entity": command.model_dump(), "error": None if ok_count else state.last_error}
    except Exception as exc:
        log_backend_exception("run_single_scenario_entity", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


def cleanup_scenario_actors():
    for actor in list(state.scenario_actors):
        cleanup_actor(actor)
        if actor in state.actors:
            try:
                state.actors.remove(actor)
            except ValueError:
                pass
    state.scenario_actors.clear()


def remove_scenario_actor_by_id(actor_id: int):
    """按 CARLA actor id 删除单个场景实体。

    页面上的行人、车辆、障碍物等实体都必须绑定真实 CARLA actor id。
    删除时先销毁 CARLA 世界里的 actor，再清理后端缓存列表，避免页面删了但仿真世界还残留。
    """

    target_actor = None
    for actor in list(state.scenario_actors):
        if getattr(actor, "id", None) == actor_id:
            target_actor = actor
            break
    if target_actor is None:
        try:
            world = ensure_world()
            target_actor = world.get_actor(actor_id) if world else None
        except Exception as exc:
            log_backend_exception("remove_scenario_actor_by_id.find", exc)
            target_actor = None
    if target_actor is None:
        message = f"未找到要删除的真实场景实体：actor={actor_id}"
        state.last_error = message
        logger.warning(message)
        return {"ok": False, "actor_id": actor_id, "error": message}
    try:
        actor_type = getattr(target_actor, "type_id", "")
        cleanup_actor(target_actor)
        for actor_list in (state.scenario_actors, state.actors):
            for actor in list(actor_list):
                if getattr(actor, "id", None) == actor_id:
                    try:
                        actor_list.remove(actor)
                    except ValueError:
                        pass
        record_event("scenario", f"已删除真实场景实体：actor={actor_id}", {"actor_id": actor_id, "type": actor_type})
        save_persistent_state()
        state.last_error = None
        logger.info("真实场景实体已删除：id=%s type=%s", actor_id, actor_type)
        return {"ok": True, "actor_id": actor_id, "type": actor_type}
    except Exception as exc:
        log_backend_exception("remove_scenario_actor_by_id.destroy", exc)
        state.last_error = str(exc)
        return {"ok": False, "actor_id": actor_id, "error": str(exc)}


def actor_snapshot(actor: Any | None):
    if not actor:
        return None
    try:
        transform = actor.get_transform()
        velocity = actor.get_velocity()
        speed = math.sqrt(velocity.x**2 + velocity.y**2 + velocity.z**2)
        return {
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
    except Exception as exc:
        log_backend_exception("actor_snapshot", exc)
        state.last_error = str(exc)
        return None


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
    return {
        "connected": connected,
        "host": CARLA_HOST,
        "port": CARLA_PORT,
        "traffic_manager_port": state.traffic_manager_port,
        "autopilot_enabled": state.autopilot_enabled,
        "carla_root": str(CARLA_ROOT),
        "python_api_loaded": carla is not None,
        "last_error": state.last_error,
        "current_map": current_map or state.last_map,
        "maps": sorted(set(maps)) or state.last_maps,
        "ego": actor_snapshot(state.ego),
        "actors": detection_snapshot(),
        "camera_online": camera_online,
        "has_frame": has_frame,
        "connected_at": state.connected_at,
        "runtime": runtime,
        "phase": state.phase,
        "phase_detail": state.phase_detail,
        "operation": state.operation,
        "operation_queue": operation_queue_snapshot(),
        "ai_loop": state.ai_loop,
        "safety": {
            "emergency_stop": state.emergency_stop_active,
            "reason": state.emergency_stop_reason,
        },
        "stream": {
            **state.stream_config,
            "encoded_fps": round(state.encoded_fps, 1),
            "frame_bytes": len(state.last_frame or b""),
            "codec": state.h264_codec,
        },
        "platform": platform_snapshot(),
    }


def detection_snapshot(radius: float = 140.0):
    """右屏检测框用的 actor 列表：世界里所有车辆 / 行人 / 信号灯，排除自车与传感器。

    之前的实现只返回 `state.scenario_actors`（场景编辑器生成的那几个 actor），
    地图自带的车、行人和红绿灯完全不在列表里 —— 左屏看得见、右屏没有，这就是
    「道具车对不上」的直接原因。这里改为遍历世界 actor，并按自车半径裁剪。

    同时补上 `size`（来自 `actor.bounding_box` 的真实长宽高），前端不再写死 4.6×2.0×1.6。
    """
    world = state.world
    if world is None:
        return []
    ego = state.ego
    try:
        ego_loc = ego.get_transform().location if ego is not None else None
    except Exception:
        ego_loc = None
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
            try:
                transform = actor.get_transform()
            except Exception:
                continue
            if ego_loc is not None:
                dx = transform.location.x - ego_loc.x
                dy = transform.location.y - ego_loc.y
                if dx * dx + dy * dy > radius_sq:
                    continue
            item = actor_snapshot(actor)
            if item is None:
                continue
            try:
                box = actor.bounding_box
                item["size"] = {
                    "length": round(box.extent.x * 2.0, 2),
                    "width": round(box.extent.y * 2.0, 2),
                    "height": round(box.extent.z * 2.0, 2),
                }
            except Exception:
                pass
            out.append(item)
    except Exception as exc:
        log_backend_exception("detection_snapshot", exc)
    return out


def realtime_status_snapshot():
    runtime = runtime_status()
    with state.frame_lock:
        has_frame = state.has_frame
        frame_bytes = len(state.last_frame or b"")
    return {
        "connected": state.world is not None and runtime["rpc_port_open"],
        "host": CARLA_HOST,
        "port": CARLA_PORT,
        "traffic_manager_port": state.traffic_manager_port,
        "autopilot_enabled": state.autopilot_enabled,
        "carla_root": str(CARLA_ROOT),
        "python_api_loaded": carla is not None,
        "last_error": state.last_error,
        "current_map": state.last_map,
        "maps": state.last_maps,
        "ego": actor_snapshot(state.ego),
        "actors": detection_snapshot(),
        "camera_online": state.camera is not None,
        "has_frame": has_frame,
        "connected_at": state.connected_at,
        "runtime": runtime,
        "phase": state.phase,
        "phase_detail": state.phase_detail,
        "operation": state.operation,
        "operation_queue": operation_queue_snapshot(),
        "ai_loop": state.ai_loop,
        "safety": {
            "emergency_stop": state.emergency_stop_active,
            "reason": state.emergency_stop_reason,
        },
        "stream": {
            **state.stream_config,
            "encoded_fps": round(state.encoded_fps, 1),
            "frame_bytes": frame_bytes,
            "codec": state.h264_codec,
        },
        "platform": platform_snapshot(),
    }


@app.get("/api/legacy/status")
def status():
    return status_snapshot(include_world_details=False)


@app.get("/api/legacy/status/full")
def status_full():
    return status_snapshot(include_world_details=True)


@app.get("/api/lidar")
def lidar_points():
    """返回最新一帧激光雷达点云（自车局部坐标，右手系：x 前向、y 右向、z 向上）。

    双屏 RViz 视图轮询本接口。无数据时返回 ok:false 而不是 500，
    前端据此显示模拟点云（明确标注 Demo）。
    """
    with state.lidar_lock:
        points = list(state.lidar_points)
        updated_at = state.lidar_updated_at
        frame = state.lidar_frame
    if not points:
        return {"ok": False, "error": "暂无激光雷达数据", "points": [], "count": 0, "updated_at": updated_at, "frame": frame, "ego": actor_snapshot(state.ego)}
    return {"ok": True, "points": points, "count": len(points), "updated_at": updated_at, "frame": frame, "ego": actor_snapshot(state.ego)}


@app.get("/api/lidar/road")
def lidar_road_geometry():
    """返回自车周围的道路真值几何（来自 OpenDRIVE），供右屏点云视图叠加世界地图。

    数据源是 `world.get_map().to_opendrive()`，即当前地图的 OpenDRIVE 描述本身：
      `<road>` 的 planView + `<lane>` 宽度  → 路面多边形（沥青 / 人行道分色，含路口连接路）
      `<lane><roadMark>`                    → 车道标线（实线 / 虚线 / 双黄线 / 路缘）
      `get_crosswalks()` 的角点             → 斑马线四边形
      `traffic.traffic_light` actor         → 信号灯位置与实时灯色

    为什么不用 waypoint API：`get_waypoint()` 在路口内的 waypoint 没有相邻车道链
    （`get_left_lane()` / `get_right_lane()` 一律返回 None），会把一条多车道马路
    画成单条 3.5m 带；车道标线也只能反推 ego 所在车道那两条。

    坐标约定：全部输出 ego 局部坐标 [前向, 右向, 向上]，与 /api/lidar 的点云、
    /api/legacy/status 的 actor 位置同一套变换，前端可直接叠加。
    """
    world = ensure_world()
    ego = state.ego
    if not world or carla is None or ego is None:
        return {
            "ok": False, "error": "CARLA 世界或自车未就绪",
            "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": [],
        }
    try:
        carla_map = world.get_map()
        geometry = OpenDriveGeometry.for_map(carla_map)
        if geometry is None:
            return {
                "ok": False, "error": "当前地图没有可用的 OpenDRIVE 描述",
                "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": [],
            }
        ego_transform = ego.get_transform()
        try:
            crosswalk_points = carla_map.get_crosswalks()
        except Exception:
            crosswalk_points = None

        data = geometry.snapshot(
            ego_transform.location.x,
            ego_transform.location.y,
            ego_transform.rotation.yaw,
            max_ahead=90.0,
            max_behind=45.0,
            max_lateral=60.0,
            crosswalk_world_points=crosswalk_points,
        )

        # 信号灯：世界里带实时灯色的 traffic_light actor，全向返回（前后左右都要画，
        # 之前只取 `-10 < fwd < 85`，把车尾和侧方的灯全滤掉了）。
        yaw = math.radians(ego_transform.rotation.yaw)
        cos_y, sin_y = math.cos(yaw), math.sin(yaw)
        ego_loc = ego_transform.location
        traffic_lights = []
        try:
            for tl in world.get_actors().filter("traffic.traffic_light*"):
                loc = tl.get_transform().location
                dx, dy = loc.x - ego_loc.x, loc.y - ego_loc.y
                fwd = dx * cos_y + dy * sin_y
                right = -dx * sin_y + dy * cos_y
                if abs(fwd) > 130.0 or abs(right) > 90.0:
                    continue
                state_val = str(getattr(tl, "state", "Unknown"))
                color = {"Red": "red", "Yellow": "yellow", "Green": "green"}.get(state_val, "off")
                traffic_lights.append({
                    "fwd": round(fwd, 1),
                    "right": round(right, 1),
                    "up": round(loc.z, 1),
                    "state": state_val,
                    "color": color,
                })
            traffic_lights.sort(key=lambda item: -item["fwd"])
        except Exception:
            traffic_lights = []

        data["ok"] = True
        data["traffic_lights"] = traffic_lights
        data["ego_yaw"] = round(ego_transform.rotation.yaw, 2)
        data["ego"] = actor_snapshot(ego)
        return data
    except Exception as exc:
        log_backend_exception("lidar_road_geometry", exc)
        return {
            "ok": False, "error": str(exc),
            "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": [],
        }


@app.post("/api/scenario/run")
def run_scenario_from_visual_editor(command: ParameterizedScenarioRequest):
    """接收页面可视化编辑器参数，把场景生成任务放入 CARLA 顺序队列。"""

    return submit_parameterized_scenario(command)


@app.post("/api/scenario/entity")
def add_single_entity_from_visual_editor(command: ScenarioEntityPlacementRequest):
    """在当前 CARLA 世界追加一个真实实体，不重建被测车和相机。"""

    return submit_single_scenario_entity(command)


@app.delete("/api/scenario/entity/{actor_id}")
def remove_single_entity_from_visual_editor(actor_id: int):
    """删除可视化编辑器中绑定的单个 CARLA 真实实体。"""

    return submit_remove_scenario_actor(actor_id)


@app.post("/api/ai/loop/start")
def start_ai_loop(command: AiClosedLoopRequest):
    """启动 AI 闭环线程，REST 接口返回控制量后驱动被测车。"""

    return start_ai_closed_loop(command)


@app.post("/api/ai/loop/stop")
def stop_ai_loop():
    """停止 AI 闭环线程。"""

    return stop_ai_closed_loop()


@app.get("/api/operations")
def operations():
    """查询后台操作队列。"""

    return {"ok": True, "queue": operation_queue_snapshot()}


@app.post("/api/assets/pedestrian")
async def upload_pedestrian_asset(request: Request, name: str = "自定义行人", blueprint_id: str = ""):
    """上传并登记行人模型资产。

    说明：CARLA 运行时只能生成已经打包进 Unreal/CARLA 的 blueprint。
    这里保存上传文件和元数据，若后续完成资产打包，可填写 blueprint_id 参与真实仿真生成。
    """

    try:
        body = await request.body()
        if not body:
            return {"ok": False, "error": "上传文件为空"}
        raw_filename = request.headers.get("x-file-name") or f"{name}.asset"
        safe_name = "".join(ch for ch in Path(raw_filename).name if ch.isalnum() or ch in ".-_（）()[] ")[:120] or f"pedestrian-{now_ms()}.asset"
        PEDESTRIAN_ASSET_DIR.mkdir(parents=True, exist_ok=True)
        asset_id = f"pedestrian-asset-{now_ms()}"
        target = PEDESTRIAN_ASSET_DIR / f"{asset_id}-{safe_name}"
        target.write_bytes(body)
        item = {
            "id": asset_id,
            "name": name,
            "file_name": safe_name,
            "path": str(target),
            "size": len(body),
            "blueprint_id": blueprint_id,
            "status": "已登记" if blueprint_id else "已上传，待 CARLA 资产打包",
            "uploaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        state.pedestrian_assets.insert(0, item)
        state.pedestrian_assets[:] = state.pedestrian_assets[:100]
        record_event("asset", f"行人模型资产已上传：{name}", item)
        save_persistent_state()
        return {
            "ok": True,
            "asset": item,
            "message": "文件已保存；若要在 CARLA 中显示该模型，需要先打包为 CARLA/Unreal blueprint。",
        }
    except Exception as exc:
        log_backend_exception("upload_pedestrian_asset", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.get("/api/assets/pedestrian")
def list_pedestrian_assets():
    """查询已上传/登记的行人模型资产。"""

    return {"ok": True, "assets": state.pedestrian_assets}


@app.post("/api/assets/entity-model")
async def upload_entity_model_asset(
    request: Request,
    entity_type: str = "pedestrian",
    name: str = "自定义模型",
    blueprint_id: str = "",
):
    """上传并登记场景实体模型资产。

    前端可以上传行人、车辆、障碍物的源模型文件；CARLA 真正生成时仍以 blueprint_id 为准。
    也就是说，文件登记用于资产管理，blueprint_id 用于把实体绑定到已经打包进 CARLA 的真实模型。
    """

    allowed_types = {"pedestrian", "npc_vehicle", "obstacle"}
    if entity_type not in allowed_types:
        return {"ok": False, "error": "只支持行人、车辆、障碍物模型资产"}
    try:
        body = await request.body()
        if not body:
            return {"ok": False, "error": "上传文件为空"}
        raw_filename = request.headers.get("x-file-name") or f"{name}.asset"
        safe_name = "".join(ch for ch in Path(raw_filename).name if ch.isalnum() or ch in ".-_（）()[] ")[:120] or f"{entity_type}-{now_ms()}.asset"
        target_dir = ENTITY_MODEL_ASSET_DIR / entity_type
        target_dir.mkdir(parents=True, exist_ok=True)
        asset_id = f"{entity_type}-asset-{now_ms()}"
        target = target_dir / f"{asset_id}-{safe_name}"
        target.write_bytes(body)
        item = {
            "id": asset_id,
            "entity_type": entity_type,
            "name": name,
            "file_name": safe_name,
            "path": str(target),
            "size": len(body),
            "blueprint_id": blueprint_id,
            "status": "已登记" if blueprint_id else "已上传，待 CARLA 资产打包",
            "uploaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        state.entity_model_assets.insert(0, item)
        state.entity_model_assets[:] = state.entity_model_assets[:200]
        if entity_type == "pedestrian":
            state.pedestrian_assets.insert(0, item)
            state.pedestrian_assets[:] = state.pedestrian_assets[:100]
        record_event("asset", f"{entity_type} 模型资产已上传：{name}", item)
        save_persistent_state()
        return {
            "ok": True,
            "asset": item,
            "message": "文件已保存；若要在 CARLA 中显示该模型，需要先打包为 CARLA/Unreal blueprint 并填写 Blueprint ID。",
        }
    except Exception as exc:
        log_backend_exception("upload_entity_model_asset", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.get("/api/assets/entity-model")
def list_entity_model_assets(entity_type: str = ""):
    """查询已上传/登记的实体模型资产。"""

    assets = state.entity_model_assets
    if entity_type:
        assets = [asset for asset in assets if asset.get("entity_type") == entity_type]
    return {"ok": True, "assets": assets}


def platform_snapshot():
    return {
        "bsm_count": len(state.bsm_events),
        "ai_endpoints": state.ai_endpoints,
        "sensors": list(state.sensors.values()),
        "pedestrian_assets": state.pedestrian_assets,
        "entity_model_assets": state.entity_model_assets,
        "sensor_actors": {key: {"id": actor.id, "type": actor.type_id} for key, actor in state.sensor_actors.items() if actor is not None},
        "ai_loop": state.ai_loop,
        "tasks": state.tasks[:20],
        "scenarios": state.scenarios,
        "users": state.users,
        "events": state.event_log[:20],
        "data_file": str(DATA_FILE),
    }


def jsonp(callback: str, payload: dict):
    import json

    safe_callback = "".join(ch for ch in callback if ch.isalnum() or ch in "._$") or "callback"
    return Response(
        content=f"{safe_callback}({json.dumps(payload, ensure_ascii=False)});",
        media_type="application/javascript; charset=utf-8",
    )


@app.get("/api/jsonp/status")
def jsonp_status(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.status())


@app.get("/api/jsonp/platform")
def jsonp_platform(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, platform_snapshot())


@app.get("/api/jsonp/connect")
def jsonp_connect(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_connect())


@app.get("/api/jsonp/spawn")
def jsonp_spawn(callback: str = "__CARLA_JSONP__", autopilot: bool = False, blueprint_filter: str = "vehicle.tesla.model3"):
    return jsonp(callback, task_controller.spawn_ego_vehicle(task_controller.SpawnEgoVehicleRequest(blueprint_filter=blueprint_filter, autopilot=autopilot)))


@app.get("/api/jsonp/map")
def jsonp_map(town: str, callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, map_controller.load_map(map_controller.LoadMapRequest(town=town)))


@app.get("/api/jsonp/reset")
def jsonp_reset(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, map_controller.reset_world())


@app.get("/api/jsonp/weather")
def jsonp_weather(preset: str, callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, map_controller.set_weather(map_controller.SetWeatherRequest(preset=preset)))


@app.get("/api/jsonp/autopilot")
def jsonp_autopilot(enabled: bool, callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, ego_vehicle_controller.set_ego_vehicle_autopilot(enabled))


@app.get("/api/jsonp/control")
def jsonp_control(
    callback: str = "__CARLA_JSONP__",
    throttle: float = 0.0,
    steer: float = 0.0,
    brake: float = 0.0,
    reverse: bool = False,
    hand_brake: bool = False,
):
    return jsonp(
        callback,
        ego_vehicle_controller.control_ego_vehicle_manually(
            ego_vehicle_controller.ManualEgoVehicleControlRequest(throttle=throttle, steer=steer, brake=brake, reverse=reverse, hand_brake=hand_brake)
        ),
    )


@app.get("/api/jsonp/bsm")
def jsonp_bsm(
    callback: str = "__CARLA_JSONP__",
    target: str = "VUT-01",
    x: float = 0.0,
    y: float = 0.0,
    speed: float = 0.0,
    heading: float = 0.0,
):
    return jsonp(callback, platform_controller.inject_bsm(platform_controller.BsmInjectionRequest(target=target, x=x, y=y, speed=speed, heading=heading)))


@app.get("/api/jsonp/ai")
def jsonp_ai(
    callback: str = "__CARLA_JSONP__",
    name: str = "Default AI Endpoint",
    mode: str = "online",
    protocol: str = "REST",
    endpoint: str = "http://127.0.0.1:9000/infer",
    enabled: bool = True,
):
    return jsonp(callback, platform_controller.upsert_ai_endpoint(platform_controller.AiEndpointRequest(name=name, mode=mode, protocol=protocol, endpoint=endpoint, enabled=enabled)))


@app.get("/api/jsonp/sensor")
def jsonp_sensor(
    callback: str = "__CARLA_JSONP__",
    sensor_type: str = "camera",
    enabled: bool = True,
    noise: float = 0.0,
    dropout: float = 0.0,
    fault: str = "none",
):
    return jsonp(callback, peripheral_controller.configure_sensor(peripheral_controller.ConfigureSensorRequest(sensor_type=sensor_type, enabled=enabled, noise=noise, dropout=dropout, fault=fault)))


@app.get("/api/jsonp/task")
def jsonp_task(
    callback: str = "__CARLA_JSONP__",
    name: str = "Untitled test",
    scenario: str = "Town10HD_Opt",
    batch_count: int = 1,
    description: str = "",
):
    return jsonp(callback, platform_controller.create_task(platform_controller.CreateTestTaskRequest(name=name, scenario=scenario, batch_count=batch_count, description=description)))


@app.get("/api/jsonp/scenario")
def jsonp_scenario(
    callback: str = "__CARLA_JSONP__",
    name: str = "Scenario",
    map_name: str = "Town10HD_Opt",
    weather: str = "ClearNoon",
    vehicles: int = 4,
    notes: str = "",
):
    return jsonp(callback, platform_controller.save_scenario(platform_controller.SaveScenarioTemplateRequest(name=name, map_name=map_name, weather=weather, vehicles=vehicles, notes=notes)))


@app.get("/api/jsonp/user")
def jsonp_user(callback: str = "__CARLA_JSONP__", username: str = "tester", role: str = "tester"):
    return jsonp(callback, platform_controller.add_user(platform_controller.ConfigureUserRequest(username=username, role=role)))


@app.get("/api/jsonp/stream")
def jsonp_stream(callback: str = "__CARLA_JSONP__", preset: str = "balanced"):
    return jsonp(callback, peripheral_controller.configure_video_stream(peripheral_controller.ConfigureVideoStreamRequest(preset=preset)))


@app.get("/api/jsonp/runtime_status")
def jsonp_runtime_status(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_status())


@app.get("/api/jsonp/runtime_start")
def jsonp_runtime_start(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_start())


@app.get("/api/jsonp/runtime_stop")
def jsonp_runtime_stop(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_stop())


@app.get("/api/jsonp/runtime_restart")
def jsonp_runtime_restart(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_restart())


def apply_vehicle_control_payload(payload: dict):
    if state.emergency_stop_active:
        apply_ego_emergency_brake(state.emergency_stop_reason or "安全停车已触发")
        return {"ok": False, "error": state.emergency_stop_reason or "安全停车已触发，请重置场景后继续", "ego": actor_snapshot(state.ego)}
    try:
        command = ego_vehicle_controller.ManualEgoVehicleControlRequest(
            throttle=float(payload.get("throttle", 0.0)),
            steer=float(payload.get("steer", 0.0)),
            brake=float(payload.get("brake", 0.0)),
            reverse=bool(payload.get("reverse", False)),
            hand_brake=bool(payload.get("hand_brake", False)),
        )
    except Exception as exc:
        return {"ok": False, "error": f"控制参数无效：{exc}"}
    return ego_vehicle_controller.control_ego_vehicle_manually(command)


async def websocket_sender(websocket: WebSocket, stop_event: asyncio.Event):
    while not stop_event.is_set():
        payload = {
            "type": "state",
            "time": time.time(),
            "status": realtime_status_snapshot(),
        }
        await websocket.send_json(payload)
        await asyncio.sleep(2.0)


async def websocket_receiver(websocket: WebSocket, stop_event: asyncio.Event):
    while not stop_event.is_set():
        message = await websocket.receive_json()
        msg_type = message.get("type")
        if msg_type == "control":
            result = apply_vehicle_control_payload(message.get("payload") or {})
            await websocket.send_json({"type": "control_ack", "ok": result.get("ok", False), "result": result})
        elif msg_type == "ping":
            await websocket.send_json({"type": "pong", "time": time.time()})
        else:
            await websocket.send_json({"type": "error", "error": f"未知 WebSocket 消息类型：{msg_type}"})


@app.websocket("/legacy/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    stop_event = asyncio.Event()
    await websocket.send_json({"type": "hello", "time": time.time(), "status": realtime_status_snapshot()})
    sender = asyncio.create_task(websocket_sender(websocket, stop_event))
    receiver = asyncio.create_task(websocket_receiver(websocket, stop_event))
    done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
    stop_event.set()
    for task in pending:
        task.cancel()
    for task in done:
        try:
            task.result()
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception as exc:
            state.last_error = f"WebSocket error: {exc}"


@app.get("/api/legacy/runtime/status")
def api_runtime_status():
    return runtime_status()


@app.post("/api/legacy/runtime/start")
def api_runtime_start():
    return start_carla_runtime()


@app.post("/api/legacy/runtime/stop")
def api_runtime_stop():
    return stop_carla_runtime()


@app.post("/api/legacy/runtime/restart")
def api_runtime_restart():
    return restart_carla_runtime()


@app.get("/api/legacy/maps")
def maps():
    world = ensure_world()
    if not world or not state.client:
        return {"ok": False, "error": state.last_error, "maps": []}
    return {"ok": True, "maps": sorted({Path(item).stem for item in state.client.get_available_maps()})}


@app.post("/api/legacy/stream")
def configure_stream(command: LegacyConfigureVideoStreamRequest):
    presets = {
        "fast": {"preset": "fast", "width": 960, "height": 540, "fps": 15, "quality": 66, "fov": 82},
        "balanced": {"preset": "balanced", "width": 1280, "height": 720, "fps": 20, "quality": 74, "fov": 86},
        "sharp": {"preset": "sharp", "width": 1280, "height": 720, "fps": 20, "quality": 82, "fov": 88},
        "ultra": {"preset": "ultra", "width": 1600, "height": 900, "fps": 24, "quality": 88, "fov": 90},
        "2k": {"preset": "2k", "width": 2560, "height": 1440, "fps": 15, "quality": 90, "fov": 90},
    }
    state.stream_config = presets.get(command.preset, presets["balanced"])
    state.last_frame_time = 0.0
    state.frame_count = 0
    state.encoded_fps = 0.0
    state.fps_window_started = time.time()
    if state.world is not None:
        submit_carla_operation("stream", "重建相机视频流", lambda: {"ok": spawn_camera(attached=state.ego is not None), "stream": state.stream_config})
    record_event("stream", f"视频流模式已设置为 {state.stream_config['preset']}", state.stream_config)
    save_persistent_state()
    return {"ok": True, "stream": state.stream_config}


@app.post("/api/legacy/bsm")
def inject_bsm(command: LegacyBsmInjectionRequest):
    payload = command.model_dump()
    payload["timestamp"] = payload["timestamp"] or time.time()
    payload["id"] = f"bsm-{now_ms()}-{len(state.bsm_events) + 1}"
    state.bsm_events.insert(0, payload)
    state.bsm_events[:] = state.bsm_events[:200]
    record_event("bsm", f"已为 {payload['target']} 注入 BSM，速度={payload['speed']} x={payload['x']} y={payload['y']}", payload)
    save_persistent_state()
    return {"ok": True, "bsm": payload, "events": state.event_log[:20]}


@app.post("/api/legacy/ai")
def upsert_ai_endpoint(command: LegacyAiEndpointRequest):
    return upsert_ai_endpoint_value(command.model_dump())


@app.post("/api/legacy/sensor")
def configure_sensor(command: LegacyConfigureSensorRequest):
    return configure_sensor_value(command.model_dump())


@app.post("/api/legacy/task")
def create_task(command: LegacyCreateTestTaskRequest):
    item = command.model_dump()
    item["id"] = f"task-{now_ms()}-{len(state.tasks) + 1}"
    item["status"] = "created"
    item["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    item["result"] = {
        "runs": item["batch_count"],
        "bsm_events": len(state.bsm_events),
        "camera_stream": state.last_frame is not None,
        "ai_endpoints": len([row for row in state.ai_endpoints if row.get("enabled")]),
    }
    state.tasks.insert(0, item)
    state.tasks[:] = state.tasks[:100]
    record_event("task", f"已创建测试任务 {item['name']}，批次数={item['batch_count']}", item)
    save_persistent_state()
    return {"ok": True, "task": item, "tasks": state.tasks[:20]}


@app.post("/api/legacy/scenario")
def save_scenario(command: LegacySaveScenarioTemplateRequest):
    item = command.model_dump()
    item["id"] = f"scenario-{now_ms()}-{len(state.scenarios) + 1}"
    state.scenarios.insert(0, item)
    state.scenarios[:] = state.scenarios[:100]
    record_event("scenario", f"场景模板已保存：{item['name']}", item)
    save_persistent_state()
    return {"ok": True, "scenario": item, "scenarios": state.scenarios}


@app.post("/api/legacy/user")
def add_user(command: LegacyConfigureUserRequest):
    item = command.model_dump()
    state.users = [row for row in state.users if row["username"] != item["username"]]
    state.users.append(item)
    record_event("user", f"用户 {item['username']} 角色={item['role']} 已配置", item)
    save_persistent_state()
    return {"ok": True, "users": state.users}


@app.get("/api/legacy/report.json")
def report_json():
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": status(),
        "platform": platform_snapshot(),
    }


@app.get("/api/legacy/report.csv")
def report_csv():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["time", "kind", "message"])
    for event in state.event_log:
        writer.writerow([event["time"], event["kind"], event["message"]])
    return Response(content=out.getvalue(), media_type="text/csv; charset=utf-8")


@app.get("/api/legacy/camera.mjpg")
def camera_stream():
    if state.world is not None and state.camera is None:
        submit_carla_operation("camera", "创建相机视频流", lambda: {"ok": spawn_camera(attached=state.ego is not None)})

    def stream():
        boundary = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
        last = None
        while True:
            with state.frame_lock:
                frame = state.last_frame
            if frame and frame is not last:
                last = frame
                yield boundary + frame + b"\r\n"
            else:
                time.sleep(0.04)

    return StreamingResponse(stream(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.post("/api/legacy/connect")
def api_connect():
    return submit_carla_operation("connect", "连接 CARLA 世界并创建摄像机", lambda: connect_sync(timeout=30))


def connect_sync(timeout: float = 30):
    connected = connect(timeout=timeout)
    return {"ok": connected, "connected": connected, "last_error": state.last_error}


def _pick_best_spawn_point(world, spawn_points):
    """从所有 spawn point 里选一个「前方道路笔直 + 有斑马线 + 有红绿灯」的最佳点。

    这样 ego 会停在一条清晰可见的道路上，右侧点云视图能还原出道路/标线/斑马线，
    而不是随机停在弯道或没有标线的地方。
    """
    try:
        carla_map = world.get_map()
        crosswalks = carla_map.get_crosswalks()
        tl_actors = world.get_actors().filter("traffic.traffic_light*")
        tls = [t.get_transform().location for t in tl_actors]
        best = None
        best_score = -1.0
        for point in spawn_points:
            loc = point.location
            yaw = math.radians(point.rotation.yaw)
            cos_y, sin_y = math.cos(yaw), math.sin(yaw)

            def _to_ego(wx, wy):
                dx = wx - loc.x
                dy = wy - loc.y
                fwd = dx * cos_y + dy * sin_y
                right = -dx * sin_y + dy * cos_y
                return fwd, right

            wp = carla_map.get_waypoint(loc, project_to_road=True, lane_type=carla.LaneType.Driving)
            if wp is None:
                continue
            # 前方 60m 中心线横向漂移（越小越直）
            rights = []
            cur = wp
            for _ in range(40):
                _, r = _to_ego(cur.transform.location.x, cur.transform.location.y)
                rights.append(r)
                nxt = cur.next(1.5)
                if not nxt:
                    break
                cur = nxt[0]
            if len(rights) < 10:
                continue
            max_dev = max(rights) - min(rights)
            # 前方 60m 内斑马线数量
            cw_cnt = 0
            for c in crosswalks:
                fwd, r = _to_ego(c.x, c.y)
                if 0 < fwd < 60 and abs(r) < 15:
                    cw_cnt += 1
            # 前方 80m 内红绿灯数量
            tl_cnt = 0
            for t in tls:
                fwd, r = _to_ego(t.x, t.y)
                if -5 < fwd < 80 and abs(r) < 20:
                    tl_cnt += 1
            # 评分：道路笔直（漂移小）最优先，其次斑马线和红绿灯
            score = (60.0 - max_dev) + cw_cnt * 8.0 + tl_cnt * 8.0
            if score > best_score:
                best_score = score
                best = point
        return best
    except Exception:
        return None


@app.post("/api/legacy/spawn")
def spawn_vehicle(command: LegacySpawnEgoVehicleRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error}
    try:
        cleanup_actor(state.ego)
        state.ego = None
        state.emergency_stop_active = False
        state.emergency_stop_reason = ""
        blueprints = world.get_blueprint_library().filter(command.blueprint_filter)
        if not blueprints:
            blueprints = world.get_blueprint_library().filter("vehicle.*")
        blueprint = blueprints[0]
        if blueprint.has_attribute("role_name"):
            blueprint.set_attribute("role_name", "hero")
        spawn_points = world.get_map().get_spawn_points()
        ego = None
        # 优先选择「前方道路笔直 + 有斑马线 + 有红绿灯」的 spawn point，
        # 让右侧点云视图能清晰还原 CARLA 世界的道路结构（而非随机停在弯道/无标线处）。
        best_point = _pick_best_spawn_point(world, spawn_points)
        if best_point is not None:
            ego = world.try_spawn_actor(blueprint, best_point)
        if ego is None:
            # 回退：按时间轮询随机 spawn point
            for offset in range(len(spawn_points)):
                point = spawn_points[(int(time.time()) + offset) % len(spawn_points)]
                ego = world.try_spawn_actor(blueprint, point)
                if ego is not None:
                    break
        if ego is None:
            return {"ok": False, "error": "娌℃湁鍙敤鐨勮溅杈嗙敓鎴愮偣"}
        if command.autopilot:
            tm = get_traffic_manager()
            if tm is not None:
                ego.set_autopilot(True, state.traffic_manager_port)
                state.autopilot_enabled = True
        else:
            state.autopilot_enabled = False
        state.ego = ego
        state.actors.append(ego)
        attach_ego_collision_sensor()
        spawn_camera(attached=True)
        state.last_error = None
        return {"ok": True, "ego": actor_snapshot(ego)}
    except Exception as exc:
        log_backend_exception("spawn_vehicle", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/demo/road")
def create_road_demo(command: LegacyCreateRoadTestScenarioRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error}
    try:
        scenario_spec = task_app_service.build_standard_road_test_spec(
            ego_filter=command.ego_filter,
            pedestrians=command.pedestrians,
            obstacles=command.obstacles,
            signs=command.signs,
            npc_vehicles=command.npc_vehicles,
            autopilot=command.autopilot,
        )
        cleanup_scenario_actors()
        ego_result = spawn_vehicle(LegacySpawnEgoVehicleRequest(blueprint_filter=scenario_spec.ego_vehicle_spawn.blueprint_filter, autopilot=scenario_spec.autopilot))
        if not ego_result.get("ok"):
            return ego_result
        if state.ego is None:
            return {"ok": False, "error": "被测车辆生成失败"}

        library = world.get_blueprint_library()
        ego_transform = state.ego.get_transform()
        spawned: list[dict] = []

        if command.pedestrians:
            wp = road_waypoint_ahead(ego_transform, 35)
            if wp:
                transform = shifted_transform(wp.transform, right_offset=3.2, z_offset=0.1)
                transform.rotation.yaw = wp.transform.rotation.yaw - 90
                walker_bp = find_blueprint(library, ["walker.pedestrian.0007", "walker.pedestrian.*"])
                spawn_actor_safe(world, walker_bp, transform, "前方35m行人", spawned)

        if command.obstacles:
            wp = road_waypoint_ahead(ego_transform, 55)
            if wp:
                cone_bp = find_blueprint(library, ["static.prop.constructioncone", "static.prop.trafficcone*", "static.prop.warningconstruction"])
                barrier_bp = find_blueprint(library, ["static.prop.streetbarrier", "static.prop.trafficwarning", "static.prop.warningaccident"])
                spawn_actor_safe(world, cone_bp, shifted_transform(wp.transform, right_offset=-0.8, z_offset=0.1), "前方55m锥桶", spawned)
                spawn_actor_safe(world, barrier_bp, shifted_transform(wp.transform, right_offset=0.8, z_offset=0.1), "前方55m障碍物", spawned)

        if command.signs:
            wp = road_waypoint_ahead(ego_transform, 80)
            if wp:
                sign_bp = find_blueprint(library, ["static.prop.stopsign", "static.prop.trafficwarning", "static.prop.speedlimit*"])
                sign_transform = shifted_transform(wp.transform, right_offset=4.2, z_offset=0.1)
                sign_transform.rotation.yaw = wp.transform.rotation.yaw - 90
                spawn_actor_safe(world, sign_bp, sign_transform, "前方80m交通标志", spawned)

        for index in range(command.npc_vehicles):
            wp = road_waypoint_ahead(ego_transform, 70 + index * 18)
            if not wp:
                continue
            vehicle_bp = find_blueprint(library, ["vehicle.audi.a2", "vehicle.lincoln.mkz_2017", "vehicle.*"])
            npc_transform = shifted_transform(wp.transform, right_offset=0.0, z_offset=0.3)
            spawn_actor_safe(world, vehicle_bp, npc_transform, f"前方{70 + index * 18}m NPC车辆", spawned)

        spawn_camera(attached=True)
        record_event("scenario", "道路测试演示场景已生成：被测车辆前方100m内布置行人、障碍物、标志和NPC车辆", {"actors": spawned})
        state.last_error = None
        return {"ok": True, "ego": actor_snapshot(state.ego), "actors": spawned}
    except Exception as exc:
        log_backend_exception("create_road_demo", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/control")
def control_vehicle(command: LegacyManualEgoVehicleControlRequest):
    if not state.ego or carla is None:
        return {"ok": False, "error": "请先生成被测车辆"}
    try:
        result = ego_vehicle_control_service.apply_manual_ego_vehicle_control(ManualEgoVehicleControlCommand(
            throttle=command.throttle,
            steer=command.steer,
            brake=command.brake,
            reverse=command.reverse,
            hand_brake=command.hand_brake,
        ), carla)
        if not result.ok:
            state.last_error = result.error
            return {"ok": False, "error": result.error}
        state.last_error = None
        return {"ok": True, "ego": actor_snapshot(state.ego)}
    except Exception as exc:
        log_backend_exception("control_vehicle", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/autopilot_v2/{enabled}")
def autopilot_v2(enabled: bool):
    """通过被测车辆应用服务开启或关闭自动驾驶。

    这是新的 DDD 入口，Traffic Manager 的创建隐藏在基础设施适配器后面。
    """

    if not state.ego:
        return {"ok": False, "error": "请先生成被测车辆"}
    try:
        result = ego_vehicle_control_service.enable_ego_vehicle_autopilot() if enabled else ego_vehicle_control_service.disable_ego_vehicle_autopilot()
        if not result.ok:
            state.last_error = result.error
            return {"ok": False, "error": result.error}
        state.last_error = None
        return {"ok": True, "enabled": state.autopilot_enabled, "traffic_manager_port": state.traffic_manager_port}
    except Exception as exc:
        log_backend_exception("autopilot_v2", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/autopilot/{enabled}")
def autopilot(enabled: bool):
    if not state.ego:
        return {"ok": False, "error": "请先生成被测车辆"}
    try:
        if enabled and state.emergency_stop_active:
            apply_ego_emergency_brake(state.emergency_stop_reason or "安全停车已触发")
            return {"ok": False, "error": state.emergency_stop_reason or "安全停车已触发，请重置场景后继续"}
        if enabled:
            tm = get_traffic_manager()
            if tm is None:
                return {"ok": False, "error": state.last_error or "Traffic Manager 不可用"}
            state.ego.set_autopilot(True, state.traffic_manager_port)
            state.autopilot_enabled = True
        else:
            if state.autopilot_enabled:
                state.ego.set_autopilot(False)
            state.autopilot_enabled = False
        state.last_error = None
        return {"ok": True, "enabled": state.autopilot_enabled, "traffic_manager_port": state.traffic_manager_port}
    except Exception as exc:
        log_backend_exception("autopilot", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/weather")
def set_weather(command: LegacySetWeatherRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error}
    presets = {
        "ClearNoon": carla.WeatherParameters.ClearNoon,
        "CloudyNoon": carla.WeatherParameters.CloudyNoon,
        "WetNoon": carla.WeatherParameters.WetNoon,
        "HardRainNoon": carla.WeatherParameters.HardRainNoon,
        "ClearSunset": carla.WeatherParameters.ClearSunset,
        "SoftRainSunset": carla.WeatherParameters.SoftRainSunset,
    }
    world.set_weather(presets.get(command.preset, carla.WeatherParameters.ClearNoon))
    return {"ok": True, "preset": command.preset}


@app.post("/api/legacy/map")
def load_map(command: LegacyLoadMapRequest):
    return submit_carla_operation("map", f"切换地图 {command.town}", lambda: load_map_sync(command))


def load_map_sync(command: LegacyLoadMapRequest):
    if state.client is None:
        connect(timeout=10)
    if not state.client:
        return {"ok": False, "error": state.last_error}
    try:
        set_phase("地图加载中", f"正在加载 {command.town}")
        with state.connection_lock:
            cleanup_all()
            state.world = state.client.load_world(command.town)
        state.last_map = command.town
        spawn_camera(attached=False)
        return {"ok": True, "map": command.town}
    except Exception as exc:
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/reset")
def reset_world():
    world = ensure_world()
    if not world:
        return {"ok": False, "error": state.last_error}
    cleanup_all()
    spawn_camera(attached=False)
    return {"ok": True}


def cleanup_all():
    for actor in list(state.actors):
        cleanup_actor(actor)
    state.actors.clear()
    state.scenario_actors.clear()
    state.sensor_actors.clear()
    state.ego = None
    state.camera = None
    state.camera_anchor = None
    state.collision_sensor = None
    state.frozen_camera_frame = None
    state.emergency_stop_active = False
    state.emergency_stop_reason = ""
    with state.frame_lock:
        state.last_frame = None


@app.get("/api/legacy/blueprints")
def blueprints():
    world = ensure_world()
    if not world:
        return {"ok": False, "error": state.last_error, "blueprints": []}
    items = [bp.id for bp in world.get_blueprint_library().filter("vehicle.*")]
    return {"ok": True, "blueprints": sorted(items)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8001, reload=False)

