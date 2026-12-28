from __future__ import annotations

import array
import asyncio
import base64
import glob
import io
import csv
import json
import logging
import math
import os
import queue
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
from fastapi.responses import JSONResponse
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field


# Allow the standalone gateway package to load its versioned wire contracts.
_SERVICE = Path(__file__).resolve().parent
import importlib.util as _layout_import
_layout_spec = _layout_import.spec_from_file_location("_aw_simulation_layout", _SERVICE / "source_layout.py")
_layout = _layout_import.module_from_spec(_layout_spec)
_layout_spec.loader.exec_module(_layout)
sys.path.insert(0, str(_layout.shared_root().parent))
sys.path.insert(0, str(_SERVICE))


from fleet_gateway import RuntimeHost
from application.ego_vehicle_control_service import EgoVehicleControlService
from application.task_app_service import TaskAppService
from application.runtime.engine_session import EngineSessionService
from application.runtime.keyboard_control import KeyboardControl
from application.runtime.mutation_gate import MutationDenied, MutationGate
from application.runtime.execution_kernel import ExecutionError
from application.runtime.opendrive_loads import OpenDriveLoads, replace_generated_world
from application.runtime.road_grip import apply_road_mu
from application.runtime.carla_runtime_provider import CarlaRuntimeProvider, sensor_listener_state
from application.runtime.collision_evidence import CollisionEvidence
from application.runtime.raw_sensor_archive import RawSensorRecorder
from application.runtime.data_client import remote_storage_from_env
from infrastructure.raw_archive_storage import LocalRawArchiveStorage
from application.runtime.sensor_algorithm import LiveSensorFrames
from application.runtime.execution_service import ExecutionService
from application.runtime.pid_baseline import official_pid_factory
from application.runtime.authoring_backend import AuthoringBackend
from application.runtime.content_pack_backend import ContentPackBackend, installed_base_release
from application.runtime.authoring_pid import authoring_pid_factory
from application.runtime.participant_plans import ParticipantPlans
from application.runtime.vehicle_geometry import GeometryReadbackCache
from infrastructure.carla.participant_adapter import CarlaParticipantAdapter
from interfaces.http.participant_controller import participant_router
from domain.simulation_entity.models import ManualEgoVehicleControlCommand
from infrastructure.carla.opendrive_geometry import RoadMapCache
from infrastructure.carla.traffic_light_geometry import TrafficLightGeometry
from infrastructure.carla.manual_traffic_review import ManualTrafficMonitor
from infrastructure.carla.camera_geometry import CameraGeometry, relative_camera_mount
from infrastructure.carla.sensor_telemetry import SensorTelemetry
from infrastructure.carla.connection_health import ConnectionHealth
from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from infrastructure.carla.lidar_decode import decode_xyzi as _vectorized_lidar_decode
from infrastructure.carla.proximity_sensor import ProximitySensor
from infrastructure.perception.camera_detector import CameraDetector
from infrastructure.perception.ego_exclusion import project_ego, pose_dict
from infrastructure.video.live_encoder import LiveVideoEncoder, SharedCameraImage
from infrastructure.serialized_json import json_response
from infrastructure.latency_metrics import LatencyMetrics
from infrastructure.carla.existing_session import SessionCheckpoint, resolve_existing_session
from infrastructure.carla.traffic_manager_adapter import CarlaTrafficManagerAdapter
from interfaces.http import ego_vehicle_controller
from interfaces.http.ego_vehicle_controller import EgoVehicleControllerDependencies
from interfaces.http import task_controller
from interfaces.http.task_controller import TaskControllerDependencies
from interfaces.http import runtime_controller
from interfaces.http.runtime_controller import RuntimeControllerDependencies
from interfaces.http import engine_session_controller
from interfaces.http.engine_session_controller import EngineSessionControllerDependencies
from interfaces.http.engine_execution_controller import create_engine_execution_router, valid_execution_key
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
from shared.config import load_carla_settings, require_carla_version
from shared.errors import TrafficManagerBindError


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("aistar.backend")


CARLA_SETTINGS = load_carla_settings()
CARLA_ROOT = CARLA_SETTINGS.root
CARLA_HOST = os.environ.get("CARLA_HOST", "127.0.0.1")
CARLA_PORT = int(os.environ.get("CARLA_PORT", "2000"))
CARLA_TM_PORT = int(os.environ.get("CARLA_TM_PORT", "8100"))
AUTO_START_CARLA = os.environ.get("AISTAR_AUTO_START_CARLA", "0").lower() in {"1", "true", "yes", "on"}
AUTO_CONNECT_CARLA = os.environ.get("AISTAR_AUTO_CONNECT_CARLA", "1").lower() in {"1", "true", "yes", "on"}
_launcher_checkpoint = SessionCheckpoint(os.environ.get("AISTAR_SESSION_CHECKPOINT_FILE"),
                                         can_publish=task_controller.spawn_is_settled)
from infrastructure.carla import lidar_processing
from infrastructure.carla.lidar_processing import (
    LIDAR_MAX_POINTS,
    LIDAR_WIRE_POINTS,
    LIDAR_SWEEP_DEFAULT_PERIOD,
    LIDAR_AZIMUTH_BINS,
    LIDAR_SWEEP_MAX_WINDOWS,
    decode_lidar_frame,
    lidar_measurement_metadata,
    invalidate_lidar_source,
    lidar_source_matches,
    lidar_rotation_frequency,
    sample_lidar_sweep,
    lidar_pose_matrix,
    lidar_even_indices,
    merge_lidar_slices,
    lidar_azimuth_bins,
    merge_lidar_sweep_histogram,
    accumulate_lidar_slice,
    lidar_callback,
)
CARLA_EXE = CARLA_SETTINGS.executable
DATA_DIR = Path(os.environ.get("AISTAR_DATA_DIR", _layout.default_data_dir())).resolve()
raw_archive_storage = remote_storage_from_env() or LocalRawArchiveStorage(
    os.environ.get("AISTAR_RAW_SENSOR_ARCHIVE_DIR") or DATA_DIR / "raw-sensor-archives"
)
raw_sensor_archive = RawSensorRecorder(raw_archive_storage)
live_sensor_frames = LiveSensorFrames()
collision_evidence = CollisionEvidence()
DATA_FILE = DATA_DIR / "platform_state.json"
ASSET_DIR = DATA_DIR / "assets"
PEDESTRIAN_ASSET_DIR = ASSET_DIR / "pedestrians"
ENTITY_MODEL_ASSET_DIR = ASSET_DIR / "entity-models"
# 渲染档位统一在 shared/config.py 里定义（CARLA_RENDER_PROFILE 或一键启动的
# --render 选择），这里只取结果，不再写死 -quality-level=Epic。
# 画质只决定引擎渲染管线（Lumen/VSM/Nanite 采样）与离屏窗口尺寸，传感器
# 出图分辨率由相机 blueprint 与 stream_config 决定，降档不会降低感知清晰度。
CARLA_SERVER_ARGS = list(CARLA_SETTINGS.server_args)
CARLA_RENDER = CARLA_SETTINGS.render
traffic_manager_adapter = CarlaTrafficManagerAdapter(CARLA_SETTINGS)

# 视频流档位：相机 blueprint 的出图分辨率/FOV/帧率与 JPEG 质量。
# 这是“画面清晰度”，可以热切换（只重建相机）；上面的 CARLA_RENDER 是
# “引擎渲染质量”，改了要重启引擎才生效。两者互不替代，合起来才决定
# 显存占用。默认 balanced = 1280x720@20。
STREAM_PRESETS: dict[str, dict] = {
    "fast": {"preset": "fast", "width": 960, "height": 540, "fps": 15, "quality": 66, "fov": 82},
    "balanced": {"preset": "balanced", "width": 1280, "height": 720, "fps": 20, "quality": 74, "fov": 86},
    "720p30": {"preset": "720p30", "width": 1280, "height": 720, "fps": 30, "quality": 74, "fov": 86},
    "sharp": {"preset": "sharp", "width": 1280, "height": 720, "fps": 20, "quality": 82, "fov": 88},
    "ultra": {"preset": "ultra", "width": 1600, "height": 900, "fps": 24, "quality": 88, "fov": 90},
    "2k": {"preset": "2k", "width": 2560, "height": 1440, "fps": 15, "quality": 90, "fov": 90},
}
DEFAULT_STREAM_PRESET = "balanced"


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


from interfaces.http.legacy_requests import (
    LegacyManualEgoVehicleControlRequest,
    LegacySetWeatherRequest,
    LegacySpawnEgoVehicleRequest,
    LegacyCreateRoadTestScenarioRequest,
    LegacyLoadMapRequest,
    LegacyBsmInjectionRequest,
    LegacyAiEndpointRequest,
    LegacyConfigureSensorRequest,
    LegacyCreateTestTaskRequest,
    LegacySaveScenarioTemplateRequest,
    LegacyConfigureUserRequest,
    LegacyConfigureVideoStreamRequest,
    ScenarioEntityPlacementRequest,
    ParameterizedScenarioRequest,
    AiClosedLoopRequest,
)

@dataclass
class CarlaState:
    client: Any | None = None
    world: Any | None = None
    ego: Any | None = None
    camera: Any | None = None
    camera_anchor: Any | None = None
    camera_view_registration: tuple[str, tuple[int, int, int, bool]] | None = None
    collision_sensor: Any | None = None
    collision_generation: object | None = None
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
    stream_config: dict = field(default_factory=lambda: dict(STREAM_PRESETS[DEFAULT_STREAM_PRESET]))
    last_frame_time: float = 0.0
    frame_count: int = 0
    encoded_fps: float = 0.0
    fps_window_started: float = field(default_factory=time.time)
    # Live encoders belong to the isolated worker. Explicit HTTP subscription
    # lifetimes own demand; no last-pull grace window keeps encoding alive.
    # 是否收到过相机帧（不依赖 last_frame 是否存有 JPEG，H.264 模式下也成立）。
    has_frame: bool = False
    # Compatibility handle to the stdlib-only live encoding adapter. Encoded
    # H264 subscribers have independent bounded fanout buffers in that adapter.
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
    # 触发安全停车的对方 Actor。解除安全停车后，只对“同一个” Actor 给一段
    # 脱困宽限：车辆还贴着它时每一次微动都会重新上报碰撞，否则倒车会被立刻再锁死。
    emergency_stop_actor: int | None = None
    collision_release_actor: int | None = None
    collision_release_until: float = 0.0
    last_manual_collision: tuple | None = None
    # 激光雷达点云缓存（双屏 RViz 视图用）。lidar_callback 在 CARLA 传感器
    # 线程里写入，GET /api/lidar 读取；只缓存最新一帧，最多保留 60000 个真实回波。
    lidar_points: list = field(default_factory=list)
    lidar_intensities: list = field(default_factory=list)
    lidar_raw_count: int = 0
    lidar_measurement_pose: dict | None = None
    lidar_measurement_timestamp: float | None = None
    lidar_source: tuple[int, int, int] | None = None  # sensor id, parent ego id, generation
    lidar_generation: int = 0
    lidar_lock: threading.Lock = field(default_factory=threading.Lock)
    lidar_updated_at: float = 0.0
    lidar_frame: int = 0
    # CARLA 1.0 按世界 tick 分片投递雷达（本机 267 Hz tick × 10 Hz 旋转 ≈ 27 片/圈），
    # 每片都覆盖缓存会让 /api/lidar 永远只剩 1/27 圈，双屏点云近乎空白。
    # 这里按测量时间戳把分片归入旋转窗口，凑满一圈才整圈发布。
    lidar_sweep_window: int | None = None
    # 每片连同它自己的传感器位姿一起存，发布时做运动补偿；只存合并后的点会
    # 在车速下产生拖影（50 km/h 一圈约 1.4 m）。
    lidar_sweep_slices: list = field(default_factory=list)
    lidar_sweep_raw_count: int = 0
    lidar_sweep_bins: list = field(default_factory=list)
    lidar_sweep_histogram: dict | None = None
    lidar_sweep_pose: dict | None = None
    lidar_sweep_timestamp: float | None = None
    # 本次累积的第一片测量时间，用来算出这一圈实际跨越了多久（运动补偿质量）。
    lidar_sweep_first_timestamp: float | None = None
    # 每片回波的方位覆盖位图（36 × 10°，1 = 该扇区有回波）。时间窗口只能近似
    # 圈边界，分片被丢掉时一个窗口里可能只有半圈；用覆盖位图判定"真的扫完一圈"。
    lidar_sweep_azimuth: list = field(default_factory=list)
    # 本次累积跨过了几个旋转窗口；超过上限就按现有覆盖发布，避免稀疏场景永久不发布。
    lidar_sweep_windows: int = 0
    # 最近一次发布出去的整圈统计（片数 / 覆盖扇区 / 是否完整），随 /api/lidar 返回。
    lidar_sweep_report: dict | None = None
    state_lock: threading.RLock = field(default_factory=threading.RLock)
    # 连接生命周期锁：串行化 connect/disconnect，避免 CARLA 崩溃时
    # 多线程（HTTP/重连守护/AI闭环）并发读写 state.client/state.world 竞态。
    connection_lock: threading.Lock = field(default_factory=threading.Lock)
    session_world_id: Any | None = None
    resume_failed: bool = False


state = CarlaState()


def _exam_durable_admission(_owner_id):
    """No engine writes; unresolved exam custody also blocks legacy admissions."""
    configured = bool(os.getenv("AW_HIL_LOCAL_EXAM_REVISION") or any(
        key.startswith("AW_HIL_EXAM_ARCHIVE_") for key in os.environ))
    if not configured:
        return  # Explicit legacy-only deployments have no exam archive port.
    from application.runtime.exam_clients import ExamArchiveClient, require_unreserved_exam_world
    from application.runtime.mutation_gate import MutationDenied
    archive = None
    try:
        client = state.client
        if client is None:
            if carla is None:
                raise RuntimeError("native world reader unavailable")
            client = carla.Client(CARLA_HOST, CARLA_PORT)
            client.set_timeout(10.)
        world = client.get_world()
        if state.world is not None and state.world.id != world.id:
            raise RuntimeError("cached native world identity changed; explicit reconciliation required")
        archive = ExamArchiveClient.from_environment()
        require_unreserved_exam_world(archive, str(world.id))
    except MutationDenied:
        raise
    except Exception as exc:
        raise MutationDenied("execution_admission_unavailable", "Cannot confirm native world/exam custody: " + type(exc).__name__) from exc
    finally:
        if archive is not None:
            archive.endpoint.close()


mutation_gate = MutationGate(
    lambda: (getattr(state.world, "id", None), getattr(state.ego, "id", None),
             id(state.world), id(state.ego), id(state.camera), id(state.collision_sensor), state.lidar_generation,
             tuple(sorted((kind, getattr(actor, "id", None), id(actor))
                          for kind, actor in list(state.sensor_actors.items())))),
    persistent_control=lambda: bool(state.autopilot_enabled or state.ai_loop.get("enabled")),
    safety_state=lambda: state.emergency_stop_active,
    keyboard_active=lambda: keyboard_control.active,
    keyboard_collision_override=lambda: manual_collision_takeover_allowed(),
    admission_guard=lambda owner: _exam_durable_admission(owner),
)
_pipeline_metrics = LatencyMetrics()
_traffic_light_geometry = TrafficLightGeometry()
_road_map_cache = RoadMapCache()
_camera_geometry = CameraGeometry()
_sensor_telemetry = SensorTelemetry()
lidar_processing.bind(state=state, _sensor_telemetry=_sensor_telemetry,
                      _vectorized_lidar_decode=_vectorized_lidar_decode,
                      _pipeline_metrics=_pipeline_metrics)
_connection_health = ConnectionHealth()
_proximity_sensor = ProximitySensor()


def _camera_endpoint():
    # A standalone S1 release has no model or inference worker. No implicit
    # fallback to a local model on a network or configuration failure.
    packaged = (_SERVICE / "cluster_runtime").is_dir()
    mode = os.environ.get("AW_HIL_CAMERA_MODE", "remote" if packaged else "local")
    if mode == "local" and not packaged:
        return None
    if mode != "remote":
        raise ValueError("A packaged gateway requires remote camera inference")
    from cluster_runtime.transport import Endpoint
    return Endpoint.from_env("AW_HIL_ALGORITHM")


_camera_detector = CameraDetector(remote=_camera_endpoint, model_profile=os.environ.get('AISTAR_CAMERA_MODEL', 'yolox_s'),
    intra_op_threads=int(os.environ.get('AISTAR_CAMERA_INTRA_THREADS', '4')), max_hz=5)
_live_video_encoder = LiveVideoEncoder(on_result=lambda result, jpeg: publish_live_video(result, jpeg))
_realtime_cache = LatestSnapshotCache(lambda: realtime_status_snapshot(),
    read_telemetry=lambda: latest_sensor_telemetry_snapshot(), duration_clock=time.perf_counter)
_fast_vehicle_cache = LatestSnapshotCache(lambda: fast_vehicle_snapshot(),
    interval=0.05, deduplicate_frame=True, duration_clock=time.perf_counter)
_reconnect_stop = threading.Event()
_reconnect_thread = None
carla_queue: queue.Queue[tuple[dict, Callable[[], dict]]] = queue.Queue()


def get_ego_vehicle():
    return state.ego


def set_ego_vehicle(actor):
    state.ego = actor
    refresh = globals().get("refresh_derived_sensors")
    if refresh is not None:
        refresh()


def refresh_derived_sensors():
    """Bind geometric queries to the exact current world/ego, with no spawn."""
    sensor = globals().get("_proximity_sensor")
    if sensor is not None:
        sensor.bind(state.world, state.ego)
        sensor.start()


def invalidate_derived_sensors():
    sensor = globals().get("_proximity_sensor")
    if sensor is not None:
        sensor.invalidate()
    detector = globals().get("_camera_detector")
    if detector is not None:
        detector.set_source(None)


def append_runtime_actor(actor):
    state.actors.append(actor)


def set_autopilot_enabled(enabled: bool):
    state.autopilot_enabled = enabled


def get_autopilot_enabled():
    return state.autopilot_enabled


def set_last_error(message: str | None):
    state.last_error = message


def get_last_frame():
    return _live_video_encoder.jpeg()


def get_h264_chunk(subscription=None) -> bytes | None:
    return _live_video_encoder.h264_chunk(subscription)


def subscribe_video(kind):
    return _live_video_encoder.subscribe(kind)


def unsubscribe_video(subscription):
    _live_video_encoder.unsubscribe(subscription)


def register_sensor_telemetry(sensor_type, actor, parent, *, requires_ego=True):
    """Registration uses local Actor attributes, never a second engine listener."""
    token = _sensor_telemetry.register(sensor_type, actor.id, parent.id if parent else None,
                                      getattr(actor, "attributes", {}), requires_ego=requires_ego)
    if sensor_type == "camera":
        state.camera_view_registration = (str(getattr(state.world, "id", "")), token)
    detector = globals().get("_camera_detector")
    if sensor_type == "camera" and detector is not None:
        detector.set_source(token)
    return token


def camera_view_source():
    """Read the mount registered for the current world without any native lookup."""
    registration = getattr(state, "camera_view_registration", None)
    if not registration or state.world is None:
        return None
    world_id, token = registration
    if (world_id != str(state.world.id) or not telemetry_source_matches("camera", token)
            or (not token[3] and state.ego is not None)):
        return None
    return registration


def telemetry_source_matches(sensor_type, source):
    actor = state.camera if sensor_type == "camera" else state.sensor_actors.get(sensor_type)
    if actor is None or actor.id != source[0] or not _sensor_telemetry.accepts(sensor_type, source):
        return False
    if source[3]:
        return state.ego is not None and state.ego.id == source[1]
    return state.camera_anchor is not None and state.camera_anchor.id == source[1]


def sensor_telemetry_callback(sensor_type, data, source):
    if telemetry_source_matches(sensor_type, source):
        if sensor_type == "radar":
            record_raw_sensor(sensor_type, data, source)
        _sensor_telemetry.record(sensor_type, source, data)


def record_raw_sensor(kind, measurement, token, payload_source=None):
    archive = globals().get("raw_sensor_archive")
    live = globals().get("live_sensor_frames")
    archive_active = archive is not None and archive.active
    live_active = kind in {"lidar", "radar"} and live is not None and live.active
    if not (archive_active or live_active) or not token[3]:
        return
    try:
        world_id = str(getattr(state.world, "id", ""))
        if not telemetry_source_matches(kind, token):
            return
        metadata = {"format": {"camera": "carla-camera-bgra8", "lidar": "carla-lidar-xyzi-f32le",
                               "radar": "carla-radar-velocity-azimuth-altitude-depth-f32le"}[kind]}
        if kind == "camera":
            metadata.update(width=measurement.width, height=measurement.height)
        if kind == "lidar":
            metadata["horizontalAngleRad"] = measurement.horizontal_angle
        transform = getattr(measurement, "transform", None)
        if transform is not None:
            location, rotation = transform.location, transform.rotation
            metadata["transform"] = [location.x, location.y, location.z, rotation.pitch, rotation.yaw, rotation.roll]
        payload = (payload_source.raw_data if kind == "camera" else payload_source
                   ) if payload_source is not None else measurement.raw_data
        identity = (world_id, *token[:3])
        if live_active:
            live.ingest(kind, identity, measurement.frame, measurement.timestamp, payload, metadata)
        if archive_active:
            archive.ingest(kind, identity, measurement.frame, measurement.timestamp, payload, metadata)
    except Exception as exc:
        log_backend_exception(f"record_raw_sensor:{kind}", exc)


def sensor_telemetry_snapshot(connected=None, *, session_only=False):
    """Read compact cached summaries only: no sensor/scene mutation or RPC."""
    actor_ids = {kind: actor.id for kind, actor in list(state.sensor_actors.items()) if actor is not None}
    if state.camera is not None:
        actor_ids["camera"] = state.camera.id
    if connected is None:
        runtime = runtime_status()
        health = globals().get("connection_health_snapshot")
        connected = (health(runtime)["connected"] if health is not None else
                     state.world is not None and runtime.get("rpc_port_open", False))
    connected = bool(connected and state.phase not in {"等待 CARLA 重启", "连接失败", "未启动", "自动重连"})
    return _sensor_telemetry.snapshot(configs=state.sensors, actor_ids=actor_ids,
                                      ego_id=state.ego.id if state.ego is not None else None,
                                      connected=connected, session_only=session_only)


def latest_sensor_telemetry_snapshot(*, session_only=False):
    """Callback-only current readings; safe on a WS/API cache read.

    The world collector still owns runtime/engine probes. Reading sensor
    summaries must neither wait for that collector nor issue a second probe.
    """
    runtime = getattr(state, "runtime_cache", {})
    connected = connection_health_snapshot(runtime, include_sensors=False)["connected"]
    result = sensor_telemetry_snapshot(connected=connected, session_only=session_only)
    proximity = globals().get("_proximity_sensor")
    if proximity is not None:
        item = proximity.read(session_only=session_only)
        if not connected or state.ego is None or item.get("parent_id") != state.ego.id:
            item.update(status="not_connected", values={}, age_ms=None, frame=None,
                        message="等待当前车辆近距测距")
        result["sensors"]["ultrasonic"] = item
    return result


def sensor_channel_snapshot(*, session_only=False):
    """Only bounded local caches; safe to send at 4 Hz without engine RPC."""
    world, ego, camera = state.world, state.ego, state.camera
    runtime = getattr(state, "runtime_cache", {})
    health = connection_health_snapshot(runtime, include_sensors=False, expected_world=world)
    rpc_connected = health["connected"]
    active = bool(world is not None and ego is not None and rpc_connected)
    camera_source = camera_view_source() if rpc_connected else None
    mount = camera_source[1] if camera_source else None
    cache = globals().get("_fast_vehicle_cache") or globals().get("_realtime_cache")
    vehicle = cache.read_vehicle() if cache is not None else None
    if vehicle is not None:
        current_world_id = str(getattr(world, "id", ""))
        vehicle.setdefault("world_id", current_world_id)
        cached_ego = vehicle.get("ego") or {}
        if (not active or vehicle.get("world_id") != current_world_id or
                cached_ego.get("id") != getattr(ego, "id", None)):
            vehicle.update(connected=False, ego=None)
    result = {"sensor_session": {"world_id": str(getattr(world, "id", "")),
                "ego_id": getattr(ego, "id", None), "camera_id": getattr(camera, "id", None),
                "camera_parent_id": mount[1] if mount else None,
                "camera_generation": mount[2] if mount else None,
                "camera_mode": ("ego" if mount[3] else "spectator") if mount else None,
                "active": active,
                "observed_at": time.time()},
            "engine_health": {**health, "world_id": str(getattr(world, "id", "")),
                "observed_at": time.time(), "source": "local_connection_health"},
            "vehicle_status": vehicle,
            "sensor_telemetry": latest_sensor_telemetry_snapshot(session_only=session_only),
            "camera_detection": _camera_detector.snapshot(session_only=session_only)}
    if (state.world is not world or state.ego is not ego or state.camera is not camera
            or (rpc_connected and camera_view_source() != camera_source)):
        raise ValueError("Sensor channel source changed during collection")
    return result


@mutation_gate.protect
def configure_stream_value(preset: str):
    requested = dict(STREAM_PRESETS.get(preset, STREAM_PRESETS[DEFAULT_STREAM_PRESET]))
    if state.world is not None:
        operation = submit_carla_operation(
            "stream", "重建相机视频流", lambda: apply_stream_config(requested))
        return {**operation, "stream": requested}
    return apply_stream_config(requested)


@mutation_gate.protect
def apply_stream_config(requested: dict):
    previous = state.stream_config
    world, ego = state.world, state.ego
    if requested == previous and (world is None or state.camera is not None):
        return {"ok": True, "stream": previous}
    if world is not None and not spawn_camera(attached=ego is not None, stream_config=requested):
        error = state.last_error or "相机重建失败"
        restored = state.world is world and state.ego is ego and state.camera is not None
        if not restored and state.world is world and state.ego is ego:
            restored = spawn_camera(attached=ego is not None)
        state.last_error = error
        return {"ok": False, "error": error, "stream": previous, "camera_restored": restored}
    state.stream_config = requested
    state.last_frame_time = 0.0
    state.frame_count = 0
    state.encoded_fps = 0.0
    state.fps_window_started = time.time()
    record_event("stream", f"视频流模式已设置为 {requested['preset']}", requested)
    return {"ok": True, "stream": requested}


def collision_source():
    return (id(state.world), id(state.ego), id(state.collision_sensor),
            getattr(state.world, "id", None), getattr(state.ego, "id", None), state.collision_generation)


def listen_to_ego_collisions(sensor):
    state.collision_generation = object()
    source = collision_source()
    sensor.listen(lambda event: ego_collision_callback(event, source))


COLLISION_STOP_PREFIX = "安全停车：被测车辆发生碰撞，目标="


def safety_status():
    active, reason = state.emergency_stop_active, state.emergency_stop_reason
    return {"emergency_stop": active, "reason": reason,
            "manual_takeover_allowed": manual_collision_takeover_allowed()
            and not mutation_gate.keyboard_safety_blocked()}


def manual_collision_takeover_allowed():
    return state.emergency_stop_active and state.emergency_stop_reason.startswith(COLLISION_STOP_PREFIX)


def record_manual_collision(source, other_type, actor_id, frame_id):
    observed_at = time.monotonic()
    key = (source, actor_id)
    with state.state_lock:
        previous = state.last_manual_collision
        if previous is not None and previous[0] == key and observed_at - previous[1] < 1.0:
            return
        state.last_manual_collision = (key, observed_at)
    record_event("collision", f"人工驾驶碰撞：目标={other_type}",
                 {"world_id": str(source[3]), "ego_id": source[4], "other_actor_id": actor_id,
                  "frame_id": frame_id, "control_mode": "manual_takeover"})


def apply_ego_emergency_brake(reason: str, source=None, actor_id: int | None = None, *, collision=None):
    """Stop and latch the current simulated ego unless manual takeover owns this collision."""
    if state.ego is None or carla is None:
        return {"ok": False, "error": "请先生成被测车辆"}
    ego = state.ego
    expected_source = source if source is not None else collision_source()
    try:
        # Reassertions of an existing latch still brake. They preserve its collision origin.
        keep_manual = keyboard_control.is_controlling if collision is not None else None
        if collision is None and reason == state.emergency_stop_reason and manual_collision_takeover_allowed():
            keep_manual = lambda: False
        with mutation_gate.safety(expected_source, read_source=collision_source,
                                  keep_manual_control=keep_manual) as brake:
            if not brake:
                other_type, frame_id = collision
                record_manual_collision(expected_source, other_type, actor_id, frame_id)
                return {"ok": True}
            if state.autopilot_enabled:
                ego.set_autopilot(False, state.traffic_manager_port)
                state.autopilot_enabled = False
            ego.apply_control(carla.VehicleControl(throttle=0.0, steer=0.0, brake=1.0, hand_brake=True))
            # A later contact cannot replace an independent stop's reason with
            # a collision reason eligible for manual takeover after a restart.
            if collision is not None and state.emergency_stop_active and not manual_collision_takeover_allowed():
                return {"ok": True, "reason": state.emergency_stop_reason}
            state.emergency_stop_active = True
            state.emergency_stop_reason = reason
            # 重新施加刹停时不要丢掉最初触发碰撞的 Actor，否则解除后没有宽限对象。
            if actor_id is not None:
                state.emergency_stop_actor = actor_id
            state.last_error = reason
            record_event("safety", reason, {"ego": actor_snapshot(state.ego)})
        logger.warning("被测车辆安全刹停：%s", reason)
        return {"ok": True, "reason": reason}
    except Exception as exc:
        log_backend_exception("apply_ego_emergency_brake", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


def ego_collision_callback(event, source=None):
    """Route owned collisions before evaluating the legacy safety policy."""

    try:
        if source is None or source != collision_source():
            return
        if collision_evidence.observe(event, source):
            return
        other_actor = getattr(event, "other_actor", None)
        other_type = getattr(other_actor, "type_id", "unknown")
        other_id = getattr(other_actor, "id", None)
        reason = COLLISION_STOP_PREFIX + other_type
        # 车辆还压着刚解除的那个 Actor 时，每一次细微移动都会重新上报碰撞。
        # 只对同一个 Actor 给脱困宽限，换一个目标撞上仍然立刻锁死。
        if other_id is not None and other_id == state.collision_release_actor \
                and time.monotonic() < state.collision_release_until:
            return
        apply_ego_emergency_brake(reason, source=source, actor_id=other_id,
                                  collision=(other_type, getattr(event, "frame", None)))
    except Exception as exc:
        log_backend_exception("ego_collision_callback", exc)


@mutation_gate.protect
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
        state.collision_sensor = sensor
        listen_to_ego_collisions(sensor)
        state.actors.append(sensor)
        return True
    except Exception as exc:
        log_backend_exception("attach_ego_collision_sensor", exc)
        state.last_error = f"碰撞传感器挂载失败：{exc}"
        return False


def ensure_camera_operation():
    if state.world is not None and state.camera is None:
        with mutation_gate.legacy():
            submit_carla_operation("camera", "创建相机视频流", lambda: {"ok": spawn_camera(attached=state.ego is not None)})


@mutation_gate.protect
def configure_sensor_value(item: dict):
    sensor_type = item["sensor_type"]
    if sensor_type == "radar" and "fps" not in item:
        previous_fps = state.sensors.get(sensor_type, {}).get("fps")
        if previous_fps is not None:
            item = {**item, "fps": previous_fps}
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
        set_if_exists("fov", config.get("fov", state.stream_config.get("fov", 86)))
        set_if_exists("sensor_tick", 1.0 / max(float(config.get("fps", state.stream_config.get("fps", 15))), 0.1))
    elif sensor_type == "lidar":
        set_if_exists("range", config.get("range", 80))
        set_if_exists("channels", config.get("channels", 128))
        set_if_exists("points_per_second", config.get("points_per_second", 560000))
        set_if_exists("rotation_frequency", config.get("fps", 10))
        if config.get("fov") is not None:
            set_if_exists("horizontal_fov", config["fov"])
        set_if_exists("noise_stddev", config.get("noise", 0.02))
    elif sensor_type == "radar":
        set_if_exists("horizontal_fov", config.get("fov", config.get("horizontal_fov", 35)))
        set_if_exists("vertical_fov", config.get("vertical_fov", 20))
        set_if_exists("range", config.get("range", 100))
        set_if_exists("sensor_tick", 1.0 / max(float(config.get("fps", 10)), 1.0))
    elif sensor_type in {"gnss", "imu"}:
        set_if_exists("sensor_tick", 1.0 / max(float(config.get("fps", 20)), 0.1))
        for name in ("noise_lat_stddev", "noise_lon_stddev", "noise_alt_stddev",
                     "noise_accel_stddev_x", "noise_accel_stddev_y", "noise_accel_stddev_z"):
            set_if_exists(name, config.get("noise", 0.01))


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


@mutation_gate.protect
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
        if config.get("fov") is not None:
            state.stream_config["fov"] = config["fov"]
        if config.get("fps") is not None:
            state.stream_config["fps"] = config["fps"]
        ok = spawn_camera(attached=state.ego is not None)
        return {"ok": ok, "sensor": config, "message": "相机流已按配置重建" if ok else state.last_error,
                "readback": dict(getattr(state.camera, "attributes", {}) or {}) if ok else {}}
    if state.ego is None:
        cleanup_sensor_actor(sensor_type)
        return {"ok": True, "pending": True, "sensor": config,
                "message": "等待被测车辆后挂载传感器"}
    blueprint_id = sensor_blueprint_id(sensor_type)
    if not blueprint_id:
        return {"ok": False, "error": f"不支持的传感器类型：{sensor_type}"}
    try:
        cleanup_sensor_actor(sensor_type)
        blueprint = world.get_blueprint_library().find(blueprint_id)
        configure_sensor_blueprint(blueprint, sensor_type, config)
        attach_to = state.ego
        transform = sensor_mount_transform(sensor_type)
        actor = world.spawn_actor(blueprint, transform, attach_to=attach_to)
        # Register before listen: CARLA may deliver the first frame immediately.
        state.sensor_actors[sensor_type] = actor
        state.actors.append(actor)
        register_telemetry = globals().get("register_sensor_telemetry")
        telemetry_source = register_telemetry(sensor_type, actor, attach_to) if register_telemetry else None
        if sensor_type == "lidar":
            with state.lidar_lock:
                source = (actor.id, attach_to.id, state.lidar_generation)
                state.lidar_source = source
            actor.listen(lambda data, source=source, telemetry_source=telemetry_source:
                         lidar_callback(data, *source, telemetry_source=telemetry_source))
        else:
            actor.listen(lambda data, kind=sensor_type, source=telemetry_source:
                         sensor_telemetry_callback(kind, data, source))
        return {"ok": True, "sensor": config, "actor": {"id": actor.id, "type": actor.type_id},
                "readback": dict(getattr(actor, "attributes", {}) or {})}
    except Exception as exc:
        cleanup_sensor_actor(sensor_type)
        telemetry = globals().get("_sensor_telemetry")
        if telemetry is not None:
            telemetry.mark_error(sensor_type, str(exc))
        log_backend_exception(f"apply_sensor_configuration({sensor_type})", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc), "sensor": config}


@mutation_gate.protect
def reattach_runtime_sensors():
    """Attach the existing enabled non-camera suite to the newly created ego."""
    if state.ego is None:
        return
    for sensor_type, config in list(state.sensors.items()):
        if sensor_type == "camera" or not config.get("enabled", True):
            continue
        result = apply_sensor_configuration(sensor_type)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or f"{sensor_type} 传感器挂载失败")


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


@mutation_gate.protect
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
                with mutation_gate.legacy() as ticket:
                    command = request_ai_control_command(state.ai_loop["endpoint"], build_ai_loop_payload())
                    mutation_gate.check_legacy(ticket)
                    if state.ai_loop_stop_event.is_set():
                        break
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


@mutation_gate.protect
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
    def stop():
        state.ai_loop_stop_event.set()
        state.ai_loop["enabled"] = False
    mutation_gate.cancel_legacy_loop(stop)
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


@mutation_gate.protect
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


@mutation_gate.protect(allow_safety=True)
def reset_world_value():
    world = ensure_world()
    if not world:
        return {"ok": False, "error": state.last_error}
    cleanup_all()
    spawn_camera(attached=False)
    mutation_gate.clear_safety()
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
    mutation_gate=mutation_gate,
    enforce_emergency_stop=lambda reason: apply_ego_emergency_brake(reason),
)


def keyboard_source():
    world, ego, connected_at = state.world, state.ego, state.connected_at
    if world is None or ego is None or connected_at is None:
        return None
    return str(world.id), ego.id, connected_at, id(world), id(ego)


def apply_keyboard_control(command):
    ego = state.ego
    source = keyboard_source()
    if ego is None or source is None or carla is None:
        raise MutationDenied("source_changed", "当前自车无法接收键盘控制。")
    if command.throttle > 0 or (command.brake == 0 and not command.hand_brake):
        frame = truth_frame_snapshot()
        sample = frame.find(ego.id) if frame is not None else None
        # A prior brake/release command may already have changed the reported
        # gear while the vehicle is still moving in the opposite direction.
        rolling_speed = None
        if sample is not None:
            velocity = sample.get_velocity()
            forward = sample.get_transform().get_forward_vector()
            rolling_speed = velocity.x * forward.x + velocity.y * forward.y + velocity.z * forward.z
        if rolling_speed is None or not math.isfinite(rolling_speed):
            if command.throttle > 0:
                command = ManualEgoVehicleControlCommand(0, command.steer, 1, reverse=command.reverse)
        elif abs(rolling_speed) > .35 and (rolling_speed < 0) != command.reverse:
            command = ManualEgoVehicleControlCommand(
                0, command.steer, 1 if command.throttle > 0 else 0, reverse=rolling_speed < 0)
    result = ego_vehicle_control_service.apply_manual_ego_vehicle_control(command, carla)
    # Collision braking can acquire priority during a native RPC. Ensure an
    # in-flight keyboard command cannot be the last write to the stopped actor.
    if mutation_gate.keyboard_safety_blocked() and keyboard_source() == source:
        apply_ego_emergency_brake(state.emergency_stop_reason or "安全停车已触发")
    if not result.ok:
        raise RuntimeError(result.error)


def keyboard_source_replaced(source):
    # Only used after a failed timeout brake. An unreachable server is unknown,
    # but a verified new world or removed Actor lets ordinary recovery proceed.
    client = state.client
    if client is None:
        return False
    try:
        world = client.get_world()
        return str(world.id) != source[0] or world.get_actor(source[1]) is None
    except Exception:
        return False


keyboard_control = KeyboardControl(
    mutation_gate, keyboard_source, apply_keyboard_control,
    can_drive=lambda: not state.ai_loop.get("enabled"),
    source_replaced=keyboard_source_replaced,
)
manual_traffic_monitor = ManualTrafficMonitor(
    lambda: (state.world, state.ego, carla), keyboard_control.observation_session,
    lambda event: record_event("manual-traffic-rule",
        {"red-stop-line": "人工驾驶红灯越过停止线", "wrong-turn": "人工驾驶未按车道规定转向"}[event["kind"]], event),
)
task_app_service = TaskAppService()
app = FastAPI(title="AI-STAR CARLA Web Console", version="0.2.0")


@app.exception_handler(MutationDenied)
async def mutation_denied_response(request, exc):
    return JSONResponse({"ok": False, "code": exc.code, "error": str(exc)}, status_code=exc.status)


@app.on_event("startup")
def startup_auto_start_carla():
    global _reconnect_thread
    runtime_host.open()
    if engine_execution_service.unreconciled_owner is not None:
        logger.error("网关异常退出后仍有未对账的世界持有记录，禁止自动接管。请核对执行状态。")
        return
    keyboard_control.start()
    manual_traffic_monitor.start()
    _camera_detector.start()
    _fast_vehicle_cache.start()
    resume_file = os.environ.get("AISTAR_RESUME_SESSION_FILE")
    if resume_file and not resume_existing_session(Path(resume_file)):
        realtime_gateway.start_realtime_gateway()
        return
    refresh_derived_sensors()
    realtime_gateway.start_realtime_gateway()
    auto_start_carla_after_backend_start()
    if _reconnect_thread is None or not _reconnect_thread.is_alive():
        _reconnect_stop.clear()
        _reconnect_thread = threading.Thread(target=carla_reconnect_guard_loop,
            name="carla-reconnect-guard", daemon=True)
        _reconnect_thread.start()


@app.on_event("shutdown")
def shutdown_carla_reconnect_guard():
    # Never destroy the engine's world merely because the API is stopping.
    _reconnect_stop.set()
    manual_traffic_monitor.close()
    keyboard_control.close()
    participant_plans.close()
    realtime_gateway.stop_realtime_gateway()
    raw_sensor_archive.shutdown()
    live_sensor_frames.close()
    _fast_vehicle_cache.stop()
    _proximity_sensor.stop()
    _camera_detector.stop()
    _live_video_encoder.stop()
    if _reconnect_thread is not None:
        _reconnect_thread.join(timeout=0.2)
    runtime_host.close()


ego_vehicle_controller.configure_dependencies(EgoVehicleControllerDependencies(
    ego_vehicle_control_service=ego_vehicle_control_service,
    get_carla_module=lambda: carla,
    get_ego_vehicle=get_ego_vehicle,
    is_ego_vehicle_autopilot_enabled=get_autopilot_enabled,
    get_traffic_manager_port=lambda: state.traffic_manager_port,
    set_last_error=set_last_error,
    build_actor_snapshot=lambda actor: actor_snapshot(actor),
    submit_keyboard=keyboard_control.submit,
))
app.include_router(ego_vehicle_controller.router)


def read_ego_spawn_state():
    return {
        "world": state.world, "connectedAt": state.connected_at,
        "controlled": bool(state.autopilot_enabled or state.ai_loop.get("enabled")),
        "camera": state.camera, "anchor": state.camera_anchor, "collision": state.collision_sensor,
        "actorIds": frozenset(actor.id for actor in state.actors),
        "sensors": dict(state.sensor_actors),
        "enabled": {kind: sensor_blueprint_id(kind) for kind, config in state.sensors.items()
                    if kind != "camera" and config.get("enabled", True)},
    }


def rollback_ego_spawn(ego, before):
    """Remove only this creation's native actors and listeners, then verify absence."""
    world = before["world"]
    if (state.world is not world or state.connected_at != before["connectedAt"]
            or (state.ego is not None and state.ego is not ego)):
        raise RuntimeError("车辆来源已变化，无法安全回滚")
    owned = {ego.id}
    for actor in [state.camera, state.collision_sensor, *state.sensor_actors.values()]:
        if actor is None or actor is before["camera"]:
            continue
        if not actor.parent or actor.parent.id != ego.id:
            raise RuntimeError("检测到非本次事务的设备，拒绝删除")
        owned.add(actor.id)
    # A failed native listener may already have dropped its registry entry.
    owned.update(actor.id for actor in state.actors if actor.id not in before["actorIds"])
    for actor in world.get_actors().filter("sensor.*"):
        if actor.parent and actor.parent.id == ego.id and actor.id not in owned:
            raise RuntimeError("自车上存在归属不明的传感器，拒绝跨事务清理")
    if state.camera is not None and state.camera is not before["camera"]:
        cleanup_camera()
    cleanup_sensor_actors()
    cleanup_actor(state.collision_sensor)
    state.collision_sensor = state.collision_generation = None
    cleanup_actor(ego)
    state.actors[:] = [item for item in state.actors if item.id not in owned]
    set_ego_vehicle(None)
    if any(world.get_actor(actor_id) is not None for actor_id in owned):
        raise RuntimeError("原生自车或传感器清理未确认")
    if before["camera"] is not None and state.camera is None:
        if not spawn_camera(attached=False):
            raise RuntimeError("观察相机恢复失败")
    if before["camera"] is not None:
        camera = world.get_actor(state.camera.id)
        if (camera is None or not camera.is_alive or sensor_listener_state(state.camera) is not True
                or not camera.parent or camera.parent.id != state.camera_anchor.id):
            raise RuntimeError("观察相机恢复回读失败")
    checkpoint_session()


task_controller.configure_dependencies(TaskControllerDependencies(
    task_service=task_app_service,
    ensure_world=lambda: ensure_world(),
    current_world=lambda: state.world,
    get_carla_module=lambda: carla,
    get_ego_vehicle=get_ego_vehicle,
    set_ego_vehicle=set_ego_vehicle,
    read_spawn_state=read_ego_spawn_state,
    rollback_spawn=rollback_ego_spawn,
    checkpoint_session=lambda: checkpoint_session(),
    append_actor=append_runtime_actor,
    cleanup_actor=lambda actor: cleanup_actor(actor),
    cleanup_scenario_actors=lambda: cleanup_scenario_actors(),
    attach_ego_collision_sensor=attach_ego_collision_sensor,
    reattach_runtime_sensors=reattach_runtime_sensors,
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
    mutation_gate=mutation_gate,
))
app.include_router(task_controller.router)
runtime_controller.configure_dependencies(RuntimeControllerDependencies(
    status_snapshot=lambda: _realtime_cache.read(),
    status_full_snapshot=lambda: status_snapshot(True),
    runtime_status=lambda: runtime_status(),
    server_version=lambda: client.get_server_version() if (client := state.client) is not None else None,
    start_runtime=lambda: start_carla_runtime(),
    stop_runtime=lambda: stop_carla_runtime(),
    restart_runtime=lambda: restart_carla_runtime(),
    submit_connect=lambda: submit_carla_operation("connect", "连接 CARLA 世界并创建摄像机", lambda: connect_sync(timeout=30)),
))
app.include_router(runtime_controller.router)
_execution_key = os.environ.get("AW_HIL_CARLA_EXECUTION_KEY", "")
_execution_enabled = os.environ.get("AISTAR_ENABLE_RUN_EXECUTION", "0") == "1" and valid_execution_key(_execution_key)
engine_session_service = EngineSessionService(read_channel=lambda: sensor_channel_snapshot(session_only=True),
    execution_status=lambda: engine_execution_service.capability_status())
participant_plans = ParticipantPlans(mutation_gate, engine_session_service.gateway_id,
    lambda: (state.world, state.ego, state.camera),
    CarlaParticipantAdapter(carla, lambda: get_traffic_manager(), lambda: state.traffic_manager_port),
    existing_traffic_manager=lambda: state.traffic_manager)
app.include_router(participant_router(participant_plans))


def authoring_runtime_handles():
    """Same existing client/world; no connection or collection on this read."""
    return {"world": state.world, "client": state.client, "ego": state.ego, "camera": state.camera,
            "cameraAnchor": state.camera_anchor, "collisionSensor": state.collision_sensor,
            "sensors": {**state.sensor_actors, **({"camera": state.camera} if state.camera is not None else {})},
            "controlsActive": bool(state.autopilot_enabled or state.ai_loop.get("enabled") or keyboard_control.active)}


def authoring_local_identity():
    current = engine_session_service.snapshot()
    return {key: current[key] for key in ("gatewayId", "source", "sensors")}


def adopt_authoring_handles(stage, world, ego, sensors, collision):
    """Durable handoff callback: local caches/handles only, never native RPC."""
    with state.connection_lock:
        if stage == "streams-retired":
            return
        if stage == "world-loaded":
            discard_previous_world_session()
            state.world, state.session_world_id = world, world.id
            state.connected_at = time.time()
            state.resume_failed = False
            state.last_error = None
            _connection_health.clear()
            _connection_health.observe_rpc(True, world_id=world.id)
        elif stage == "ego-created":
            state.ego = ego
            state.actors.append(ego)
        elif stage == "sensors-created":
            state.camera = sensors.get("camera")
            state.camera_anchor = None
            state.sensor_actors = {kind: actor for kind, actor in sensors.items() if kind != "camera"}
            state.collision_sensor = collision
            state.actors.extend(sensors.values())
            if collision is not None:
                state.actors.append(collision)
        elif stage == "actors-cleaned":
            discard_previous_world_session()
            state.world, state.session_world_id = world, world.id
            state.connected_at = time.time()
            _connection_health.observe_rpc(True, world_id=world.id)
        else:
            raise RuntimeError("未登记的制作身份交接阶段")


def authoring_sensor_specs(world, ego):
    """Use the gateway's existing native sensor suite; document edits stay blocked."""
    library = world.get_blueprint_library()
    specifications = []
    camera = library.find("sensor.camera.rgb")
    configure_sensor_blueprint(camera, "camera", state.sensors.get("camera", {}))
    specifications.append({"kind": "camera", "blueprint": camera, "mount": ego_follow_camera_transform()})
    for kind, config in sorted(state.sensors.items()):
        if kind == "camera" or not config.get("enabled", True):
            continue
        blueprint_id = sensor_blueprint_id(kind)
        if not blueprint_id:
            raise ExecutionError("authoring_sensor_unavailable", f"已有传感器{kind}没有原生适配")
        blueprint = library.find(blueprint_id)
        configure_sensor_blueprint(blueprint, kind, config)
        specifications.append({"kind": kind, "blueprint": blueprint, "mount": sensor_mount_transform(kind)})
    specifications.append({"kind": "collision", "blueprint": library.find("sensor.other.collision"),
                           "mount": carla.Transform()})
    return specifications


def register_authoring_sensor(kind, actor, ego, mount):
    """Register local callbacks; the backend owns listen/stop/destroy SDK writes."""
    if kind == "collision":
        generation = object()
        state.collision_generation = generation
        source = (id(state.world), id(ego), id(actor), state.world.id, ego.id, generation)
        return {"generation": None, "callback": lambda event: ego_collision_callback(event, source)}
    token = register_sensor_telemetry(kind, actor, ego)
    if kind == "camera":
        _camera_geometry.register_mount(actor, ego, mount, state.world.id)
        cache_camera_ego_exclusion(token, mount=mount, native_handles=(ego, actor, state.world))
        # The encoder is the already running shared adapter; no native listener here.
        callback = lambda image, source=token: camera_callback(image, source)
    elif kind == "lidar":
        with state.lidar_lock:
            source = (actor.id, ego.id, state.lidar_generation)
            state.lidar_source = source
        callback = lambda data, source=source, token=token: lidar_callback(data, *source, telemetry_source=token)
    else:
        callback = lambda data, kind=kind, token=token: sensor_telemetry_callback(kind, data, token)
    return {"generation": token[2], "callback": callback}


_content_pack_root = os.environ.get("AW_HIL_CARLA_CONTENT_PACK_ROOT", "").strip()
content_pack_backend = ContentPackBackend(read_runtime=authoring_runtime_handles, carla=carla,
    receipt_root=DATA_DIR / "content-pack-operations",
    pack_root=Path(_content_pack_root) if _content_pack_root else None,
    base_release=installed_base_release(CARLA_ROOT), platform="Windows" if os.name == "nt" else "Linux",
    owned_streams=lambda world: _owned_opendrive_streams(world))
authoring_backend = AuthoringBackend(carla=carla, read_runtime=authoring_runtime_handles,
    read_identity=authoring_local_identity, gateway_id=engine_session_service.gateway_id,
    gate=mutation_gate, read_ticket=lambda: engine_execution_service.read_ticket(),
    owned_streams=lambda world: _owned_opendrive_streams(world), adopt_local=adopt_authoring_handles,
    sensor_specs=authoring_sensor_specs, register_sensor=register_authoring_sensor,
    clear_local_sensors=lambda: _sensor_telemetry.clear(),
    baseline_factory=lambda world, actor, spec: authoring_pid_factory(CARLA_ROOT)(world, actor, spec),
    content_pack_capability=lambda: content_pack_backend.enabled)
carla_runtime_provider = CarlaRuntimeProvider(
    read_runtime=lambda: {"world": state.world, "ego": state.ego, "client": state.client,
        "collisionSensor": state.collision_sensor,
        "sensors": {**state.sensor_actors, **({"camera": state.camera} if state.camera is not None else {})}},
    read_session=engine_session_service.snapshot,
    gate=mutation_gate,
    read_ticket=lambda: engine_execution_service.read_ticket(),
    control_factory=lambda **values: carla.VehicleControl(**values),
    baseline_factory=lambda world, ego, snapshot: official_pid_factory(CARLA_ROOT)(world, ego, snapshot),
    settings_factory=lambda: carla.WorldSettings(),
    participants=participant_plans,
    traffic_backend=lambda: (carla, state.client.apply_batch_sync),
    raw_sensor_archive=raw_sensor_archive,
    live_sensor_frames=live_sensor_frames,
    collision_evidence=collision_evidence,
    read_collision_source=collision_source,
    authoring_backend=authoring_backend,
    content_pack_backend=content_pack_backend,
)
# One world, one active lease. A 240-step batch plus setup/stop fits
# 256 entries, with a second batch in the 512 native receipts. Both
# admission and command ledgers share the existing 2048 bound (4 × 512)
# for refusals and reconciliation. Completed generations are retired.
engine_execution_service = ExecutionService(engine_session_service.snapshot, carla_runtime_provider,
    mutation_gate, enabled=_execution_enabled, command_capacity=2048, kernel_options={"receipt_capacity": 512},
    owner_file=DATA_DIR / "execution-owner.json",
    read_preparation_session=authoring_backend.read_preparation_source,
    capture_preparation_source=authoring_backend.capture_preparation_source)
runtime_host = RuntimeHost(app, carla, mutation_gate, engine_session_service.gateway_id, CARLA_HOST, CARLA_PORT,
                           AUTO_START_CARLA, AUTO_CONNECT_CARLA)
opendrive_loads = OpenDriveLoads(engine_session_service.snapshot,
    lambda name, detail, job: submit_carla_operation(name, detail, job, require_idle=True),
    lambda expected, text, raw_sha, semantic_sha: generate_opendrive_operation(expected, text, raw_sha, semantic_sha))
app.include_router(create_engine_execution_router(engine_execution_service,
    execution_key=_execution_key, enabled=_execution_enabled, raw_archive=raw_archive_storage.reader,
    opendrive_loads=opendrive_loads))


def _exam_runtime():
    """Create an exam owner only on explicit authorized start, never on import."""
    from application.runtime.exam_clients import ExamAlgorithmClient, ExamArchiveClient, ExamCloudClient
    from application.runtime.exam_runtime import ExamRuntime
    if carla is None:
        raise RuntimeError("CARLA SDK unavailable")
    client = state.client or carla.Client(CARLA_HOST, CARLA_PORT)
    client.set_timeout(10.)
    require_carla_version(client)
    world = client.get_world()
    if state.world is not None and state.world.id != world.id:
        raise RuntimeError("gateway world source differs from native server")
    def optional(factory):
        try: return factory()
        except ValueError: return None
    return ExamRuntime(world, carla, mutation_gate, optional(ExamAlgorithmClient.from_environment),
                       optional(ExamArchiveClient.from_environment), owned_actor_ids=[actor.id for actor in state.actors],
                       read_world=lambda: client.get_world(),
                       traffic_controller_factory=authoring_pid_factory(CARLA_ROOT),native_version=client.get_server_version(),
                       cloud_client=optional(ExamCloudClient.from_environment),apply_batch=client.apply_batch_sync)


from interfaces.http.exam_controller import create_exam_router


def _exam_readiness():
    """Read real native and service identities without claiming a world or spawning."""
    runtime = _exam_runtime()
    try:
        if runtime.algorithms is None or runtime.archive is None:
            raise RuntimeError("独立算法或归档服务未配置")
        runtime.algorithms.endpoint.verify("algorithm-runtime", timeout=3.)
        runtime.archive.endpoint.verify("archive", timeout=3.)
        if runtime.cloud_client is not None:
            runtime.cloud_client.endpoint.verify("cloud-control", timeout=3.)
        source = runtime.native_source()
        actors = runtime.world.get_actors()
        occupants = [actor.id for actor in actors if actor.type_id.startswith(("vehicle.", "walker.", "sensor."))]
        return {"contractVersion": "aw-hil.exam-readiness/1", "ready": True,
                "configurationRevision": os.getenv("AW_HIL_LOCAL_EXAM_REVISION"),
                "worldId": source["worldId"], "serverVersion": source["serverVersion"],
                "mapName": source["mapName"], "worldIdle": not occupants and not runtime.world.get_settings().synchronous_mode,
                "existingActorCount": len(occupants), "productionAccepted": False}
    finally:
        for port in (runtime.algorithms, runtime.archive, runtime.cloud_client):
            endpoint = getattr(port, "endpoint", None)
            if endpoint is not None:
                endpoint.close()


app.include_router(create_exam_router(_exam_runtime, execution_key=_execution_key, enabled=_execution_enabled,
                                     readiness=_exam_readiness))
engine_session_controller.configure_dependencies(EngineSessionControllerDependencies(
    session_snapshot=engine_session_service.snapshot,
))
app.include_router(engine_session_controller.router)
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
    subscribe_video=subscribe_video,
    unsubscribe_video=unsubscribe_video,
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
    status_cache=_realtime_cache,
    sensor_telemetry_snapshot=lambda: sensor_channel_snapshot(),
    actors_snapshot=lambda: actors_snapshot(),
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
lidar_processing.bind(record_raw_sensor=record_raw_sensor,
                      log_backend_exception=log_backend_exception)


def set_phase(phase: str, detail: str = ""):
    with state.state_lock:
        state.phase = phase
        state.phase_detail = detail


def record_event(kind: str, message: str, payload: dict | None = None):
    # event_log 被多个线程（传感器回调、AI 闭环、HTTP）并发读写，必须加锁。
    with state.state_lock:
        item = {
            "id": f"evt-{now_ms()}-{len(state.event_log) + 1}",
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "kind": kind,
            "message": message,
            "payload": payload or {},
        }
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
    with state.state_lock:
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
        stream = {**state.stream_config, **(data.get("stream_config") or {})}
        # Keep older persisted settings and only allow the explicit 720p30 profile above 24 Hz.
        if (int(stream.get("width", 0)) > 2560 or
                ((int(stream.get("fps", 0)) > 24 or stream.get("preset") == "720p30") and
                 stream != STREAM_PRESETS["720p30"])):
            stream = dict(STREAM_PRESETS[DEFAULT_STREAM_PRESET])
        state.stream_config = stream
    except Exception as exc:
        state.last_error = f"读取平台状态失败：{exc}"


def submit_carla_operation(name: str, detail: str, func: Callable[[], dict], *, require_idle=False):
    ticket = mutation_gate.reserve(require_idle=True) if require_idle else mutation_gate.reserve()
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
        if require_idle and (state.operation_queue
                or state.operation is not None and state.operation.get("status") in {"queued", "running"}):
            raise MutationDenied("opendrive_world_busy", "Wait for the active CARLA operation to finish")
        state.operation_queue.append(op)
        op["queue_position"] = len(state.operation_queue)
        if state.operation is None or state.operation.get("status") not in {"queued", "running"}:
            state.operation = op
    set_phase("后台操作排队", detail)
    carla_queue.put((op, func, ticket))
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


def checkpoint_session():
    if _launcher_checkpoint.path:
        try:
            _launcher_checkpoint.update(state)
        except Exception as exc:
            logger.warning("Could not checkpoint the current CARLA session: %s", exc)


def carla_worker_loop():
    while True:
        op, func, ticket = carla_queue.get()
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
            with mutation_gate.queued(ticket, exclusive=op["name"] in {"stream", "opendrive"}):
                result = func()
                checkpoint_session()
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
                op["result"] = {"ok": False, "error": str(exc), "code": getattr(exc, "code", "operation_failed")}
                op["status"] = "cancelled" if isinstance(exc, MutationDenied) else "failed"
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
    # PowerShell 在中文 Windows 上默认按 GBK(cp936) 输出，而 Python 3.15 起
    # subprocess text=True 默认按 UTF-8 解码；字节对不上时会在 _readerthread 里抛
    # UnicodeDecodeError，线程直接死掉且不报错。这里必须显式约定编码：
    # 命令里先把控制台输出编码切成 UTF-8，Python 侧按 UTF-8 + replace 解码。
    command = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-Process | Where-Object { $_.ProcessName -like 'CarlaUnreal*' -or $_.ProcessName -like 'CarlaUE4*' } | "
        "Select-Object Id,ProcessName,Path | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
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
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH),
        ]

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        snapshot = kernel.CreateToolhelp32Snapshot
        snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        snapshot.restype = wintypes.HANDLE
        first, next_process = kernel.Process32FirstW, kernel.Process32NextW
        for step in (first, next_process):
            step.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
            step.restype = wintypes.BOOL
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        handle = snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
        if handle in (None, wintypes.HANDLE(-1).value):
            return []
        try:
            entry = ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
            rows = []
            valid = first(handle, ctypes.byref(entry))
            while valid:
                name = entry.szExeFile
                if name.lower().startswith(("carlaue4", "carlaunreal")):
                    rows.append({"pid": entry.th32ProcessID, "name": name, "path": None})
                valid = next_process(handle, ctypes.byref(entry))
            return rows
        finally:
            close(handle)
    except (AttributeError, OSError):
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


@mutation_gate.protect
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
        # 画质档位对外可见：前端只读展示，切换需要重启引擎（改配置再启动）。
        "render": CARLA_RENDER.as_dict(),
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
    invalidate = globals().get("invalidate_derived_sensors")
    if invalidate is not None:
        invalidate()
    had_session = state.world is not None or state.ego is not None or state.camera is not None
    cache = globals().get("_realtime_cache")
    if had_session and cache is not None:
        cache.invalidate("引擎会话已清理")
    fast_cache = globals().get("_fast_vehicle_cache")
    if had_session and fast_cache is not None:
        fast_cache.invalidate("引擎会话已清理")
    state.session_world_id = None
    monitor = globals().get("_connection_health")
    if monitor is not None:
        monitor.clear()
    telemetry = globals().get("_sensor_telemetry")
    if telemetry is not None:
        telemetry.clear()
    state.client = None
    state.world = None
    if had_session:
        _road_map_cache.clear()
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
    state.emergency_stop_actor = None
    state.collision_release_actor = None
    state.collision_release_until = 0.0
    state.fps_window_started = time.time()
    with state.frame_lock:
        state.last_frame = None
    with state.lidar_lock:
        state.lidar_points = []
        state.lidar_intensities = []
        state.lidar_raw_count = 0
        state.lidar_measurement_pose = None
        state.lidar_measurement_timestamp = None
        state.lidar_source = None
        state.lidar_generation += 1
        state.lidar_updated_at = 0.0
        state.lidar_frame = 0
    if not is_rpc_port_open(timeout=0.08):
        set_phase("未启动", "CARLA RPC 端口未开放")


def discard_previous_world_session():
    """Forget stale proxies without sending destroy RPCs to a new world.

    Actor IDs can be reused after a server restart. Destroying an old proxy
    after replacing state.world could therefore delete an unrelated new Actor.
    """
    invalidate = globals().get("invalidate_derived_sensors")
    if invalidate is not None:
        invalidate()
    cache = globals().get("_realtime_cache")
    if cache is not None:
        cache.invalidate("世界来源已改变，等待新状态")
    telemetry = globals().get("_sensor_telemetry")
    if telemetry is not None:
        telemetry.clear()
    invalidate = globals().get("invalidate_lidar_source")
    if invalidate is not None:
        invalidate()
    encoder = getattr(state, "h264_encoder", None)
    if encoder is not None:
        try:
            encoder.close()
        except Exception:
            pass
    for name in ("ego", "camera", "camera_anchor", "collision_sensor", "traffic_manager", "h264_encoder"):
        setattr(state, name, None)
    for name in ("actors", "scenario_actors", "sensor_actors"):
        collection = getattr(state, name, None)
        if collection is not None:
            collection.clear()
    for name, value in {"has_frame": False, "h264_enabled": False, "h264_codec": "",
                        "frozen_camera_frame": None, "last_frame_time": 0.0,
                        "frame_count": 0, "encoded_fps": 0.0, "autopilot_enabled": False,
                        "emergency_stop_active": False, "emergency_stop_reason": ""}.items():
        setattr(state, name, value)
    with state.frame_lock:
        state.last_frame = None
    packets = getattr(state, "h264_packet_queue", None)
    if packets is not None:
        while True:
            try:
                packets.get_nowait()
            except queue.Empty:
                break
    adapter = globals().get("traffic_manager_adapter")
    if adapter is not None:
        adapter.reset()
    cache = globals().get("_ACTOR_BOX_CACHE")
    if cache is not None:
        with _ACTOR_SIZE_LOCK:
            cache.clear()
    geometry = globals().get("CameraGeometry")
    if geometry is not None:
        globals()["_camera_geometry"] = geometry()
    geometry = globals().get("TrafficLightGeometry")
    if geometry is not None:
        globals()["_traffic_light_geometry"] = geometry()


def connection_health_snapshot(runtime=None, frame_snapshot=None, *, include_sensors=True, expected_world=None):
    """Read monitor state; callers may supply their already acquired frame."""
    runtime = runtime or getattr(state, "runtime_cache", {})
    monitor = globals().get("_connection_health")
    world = expected_world if expected_world is not None else state.world
    if expected_world is not None and state.world is not expected_world:
        raise ValueError("Connection health frame source changed during collection")
    if monitor is None:
        return {"connected": world is not None and runtime.get("rpc_port_open", False)}
    world_id = getattr(world, "id", None) if world is not None else None
    if frame_snapshot is not None:
        frame_world_id = getattr(frame_snapshot, "id", None)
        if frame_world_id is not None and frame_world_id != world_id:
            raise ValueError("Connection health snapshot episode does not match its world")
        monitor.observe_frame(getattr(frame_snapshot, "frame", None), world_id=world_id)
    telemetry = globals().get("_sensor_telemetry")
    sensor_statuses = {}
    if telemetry is not None and include_sensors:
        ids = {kind: actor.id for kind, actor in list(state.sensor_actors.items()) if actor is not None}
        if state.camera is not None:
            ids["camera"] = state.camera.id
        summary = telemetry.snapshot(configs=state.sensors, actor_ids=ids,
            ego_id=state.ego.id if state.ego is not None else None,
            connected=world is not None and runtime.get("rpc_port_open", False))
        sensor_statuses = {kind: item["status"] for kind, item in summary["sensors"].items()}
    return monitor.snapshot(transport_open=runtime.get("rpc_port_open", False),
        session_present=world is not None, world_id=world_id, sensor_statuses=sensor_statuses)


@mutation_gate.protect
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


@mutation_gate.protect(allow_safety=True)
def stop_carla_runtime():
    processes = carla_processes()
    try:
        cleanup_all()
    except Exception:
        clear_runtime_session()
    if os.name == "nt":
        # 按 PID 结束而不是按进程名：CARLA 1.0 真正干活的是 stub 派生出来的
        # CarlaUnreal-Win64-Shipping.exe，名字后缀不一样，只按名字匹配会漏掉，
        # 结果接口返回“已停止”但引擎还在监听 2000。taskkill /T 一并带走 stub
        # 和它派生的子进程；tasklist 兜底覆盖 PowerShell 探测超时的情况。
        targets = processes or carla_processes_fast()
        for item in targets:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(item["pid"])],
                           capture_output=True, timeout=8)
        if targets:
            time.sleep(0.8)
        remaining = carla_processes() or carla_processes_fast()
        if remaining or is_rpc_port_open(timeout=0.2):
            state.last_error = f"CARLA 进程仍在运行：{remaining or '端口 2000 仍在监听'}"
            return {"ok": False, "error": state.last_error, "runtime": runtime_status(force=True)}
        processes = targets
    clear_runtime_session()
    state.last_error = None
    set_phase("未启动", "CARLA 后台服务已停止")
    record_event("runtime", "CARLA 后台服务已停止", {"processes": processes})
    return {"ok": True, "message": "CARLA 后台服务已停止", "runtime": runtime_status(force=True)}


@mutation_gate.protect(allow_safety=True)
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
            "radar": {"sensor_type": "radar", "enabled": True, "noise": 0.02, "dropout": 0.0, "fault": "none"},
            "gnss": {"sensor_type": "gnss", "enabled": True, "noise": 0.01, "dropout": 0.0, "fault": "none"},
            "imu": {"sensor_type": "imu", "enabled": True, "noise": 0.01, "dropout": 0.0, "fault": "none"},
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
            {"id": "scenario-highway-follow", "name": "Highway follow", "map_name": "Town04_Opt", "weather": "ClearNoon", "vehicles": 4, "notes": "Following and braking"},
            {"id": "scenario-urban-intersection", "name": "Urban intersection", "map_name": "Town03_Opt", "weather": "CloudyNoon", "vehicles": 6, "notes": "Intersection interaction"},
            {"id": "scenario-hard-rain", "name": "Hard rain robustness", "map_name": "Town05_Opt", "weather": "HardRainNoon", "vehicles": 4, "notes": "Adverse weather"},
        ])


load_persistent_state()
ensure_defaults()
save_persistent_state()
threading.Thread(target=carla_worker_loop, name="carla-worker", daemon=True).start()


@mutation_gate.protect
def connect(timeout: float = 8.0):
    global carla
    with state.connection_lock:
        if getattr(state, "resume_failed", False):
            return False
        if carla is None:
            carla = load_carla_module()
        if carla is None:
            state.last_error = f"未找到 CARLA Python API。CARLA_ROOT={CARLA_ROOT}"
            set_phase("连接失败", state.last_error)
            return False
        # Connecting an already healthy session must not reconstruct sensors or
        # move the existing scene. Verify the server's current world identity:
        # an old proxy can still exist after an external load_world/restart.
        previous_world_id = getattr(state.world, "id", None) if state.world is not None else getattr(state, "session_world_id", None)
        if previous_world_id is not None:
            state.session_world_id = previous_world_id
        if state.client is not None and state.world is not None:
            try:
                require_carla_version(state.client)
                current_world = state.client.get_world()
                existing_world_id = getattr(state.world, "id", None)
                same_world = (existing_world_id is not None
                              and getattr(current_world, "id", None) == existing_world_id)
                if same_world:
                    state.world.get_settings()
            except Exception:
                same_world = False
            if same_world:
                monitor = globals().get("_connection_health")
                if monitor is not None:
                    monitor.observe_rpc(True, world_id=existing_world_id)
                state.last_error = None
                try:
                    camera_alive = state.camera is not None and state.camera.is_alive
                except Exception:
                    camera_alive = False
                if not camera_alive:
                    # Camera recovery is independent of ego/LiDAR lifecycle.
                    state.camera = None
                    ensure_camera()
                refresh = globals().get("refresh_derived_sensors")
                if refresh is not None:
                    refresh()
                return True
        try:
            set_phase("正在连接世界", f"连接 {CARLA_HOST}:{CARLA_PORT}")
            client = carla.Client(CARLA_HOST, CARLA_PORT)
            client.set_timeout(timeout)
            require_carla_version(client)
            state.client = client
            new_world = client.get_world()
            new_world_id = getattr(new_world, "id", None)
            if previous_world_id is not None and new_world_id != previous_world_id:
                discard = globals().get("discard_previous_world_session")
                if discard is not None:
                    discard()
                else:
                    # Minimal embedding compatibility; never carry stale Actors
                    # to a replacement world even without optional caches.
                    state.ego = state.camera = None
                    state.sensor_actors.clear()
            state.world = new_world
            refresh = globals().get("refresh_derived_sensors")
            if refresh is not None:
                refresh()
            state.session_world_id = new_world_id
            state.last_map = Path(state.world.get_map().name).stem
            state.last_maps = sorted({Path(item).stem for item in state.client.get_available_maps()})
            state.connected_at = time.time()
            state.last_error = None
            monitor = globals().get("_connection_health")
            if monitor is not None:
                monitor.observe_rpc(True, world_id=new_world_id)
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
            monitor = globals().get("_connection_health")
            if monitor is not None:
                monitor.observe_rpc(False, error=state.last_error)
            set_phase("连接失败", state.last_error)
            return False


def ensure_world(timeout: float = 2.0):
    if state.world is None:
        connect(timeout=timeout)
    return state.world


def _carla_connection_healthy() -> bool:
    """轻量探测 CARLA 连接是否仍存活（不发重请求，避免拖慢主流程）。"""
    monitor = globals().get("_connection_health")
    if state.world is None or state.client is None:
        if monitor is not None:
            monitor.observe_rpc(False, error="CARLA session is absent")
        return False
    try:
        # A replacement server may speak another CARLA protocol.
        require_carla_version(state.client)
        state.world.get_settings()
        if monitor is not None:
            monitor.observe_rpc(True, world_id=getattr(state.world, "id", None))
        return True
    except Exception as exc:
        if monitor is not None:
            monitor.observe_rpc(False, error=exc)
        return False


def carla_reconnect_guard_loop():
    """One guarded reconnect after consecutive RPC failures, without reset."""
    while not _reconnect_stop.wait(8.0):
        # 用户从未连接过（idle）时不主动连接，交给启动逻辑/手动操作。
        if state.world is None and state.connected_at is None:
            continue
        if _carla_connection_healthy():
            checkpoint_session()
            continue
        if not _connection_health.begin_reconnect():
            continue
        try:
            if not is_rpc_port_open(timeout=0.5):
                set_phase("等待 CARLA 重启", "连续 RPC 探测失败，等待服务恢复")
                continue
            logger.info("CARLA 连续 RPC 探测失败，自动重连中")
            set_phase("自动重连", "正在重新验证 CARLA 世界连接")
            ok = connect_sync(timeout=30).get("connected", False)
            if ok:
                logger.info("CARLA 自动重连成功")
                # 重连后恢复相机。
                ensure_camera_operation()
        except Exception as exc:
            logger.exception("CARLA 自动重连失败: %s", exc)
        finally:
            _connection_health.finish_reconnect()


@mutation_gate.protect
def cleanup_actor(actor):
    if actor is not None:
        try:
            actor.destroy()
        except Exception:
            pass


@mutation_gate.protect
def cleanup_camera():
    state.camera_view_registration = None
    detector = globals().get("_camera_detector")
    if detector is not None:
        detector.set_source(None)
    geometry_cache = globals().get("_camera_ego_exclusions")
    if geometry_cache is not None:
        geometry_cache.clear()
    telemetry = globals().get("_sensor_telemetry")
    if telemetry is not None:
        telemetry.invalidate("camera")
    camera, anchor = state.camera, state.camera_anchor
    cleanup_actor(camera)
    cleanup_actor(anchor)
    state.actors[:] = [actor for actor in state.actors if actor is not camera and actor is not anchor]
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


@mutation_gate.protect
def cleanup_sensor_actor(sensor_type: str):
    telemetry = globals().get("_sensor_telemetry")
    if telemetry is not None:
        telemetry.invalidate(sensor_type)
    if sensor_type == "lidar":
        invalidate_lidar_source()
    actor = state.sensor_actors.pop(sensor_type, None)
    cleanup_actor(actor)


@mutation_gate.protect
def cleanup_sensor_actors():
    for sensor_type in list(state.sensor_actors):
        cleanup_sensor_actor(sensor_type)


def camera_fault_config():
    return state.sensors.get("camera") or {}


def publish_live_video(result, jpeg):
    source = tuple(result.get("source") or ())
    if not source or not telemetry_source_matches("camera", source):
        return
    with state.frame_lock:
        if not _live_video_encoder.is_current(source, result.get("revision"), result.get("frame")):
            return
        if jpeg is not None:
            state.last_frame = jpeg
        state.h264_codec = result.get("codec") or ""
        state.h264_enabled = bool(state.h264_codec)
        state.encoded_fps = result.get("measured_hz") or 0.0
    if state.phase in {"等待摄像机帧", "相机创建中", "后台操作执行中"}:
        set_phase("摄像机流已就绪", "CARLA 摄像机图像正在推送")


def cache_camera_ego_exclusion(source, mount=None, *, native_handles=None):
    """Capture rigid local geometry once before listening, never per image.

    Resume recovery accepts cached transforms only if the client episode frame
    stays unchanged around both reads; otherwise self-exclusion is unavailable.
    """
    geometry = {"status": "unavailable", "source": list(source),
                "reason": "source-bound rigid ego geometry is unavailable"}
    try:
        ego, camera, world = ((state.ego, state.camera, state.world) if native_handles is None else native_handles)
        if (not source[3] or ego is None or camera is None or world is None or
                camera.id != source[0] or ego.id != source[1] or
                camera.parent is None or camera.parent.id != ego.id):
            raise ValueError("camera is not rigidly attached to the current ego")
        mount_data = pose_dict(mount) if mount is not None else None
        if mount_data is None:
            for _ in range(2):
                before = world.get_snapshot().frame
                camera_transform, ego_transform = camera.get_transform(), ego.get_transform()
                after = world.get_snapshot().frame
                if isinstance(before, int) and before == after:
                    mount_data = relative_camera_mount(camera_transform, ego_transform)
                    break
        if mount_data is None:
            raise ValueError("no same-episode camera/ego transforms available for rigid mount recovery")
        box = ego.bounding_box
        bbox = {**pose_dict(box), "extent": {key: float(getattr(box.extent, key)) for key in ("x", "y", "z")}}
        attributes = camera.attributes
        geometry = project_ego(source, bbox, mount_data, int(attributes["image_size_x"]),
                               int(attributes["image_size_y"]), float(attributes["fov"]))
        geometry["world_id"] = str(world.id)
    except Exception as exc:
        geometry["reason"] = str(exc)
        geometry["world_id"] = str(getattr(state.world, "id", ""))
    cache = globals().setdefault("_camera_ego_exclusions", {})
    cache[tuple(source)] = geometry
    while len(cache) > 16:
        cache.pop(next(iter(cache)))
    detector = globals().get("_camera_detector")
    setter = getattr(detector, "set_exclusion_geometry", None)
    if setter is not None:
        setter(source, geometry)
    return geometry


def camera_callback(image, telemetry_source=None, stream_config=None):
    started = time.perf_counter()
    shared_image = None
    encoder = globals().get("_live_video_encoder")
    try:
        if telemetry_source is not None:
            if not telemetry_source_matches("camera", telemetry_source):
                return
            _sensor_telemetry.record("camera", telemetry_source, image)
        shared_image = SharedCameraImage(image) if encoder is not None else image
        if telemetry_source is not None:
            record_raw_sensor("camera", image, telemetry_source, shared_image)
        config = camera_fault_config() if "camera_fault_config" in globals() else {}
        detector = globals().get("_camera_detector")
        if detector is not None and telemetry_source is not None:
            if not config.get("enabled", True) or config.get("fault", "none") != "none":
                detector.set_source(None)
            else:
                detector.set_source(telemetry_source)
                geometry = globals().get("_camera_ego_exclusions", {}).get(tuple(telemetry_source))
                setter = getattr(detector, "set_exclusion_geometry", None)
                if (setter is not None and geometry is not None and
                        geometry.get("world_id") == str(getattr(state.world, "id", ""))):
                    setter(telemetry_source, geometry)
                submit_image = getattr(detector, "submit_image", None)
                if submit_image is not None:
                    submit_image(shared_image, telemetry_source)
                else:
                    detector.submit(shared_image.raw_data, image.width, image.height, image.frame,
                                    image.timestamp, telemetry_source)
        state.has_frame = True
        if encoder is not None and telemetry_source is not None:
            encoder.set_source(telemetry_source)
            encoder.submit_image(shared_image, telemetry_source,
                                 state.stream_config if stream_config is None else stream_config, config)
    except Exception as exc:
        telemetry = globals().get("_sensor_telemetry")
        if telemetry is not None and telemetry_source is not None:
            telemetry.mark_error("camera", str(exc), telemetry_source)
        state.last_error = f"Camera frame error: {exc}"
    finally:
        if encoder is not None:
            encoder.record_metrics(callback_ms=(time.perf_counter()-started)*1000,
                                   camera_raw_ms=getattr(shared_image, "raw_read_ms", 0.))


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


def initialize_camera_encoder():
    # Native image conversion/encoding and codec probing belong to the worker.
    # The adapter keeps HTTP subscriptions alive across a camera replacement.
    _live_video_encoder.start()
    state.h264_encoder = _live_video_encoder
    state.h264_enabled = False
    state.h264_codec = ""


@mutation_gate.protect
def spawn_camera(attached: bool = False, *, stream_config: dict | None = None):
    world = ensure_world()
    if not world or carla is None:
        return False
    config = state.stream_config if stream_config is None else stream_config
    camera = anchor = None
    try:
        if stream_config is None:
            cleanup_camera()
        blueprint = world.get_blueprint_library().find("sensor.camera.rgb")
        blueprint.set_attribute("image_size_x", str(int(config.get("width", 960))))
        blueprint.set_attribute("image_size_y", str(int(config.get("height", 540))))
        blueprint.set_attribute("fov", str(int(config.get("fov", 86))))
        blueprint.set_attribute("sensor_tick", str(1.0 / max(float(config.get("fps", 15)), 1.0)))
        if attached and state.ego is not None:
            transform = ego_follow_camera_transform()
            parent = state.ego
            camera = world.spawn_actor(blueprint, transform, attach_to=parent)
        else:
            transform = spectator_transform()
            anchor = world.spawn_actor(world.get_blueprint_library().find("sensor.other.gnss"), transform)
            parent = anchor
            camera = world.spawn_actor(blueprint, carla.Transform(), attach_to=parent)
        if stream_config is not None:
            # A failed native switch leaves the previous camera and its listeners in place.
            cleanup_camera()
        state.camera, state.camera_anchor = camera, anchor
        if anchor is not None:
            state.actors.append(anchor)
        else:
            _camera_geometry.register_mount(camera, parent, transform, getattr(world, "id", id(world)))
        telemetry_source = register_sensor_telemetry("camera", camera, parent, requires_ego=anchor is None)
        capture_exclusion = globals().get("cache_camera_ego_exclusion")
        if capture_exclusion is not None:
            capture_exclusion(telemetry_source, mount=transform if anchor is None else None)
        camera.listen(lambda image, source=telemetry_source: camera_callback(image, source, config))
        state.actors.append(camera)
        initialize_camera_encoder()
        set_phase("等待摄像机帧", "摄像机已创建，等待第一帧图像")
        if stream_config is None:
            checkpoint_session()
        return True
    except Exception as exc:
        if camera is not None and state.camera is camera:
            cleanup_camera()
        else:
            cleanup_actor(camera)
            cleanup_actor(anchor)
        if state.camera is None:
            _sensor_telemetry.mark_error("camera", str(exc))
        state.last_error = f"相机生成失败：{exc}"
        return False


def ensure_camera():
    if state.world is None or carla is None:
        return False
    try:
        camera_alive = state.camera is not None and state.camera.is_alive
    except Exception:
        camera_alive = False
    if not camera_alive:
        return spawn_camera(attached=state.ego is not None)
    return True


@mutation_gate.protect
def resume_existing_session(manifest_path):
    """Explicitly rebind validated Actors after the former API owner stopped.

    No world load, Actor spawn/destroy, settings or sensor reconfiguration.
    A rejected handoff is terminal for this API process; it never falls back
    to automatic connection or a new spectator camera.
    """
    global carla
    with state.connection_lock:
        try:
            if manifest_path.stat().st_size > 65536:
                raise ValueError("Resume manifest exceeds 64 KiB")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if carla is None:
                carla = load_carla_module()
            if carla is None:
                raise RuntimeError("CARLA Python API is unavailable")
            client = carla.Client(CARLA_HOST, CARLA_PORT)
            client.set_timeout(5.0)
            require_carla_version(client)
            world = client.get_world()
            resolved = resolve_existing_session(world, manifest,
                sensor_configs=state.sensors, stream_config=state.stream_config)
            # Validate the server world again before committing local proxies.
            if client.get_world().id != manifest["world_id"]:
                raise ValueError("CARLA world changed during explicit resume")
            state.client, state.world = client, world
            state.session_world_id = world.id
            state.ego, state.camera = resolved["ego"], resolved["camera"]
            state.camera_anchor = resolved.get("camera_anchor")
            state.sensor_actors = dict(resolved["sensors"])
            state.collision_sensor = resolved["collision"]
            # Resume the source-bound control interlock before any listener is rebound.
            stop = manifest.get("safety_stop")
            if stop:
                state.emergency_stop_reason = stop["reason"]
                state.emergency_stop_actor = stop.get("actor_id")
                state.emergency_stop_active = True
            camera_parent = state.ego if state.ego is not None else state.camera_anchor
            state.actors = [camera_parent, state.camera, *state.sensor_actors.values()]
            if state.collision_sensor is not None:
                state.actors.append(state.collision_sensor)
            _sensor_telemetry.clear()
            invalidate_lidar_source()
            initialize_camera_encoder()
            token = (register_sensor_telemetry("camera", state.camera, state.ego) if state.ego is not None
                     else register_sensor_telemetry("camera", state.camera, state.camera_anchor, requires_ego=False))
            capture_exclusion = globals().get("cache_camera_ego_exclusion")
            if capture_exclusion is not None:
                capture_exclusion(token)
            state.camera.listen(lambda image, source=token: camera_callback(image, source))
            for kind, actor in state.sensor_actors.items():
                token = register_sensor_telemetry(kind, actor, state.ego)
                if kind == "lidar":
                    with state.lidar_lock:
                        source = (actor.id, state.ego.id, state.lidar_generation)
                        state.lidar_source = source
                    actor.listen(lambda data, source=source, token=token:
                                 lidar_callback(data, *source, telemetry_source=token))
                else:
                    actor.listen(lambda data, kind=kind, token=token:
                                 sensor_telemetry_callback(kind, data, token))
            if state.collision_sensor is not None:
                listen_to_ego_collisions(state.collision_sensor)
            state.connected_at = time.time()
            state.last_map = Path(world.get_map().name).stem
            state.last_maps = [state.last_map]
            state.last_error = state.emergency_stop_reason if getattr(state, "emergency_stop_active", False) else None
            state.resume_failed = False
            refresh = globals().get("refresh_derived_sensors")
            if refresh is not None:
                refresh()
            _connection_health.observe_rpc(True, world_id=world.id)
            set_phase("等待摄像机帧", "已接管原有车辆与传感器，等待首帧")
            logger.info("CARLA 显式会话接管完成: world=%s ego=%s", world.id, getattr(state.ego, "id", None))
            return True
        except Exception as exc:
            discard_previous_world_session()
            state.client = state.world = None
            state.resume_failed = True
            state.last_error = f"CARLA 会话接管失败，已阻止自动创建场景：{exc}"
            _connection_health.observe_rpc(False, error=state.last_error)
            set_phase("连接失败", state.last_error)
            log_backend_exception("resume_existing_session", exc)
            return False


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


@mutation_gate.protect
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


@mutation_gate.protect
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


@mutation_gate.protect
def run_parameterized_scenario(command: ParameterizedScenarioRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error or "CARLA 世界未连接"}
    task_controller.require_settled_spawn(world)
    try:
        if command.map_name and command.map_name != state.last_map:
            load_result = load_map_sync(LegacyLoadMapRequest(town=command.map_name))
            if not load_result.get("ok"):
                return load_result
            world = ensure_world()
        set_weather_value(command.weather)
        cleanup_scenario_actors()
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
        # spawn_vehicle already attached the enabled non-camera suite.
        spawn_camera(attached=True)
        scenario_record = {
            "id": f"scenario-run-{now_ms()}",
            "name": command.name,
            "map_name": command.map_name or state.last_map,
            "weather": command.weather,
            "friction": command.friction,
            "roadFriction": apply_road_mu(state.ego, command.friction),
            "entities": [item.model_dump() for item in entities],
            "actors": spawned,
        }
        state.scenarios.insert(0, scenario_record)
        state.scenarios[:] = state.scenarios[:100]
        record_event("environment", "路面 μ 已按等效换算逐轮写入轮胎倍率" if scenario_record["roadFriction"].get("applied") else "路面 μ 等效写入未生效，见回执", scenario_record["roadFriction"])
        record_event("scenario", f"参数化场景已生成：{command.name}，实体={len([item for item in spawned if item.get('ok')])}", scenario_record)
        save_persistent_state()
        state.last_error = None
        return {"ok": True, "scenario": scenario_record, "ego": actor_snapshot(state.ego), "actors": spawned}
    except Exception as exc:
        log_backend_exception("run_parameterized_scenario", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@mutation_gate.protect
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


@mutation_gate.protect
def cleanup_scenario_actors():
    for actor in list(state.scenario_actors):
        cleanup_actor(actor)
        if actor in state.actors:
            try:
                state.actors.remove(actor)
            except ValueError:
                pass
    state.scenario_actors.clear()


@mutation_gate.protect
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


from infrastructure.carla import snapshots as _snapshots
from infrastructure.carla.snapshots import (
    actor_snapshot,
    truth_frame_snapshot,
    truth_frame_metadata,
    truth_actor_snapshot,
    camera_geometry_snapshot,
    status_snapshot,
    actor_box_geometry,
    actor_box_size,
    detection_snapshot,
    fast_vehicle_snapshot,
    actors_snapshot,
    realtime_status_snapshot,
)
@app.get("/api/legacy/status")
def status():
    return _realtime_cache.read()


@app.get("/health")
async def business_health():
    """Business API liveness; never query the engine to answer this request."""
    return {"ok": True, "status_freshness": _realtime_cache.read_freshness(),
            "vehicle_freshness": _fast_vehicle_cache.read_freshness()}


@app.get("/api/diagnostics/realtime")
def realtime_diagnostics():
    """Bounded stage metrics, independent of full world/point/image payloads."""
    delivery_metrics = getattr(realtime_gateway, "realtime_delivery_metrics", lambda: {})
    media = globals().get("_live_video_encoder")
    media_metrics = getattr(media, "snapshot", lambda: {})
    return {"world_collector": _realtime_cache.diagnostics(),
            "vehicle_collector": _fast_vehicle_cache.diagnostics(),
            "delivery": delivery_metrics(), "video": media_metrics(),
            "pipeline": _pipeline_metrics.snapshot()}


@app.get("/api/legacy/status/full")
def status_full():
    return status_snapshot(include_world_details=True)


def lidar_points(after_scan: str | None = None):
    """返回传感器局部 XYZ 与逐点强度（CARLA：x 前向、y 右向、z 向上）。

    双屏 RViz 视图轮询本接口。无数据时返回 ok:false 而不是 500。
    points 保持三列兼容；intensities 与 points 按索引一一对应。
    """
    with state.lidar_lock:
        # Publishers replace both lists together and never mutate a published sweep.
        points = state.lidar_points
        intensities = state.lidar_intensities
        raw_count = state.lidar_raw_count
        measurement_pose = state.lidar_measurement_pose
        measurement_timestamp = state.lidar_measurement_timestamp
        source = state.lidar_source
        source_valid = source is not None and lidar_source_matches(source)
        updated_at = state.lidar_updated_at
        frame = state.lidar_frame
        sweep_report = dict(state.lidar_sweep_report) if state.lidar_sweep_report else None
        world, ego_actor = getattr(state, "world", None), state.ego
    if not source_valid:
        points = []
        intensities = []
        raw_count = 0
        measurement_pose = None
        measurement_timestamp = None
        sweep_report = None
    ego = actor_snapshot(ego_actor)
    cursor = None
    if source_valid and points and world is not None and ego and ego.get("id") == source[1]:
        cursor = ":".join(map(str, (engine_session_service.gateway_id, world.id, *source, frame)))
        if after_scan == cursor and measurement_pose is not None and ego.get("location"):
            # Preserve the viewer's orphan/geometry check even for an unchanged sweep.
            sensor, vehicle = measurement_pose["location"], ego["location"]
            tolerance = max(3, abs(ego.get("speed_mps") or 0) * 3)
            if math.hypot(sensor["x"] - vehicle["x"], sensor["y"] - vehicle["y"]) <= tolerance:
                with state.lidar_lock:
                    if state.world is world and state.ego is ego_actor and lidar_source_matches(source) and state.lidar_frame == frame:
                        return None
    # How old the published sweep is in simulation time. A whole revolution takes
    # ~0.11 s and the decode/publish pipeline adds its own latency, so the cloud
    # describes the world a moment before it arrives. Clients that place a scan in
    # the world need this, otherwise they anchor it on a pose the car had already
    # left and the whole cloud sits ~1 m ahead of where it belongs.
    measurement_age_s = None
    if measurement_timestamp is not None:
        snapshot, metadata_of = globals().get("truth_frame_snapshot"), globals().get("truth_frame_metadata")
        simulated = None
        if callable(snapshot) and callable(metadata_of):
            try:
                simulated = metadata_of(snapshot()).get("simulation_time")
            except Exception:
                simulated = None
        if simulated is not None:
            age = float(simulated) - float(measurement_timestamp)
            if -0.5 <= age <= 5.0:
                measurement_age_s = round(age, 3)
    payload = {
        "points": points, "intensities": intensities, "count": len(points),
        "raw_count": raw_count, "updated_at": updated_at, "frame": frame,
        "ego": ego,
        "metadata": {
            "coordinate_frame": "sensor", "handedness": "left",
            "axes": {"x": "forward", "y": "right", "z": "up"}, "units": "m",
            # Declares the existing sensor_mount_transform("lidar"); does not
            # change mounting or infer a measured ground height.
            "sensor_mount": {"x": 0.0, "y": 0.0, "z": 2.4,
                             "roll": 0.0, "pitch": 0.0, "yaw": 0.0},
            "measurement_pose": measurement_pose,
            "measurement_timestamp": measurement_timestamp,
            "measurement_age_s": measurement_age_s,
            "sensor_id": source[0] if source else None,
            "parent_actor_id": source[1] if source else None,
            "max_points": LIDAR_MAX_POINTS, "wire_points": LIDAR_WIRE_POINTS,
            "intensity_range": [0.0, 1.0],
            # 整圈是否扫完：complete=False 表示这一圈有扇区没有回波（分片被丢），
            # 前端只有 complete=True 时才用「整圈替换」语义，否则退回旧的多帧合并。
            "sweep": sweep_report,
        },
    }
    if cursor is not None:
        payload["metadata"]["scan_cursor"] = cursor
    if not points:
        error = "暂无激光雷达数据" if source_valid else "LiDAR 尚未挂载到当前被测车辆"
        return {"ok": False, "error": error, **payload}
    return {"ok": True, **payload}


@app.get("/api/lidar")
def lidar_points_response(after_scan: str | None = None):
    # This sync handler runs in FastAPI's worker pool. Do not pass the large
    # nested payload back to event-loop jsonable_encoder for another traversal.
    payload = lidar_points(after_scan)
    if payload is None:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return json_response(payload)


@app.get("/api/sensors/telemetry")
def sensors_telemetry():
    return globals().get("latest_sensor_telemetry_snapshot", sensor_telemetry_snapshot)()


@app.get("/api/camera/detection")
async def camera_detection():
    return _camera_detector.snapshot()


@app.get("/api/camera/frame.jpg")
async def camera_observer_frame(world_id: str, camera_id: int, parent_id: int, generation: int,
                                after_frame: int | None = None, wait_ms: int = 0):
    """Serve a current raw camera JPEG without creating any CARLA Actors or listeners."""
    headers = {"Cache-Control": "no-store"}
    registration = camera_view_source()
    if (not registration or registration[0] != world_id
            or registration[1][:3] != (camera_id, parent_id, generation)
            or not connection_health_snapshot(state.runtime_cache, include_sensors=False)["connected"]):
        return Response(status_code=409, headers=headers)
    if wait_ms > 0:
        packet = await _live_video_encoder.wait_snapshot_jpeg(registration[1], after_frame, wait_ms)
    else:
        packet = _live_video_encoder.snapshot_jpeg(registration[1])
    if (camera_view_source() != registration or (wait_ms > 0
            and not connection_health_snapshot(state.runtime_cache, include_sensors=False)["connected"])):
        return Response(status_code=409, headers=headers)
    if packet is None or (after_frame is not None and packet[0] <= after_frame):
        return Response(status_code=204, headers=headers)
    frame, jpeg = packet
    headers["X-AIStar-Frame"] = str(frame)
    return Response(content=jpeg, media_type="image/jpeg", headers=headers)


@app.get("/api/camera/detection/frame.jpg")
async def camera_detection_frame(frame: int, camera_id: int, generation: int,
                                 latest: bool = False, parent_id: int | None = None,
                                 world_id: str | None = None):
    # These methods only read a bounded local cache. Running them directly on
    # ASGI avoids two worker-pool handoffs behind busy sensor/native threads.
    headers = {"Cache-Control": "no-store"}
    if world_id is not None:
        registration = camera_view_source()
        if (not registration or registration[0] != world_id
                or registration[1][:3] != (camera_id, parent_id, generation)):
            return Response(status_code=409, headers=headers)
    if latest:
        current, jpeg = _camera_detector.frame_packet(frame, camera_id=camera_id,
            generation=generation, parent_id=parent_id, latest=True)
        if jpeg:
            metadata = json.dumps(current, ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":")).encode("utf-8")
            headers["X-AIStar-Detection"] = base64.b64encode(metadata).decode("ascii")
    else:
        current = _camera_detector.snapshot()
        jpeg = _camera_detector.preview(frame, camera_id=camera_id, generation=generation)
    if ((world_id is not None and camera_view_source() != registration)
            or current.get("camera_id") != camera_id or current.get("generation") != generation
            or (parent_id is not None and current.get("parent_id") != parent_id)):
        return Response(status_code=409)
    return Response(content=jpeg or b"", status_code=200 if jpeg else 404,
                    media_type="image/jpeg", headers=headers)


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
    world = state.world
    ego = state.ego
    if not world or carla is None or ego is None:
        return {
            "ok": False, "error": "CARLA 世界或自车未就绪",
            "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": [],
        }
    try:
        episode = world.id
        frame_snapshot = truth_frame_snapshot()
        ego_frame = frame_snapshot.find(ego.id) if frame_snapshot is not None else None
        if frame_snapshot is not None and ego_frame is None:
            return {"ok": False, "error": "当前世界帧中没有自车锚点",
                    "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": [],
                    **truth_frame_metadata(frame_snapshot)}
        ego_transform = ego_frame.get_transform() if ego_frame is not None else ego.get_transform()
        data = _road_map_cache.snapshot(world, ego_transform.location.x,
                                        ego_transform.location.y, ego_transform.rotation.yaw)

        data["ok"] = True
        data["world_id"] = str(episode)
        data["traffic_lights"] = _traffic_light_geometry.snapshot(world, ego_transform)
        data["ego_yaw"] = round(ego_transform.rotation.yaw, 2)
        data["ego"] = actor_snapshot(ego, transform=ego_transform,
            velocity=ego_frame.get_velocity() if ego_frame is not None else None)
        data.update(truth_frame_metadata(frame_snapshot))
        if state.world is not world or state.ego is not ego or world.id != episode:
            return {"ok": False, "error": "道路读取期间世界或自车已变化",
                    "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": []}
        return data
    except Exception as exc:
        log_backend_exception("lidar_road_geometry", exc)
        return {
            "ok": False, "error": str(exc),
            "surfaces": [], "markings": [], "crosswalks": [], "traffic_lights": [],
        }


@app.get("/api/lidar/road")
def lidar_road_response():
    return json_response(lidar_road_geometry())


@app.get("/api/manual-driving/traffic-review")
def manual_traffic_review():
    return JSONResponse(manual_traffic_monitor.snapshot(), headers={"Cache-Control": "no-store"})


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


from interfaces.http import jsonp_controller
from interfaces.http.jsonp_controller import (
    jsonp,
    jsonp_status,
    jsonp_platform,
    jsonp_connect,
    jsonp_spawn,
    jsonp_map,
    jsonp_reset,
    jsonp_weather,
    jsonp_autopilot,
    jsonp_control,
    jsonp_bsm,
    jsonp_ai,
    jsonp_sensor,
    jsonp_task,
    jsonp_scenario,
    jsonp_user,
    jsonp_stream,
    jsonp_runtime_status,
    jsonp_runtime_start,
    jsonp_runtime_stop,
    jsonp_runtime_restart,
)
jsonp_controller.bind(lambda name: globals()[name])
app.include_router(jsonp_controller.router)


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


@app.websocket("/legacy/ws")
async def websocket_endpoint(websocket: WebSocket):
    # Keep the historical URL without retaining a second, blocking world and
    # control implementation on the ASGI loop. JSON message types stay valid.
    await realtime_gateway.websocket_endpoint(websocket)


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
@mutation_gate.protect
def configure_stream(command: LegacyConfigureVideoStreamRequest):
    return configure_stream_value(command.preset)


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
    # Legacy endpoint shares the same explicit, cancellable subscription path.
    return peripheral_controller.camera_stream()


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
@mutation_gate.protect
def spawn_vehicle(command: LegacySpawnEgoVehicleRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error}
    task_controller.require_settled_spawn(world)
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
        cleanup_actor(state.ego)
        state.ego = None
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
        reattach_runtime_sensors()
        spawn_camera(attached=True)
        refresh = globals().get("refresh_derived_sensors")
        if refresh is not None:
            refresh()
        state.last_error = None
        return {"ok": True, "ego": actor_snapshot(ego)}
    except Exception as exc:
        log_backend_exception("spawn_vehicle", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/scenario/standard-road")
@mutation_gate.protect
def create_legacy_standard_road_scenario(command: LegacyCreateRoadTestScenarioRequest):
    world = ensure_world()
    if not world or carla is None:
        return {"ok": False, "error": state.last_error}
    task_controller.require_settled_spawn(world)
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
        record_event("scenario", "标准道路测试场景已生成：被测车辆前方100m内布置行人、障碍物、标志和NPC车辆", {"actors": spawned})
        state.last_error = None
        return {"ok": True, "ego": actor_snapshot(state.ego), "actors": spawned}
    except Exception as exc:
        log_backend_exception("create_legacy_standard_road_scenario", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/control")
@mutation_gate.protect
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
@mutation_gate.protect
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
@mutation_gate.protect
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
                state.ego.set_autopilot(False, state.traffic_manager_port)
            state.autopilot_enabled = False
        state.last_error = None
        return {"ok": True, "enabled": state.autopilot_enabled, "traffic_manager_port": state.traffic_manager_port}
    except Exception as exc:
        log_backend_exception("autopilot", exc)
        state.last_error = str(exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/legacy/weather")
@mutation_gate.protect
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


@mutation_gate.protect(allow_safety=True)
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


def _owned_opendrive_streams(current):
    """Collect only subscriptions created or explicitly resumed by this gateway.

    The spectator camera listens even when the ego-bound telemetry is empty.
    Its GNSS mount is just an anchor, never a subscription to retire.
    """
    camera_parent = state.ego if state.ego is not None else state.camera_anchor
    candidates = [("camera", state.camera, camera_parent, "sensor.camera.rgb")]
    candidates.extend((kind, actor, state.ego, sensor_blueprint_id(kind))
                      for kind, actor in state.sensor_actors.items())
    candidates.append(("collision", state.collision_sensor, state.ego, "sensor.other.collision"))
    registered = {id(actor) for actor in state.actors}
    streams, seen = [], set()
    for kind, actor, parent, model in candidates:
        if actor is None:
            continue
        # Membership by ID alone is insufficient: stop() operates on the
        # client subscription owned by the original Python sensor handle.
        native = current.get_actor(actor.id)
        if (not model or parent is None or id(actor) not in registered or id(parent) not in registered
                or actor.id in seen or actor.type_id != model or not actor.is_alive
                or native is None or not native.is_alive or native.id != actor.id or native.type_id != model
                or getattr(actor.parent, "id", None) != parent.id or getattr(native.parent, "id", None) != parent.id):
            raise ExecutionError("source_changed", f"Cannot verify {kind} subscription ownership before map change")
        seen.add(actor.id)
        listening = sensor_listener_state(actor)
        if listening is None:
            raise ExecutionError("opendrive_native_precheck_failed", f"Cannot read {kind} subscription state")
        if listening:
            streams.append(actor)
    return streams


def generate_opendrive_operation(expected, text, raw_sha, semantic_sha):
    """Called only by the exclusive world operation queue slot."""
    with state.connection_lock:
        world, client = state.world, state.client
        source = expected["source"]
        if (expected["gatewayId"] != engine_session_service.gateway_id
                or world is None or client is None or str(getattr(world, "id", None)) != source["worldId"]
                or getattr(state.ego, "id", None) != source["egoId"]
                or getattr(state.camera, "id", None) != source["cameraId"]):
            raise ExecutionError("source_changed", "Native world or actor source changed")
        if state.autopilot_enabled or state.ai_loop.get("enabled") or keyboard_control.active:
            raise ExecutionError("opendrive_world_busy", "Stop active driving controls before replacing the world")

        def adopt(new_world, map_name):
            discard_previous_world_session()
            state.world = new_world
            state.session_world_id = getattr(new_world, "id", None)
            state.last_map = map_name
            state.emergency_stop_actor = state.collision_release_actor = None
            state.collision_release_until = 0.
            state.connected_at = time.time() if new_world is not None else None
            _connection_health.clear()
            if new_world is None:
                state.client = None
                state.resume_failed = True
                state.last_error = "OpenDRIVE 加载结果未确认，已隔离旧世界"
                _connection_health.observe_rpc(False, error=state.last_error)
            else:
                state.resume_failed = False
                state.last_error = None
                _connection_health.observe_rpc(True, world_id=new_world.id)

        set_phase("地图加载中", "正在生成 OpenDRIVE 路网")
        result = replace_generated_world(client, world, text, raw_sha, semantic_sha, adopt,
                                         guard=mutation_gate.check_legacy_owner,
                                         prepare_streams=_owned_opendrive_streams)
        if result is not None:
            try:
                spawn_camera(attached=False)
            except Exception as exc:
                log_backend_exception("OpenDRIVE spectator camera", exc)
        return result


@app.post("/api/legacy/reset")
@mutation_gate.protect(allow_safety=True)
def reset_world():
    world = ensure_world()
    if not world:
        return {"ok": False, "error": state.last_error}
    cleanup_all()
    spawn_camera(attached=False)
    mutation_gate.clear_safety()
    return {"ok": True}


@app.post("/api/safety/reset")
@mutation_gate.protect(allow_safety=True)
def clear_ego_safety_stop():
    """解除安全停车粘性锁，保留当前车辆与场景。

    碰撞回调触发的是粘性锁：只要不清锁，之后每一次油门/倒车都会被门禁拒绝，
    车辆会保持刹停，看起来就是“卡住了”。显式重置必须能只解除锁、不销毁车辆。
    """

    if state.ego is None or carla is None:
        return {"ok": False, "error": "请先生成被测车辆"}
    ego = state.ego
    # 顺序不能反：clear_safety 会先核对平台安全状态，未清零就调用会被拒绝。
    state.collision_release_actor = state.emergency_stop_actor
    state.collision_release_until = time.monotonic() + 6.0
    state.emergency_stop_active = False
    state.emergency_stop_reason = ""
    state.last_error = None
    mutation_gate.clear_safety()
    # 回到中性控制，避免上一帧的 brake=1 继续压着车辆。
    ego.apply_control(carla.VehicleControl(throttle=0.0, steer=0.0, brake=0.0, reverse=False, hand_brake=False))
    record_event("safety", "安全停车已由显式操作解除", {"ego": actor_snapshot(ego)})
    return {"ok": True, "active": state.emergency_stop_active, "ego": actor_snapshot(ego)}


@mutation_gate.protect(allow_safety=True)
def cleanup_all():
    invalidate = globals().get("invalidate_derived_sensors")
    if invalidate is not None:
        invalidate()
    cache = globals().get("_realtime_cache")
    if cache is not None:
        cache.invalidate("场景资源已清理，等待当前状态")
    telemetry = globals().get("_sensor_telemetry")
    if telemetry is not None:
        telemetry.clear()
    invalidate_lidar_source()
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
    state.emergency_stop_actor = None
    state.collision_release_actor = None
    state.collision_release_until = 0.0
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


_snapshots.bind(state=state, carla=carla, _camera_geometry=_camera_geometry,
                _live_video_encoder=_live_video_encoder,
                _pipeline_metrics=_pipeline_metrics,
                CARLA_HOST=CARLA_HOST, CARLA_PORT=CARLA_PORT, CARLA_ROOT=CARLA_ROOT,
                clear_runtime_session=clear_runtime_session,
                log_backend_exception=log_backend_exception,
                operation_queue_snapshot=operation_queue_snapshot,
                platform_snapshot=platform_snapshot, runtime_status=runtime_status,
                safety_status=safety_status,
                connection_health_snapshot=connection_health_snapshot,
                sensor_telemetry_snapshot=sensor_telemetry_snapshot)
