"""AW-HIL platform API — FastAPI backend (spec sections 5, 6, 9, 10).

Base prefix /api/v1. Every REST response uses the envelope
{"code": 0, "message": "success", "data": {...}, "traceId": "<uuid>"}.
Errors use the same envelope with code != 0.

Storage is IN-MEMORY ONLY in this phase (no Postgres/Redis -- see
README.md). One simulation run at a time; a single asyncio lock
serialises sim access. All simulation data is Demo data.

WebSocket: /ws/v1/run/{runId} -- snapshot on connect, ~10 Hz state
broadcasts while connected, event messages for collisions / near
misses / emergency / traffic-light changes, and client control /
environment messages.
"""

from __future__ import annotations

import asyncio
import copy
import csv
import hashlib
import io
import json
import logging
import math
import os
import re
import subprocess
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from time import perf_counter
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .models import (
    AlgorithmCreate, AlgorithmUpdate, ArchivePolicyCreate, CaptureExistingScenarioRequest, CleanupRequest,
    EngineConnect, EvaluateRequest, ExecutionPreflightRequest, ExportCreate, MapLoad, MetricCreate,
    MetricUpdate, ProjectCreate, ProjectUpdate, ResourceCreate,
    ResourceUpdate, RuleCreate, RunCreate, RunStart, ScenarioCreate,
    ScenarioUpdate, TaskCreate, TestPlanCreate, TestPlanUpdate,
    TestTaskCreate, UserCreate, UserUpdate, VehicleControl,
)
from .scene_models import (
    CLOCK_TIME_RE, LIGHTINGS, MAX_PARTICIPANTS_PER_RUN, ROAD_STATES,
    SceneSnapshot, ScenarioVersionRecord, ValidationIssue, _unknown_keys,
    default_snapshot, derive_time_of_day, validate_environment_update,
    validate_participant_configs, validate_snapshot,
)
from .native_scene_models import is_native, parse_scene_snapshot, validate_scene_snapshot
from .storage import JsonFileScenarioStorage
from .standard_scene_files import create_standard_scene_router
from .replay_store import (
    JsonFileReplayStore, REPLAY_FILE_FORMAT_VERSION, replay_summary,
)
from .carla_run_archive import CarlaRunArchive, recover_carla_archives, validate_recorded_frame
from .carla_raw_sensors import RAW_SENSOR_ERRORS
from .management_store import JsonFileManagementStore
from .evaluation import (
    DEFAULT_METRICS, DEFAULT_RULE_METRICS, DEFAULT_RULE_REQUIRED,
    evaluate as _evaluate_engine,
)
from .evaluation_store import JsonFileEvaluationStore
from .data_center import (
    DEFAULT_RETENTION_DAYS, EXPORT_FORMATS, build_archive_record,
    build_catalog, build_export, build_lineage, catalog_overview,
    cleanup_impact, filter_catalog, paginate, resolve_scope,
)
from .data_center_store import JsonFileDataCenterStore
from .engine_gateway_controller import create_engine_gateway_router
from .carla_versions import create_version_router, local_versions
from .engine_gateway import gateway_client
from .engine_gateway import EngineGatewayError, GatewayOutcomeUnknown
from .gateway_execution import (ALGORITHM_LOOP_MAX_STEPS, LEGACY_ALGORITHM_LOOP_MAX_STEPS,
    GatewayExecutionAdapter, algorithm_loop_limit, enabled as gateway_execution_enabled)
from .execution_preflight import (
    algorithm_configuration, execution_target, preflight as execution_preflight, same_gateway,
)
from .braking_plugin_contract import algorithm_response, validate_braking_registration
from .sensor_rest_contract import is_sensor_rest, sensor_rest_sensors, validate_sensor_rest_registration, validate_sensor_rest_step

logger = logging.getLogger(__name__)
from .carla_adapter import CARLAAdapter
from .lidar_stream import serve_lidar_stream
from .sensors import SensorSuite, validate_sensor_config
from .simulation import (
    CARLA_CAPABILITIES, CARLA_UNAVAILABLE, CONTROL_MODES, DEMO_CAPABILITIES,
    DT, TIMES_OF_DAY, WEATHERS, DemoAdapter, DemoSimulation,
)

@asynccontextmanager
async def lifespan(app):
    # Auto-connect to CARLA when AW_HIL_ADAPTER=carla. The retry task runs
    # in the background (CARLA needs 1-3 min to boot); startup itself is
    # never blocked, and without a server the platform just stays on Demo.
    if os.environ.get("AW_HIL_ADAPTER", "demo").lower() == "carla":
        asyncio.create_task(_autoconnect_carla_task())
    recovery = asyncio.create_task(_recover_carla_run_archives())
    try:
        yield
    finally:
        await recovery


app = FastAPI(title="AW-HIL Platform API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Envelope helpers
# ---------------------------------------------------------------------------

def ok(data, message: str = "success"):
    return {"code": 0, "message": message, "data": data, "traceId": str(uuid.uuid4())}


app.include_router(create_engine_gateway_router(ok))


def err(code: int, message: str, status: int = 400):
    return JSONResponse(status_code=status, content={
        "code": code, "message": message, "data": {},
        "traceId": str(uuid.uuid4()),
    })


@app.exception_handler(HTTPException)
async def _http_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={
        "code": exc.status_code, "message": str(exc.detail), "data": {},
        "traceId": str(uuid.uuid4()),
    })


@app.exception_handler(RequestValidationError)
async def _validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={
        "code": 422, "message": f"validation error: {exc.errors()}", "data": {},
        "traceId": str(uuid.uuid4()),
    })


@app.exception_handler(Exception)
async def _generic_handler(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={
        "code": 500, "message": f"internal error: {exc}", "data": {},
        "traceId": str(uuid.uuid4()),
    })


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _snapshot_hash(snapshot: dict | None) -> str | None:
    """P13: content hash of a bound snapshot (canonical JSON, sha256).

    Two Runs bound to the same snapshot content share the hash; a
    changed snapshot (new version) hashes differently. None when unbound.
    """
    if snapshot is None:
        return None
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"),
                           default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _snapshot_env_to_engine_env(snap_env: dict) -> dict:
    """P13: map a snapshot EnvironmentModel dict to engine keys.

    Snapshot uses `roadFriction`; the engine uses `friction` (P10/P12
    naming gap). clockTime/lighting are not engine state — timeOfDay
    carries the derived value (A74); they are dropped here. When
    timeOfDay is absent it is derived from lighting/clockTime.
    """
    out: dict = {}
    if snap_env.get("weather") is not None:
        out["weather"] = snap_env["weather"]
    if snap_env.get("roadFriction") is not None:
        out["friction"] = snap_env["roadFriction"]
    if snap_env.get("timeOfDay") is not None:
        out["timeOfDay"] = snap_env["timeOfDay"]
    else:
        derived = derive_time_of_day(
            lighting=snap_env.get("lighting"),
            clock=snap_env.get("clockTime"))
        if derived is not None:
            out["timeOfDay"] = derived
    for key in ("rain", "fog", "snow", "roadState"):
        if snap_env.get(key) is not None:
            out[key] = snap_env[key]
    return out


def _snapshot_dynamics_to_params(snap_dyn: dict) -> dict:
    """P13: map a snapshot DynamicsParams dict to BicycleParams overrides.

    Only non-None values are returned; absent = backend default, so a
    snapshot without P08 tuning behaves exactly as before. Front/rear
    stiffness win over the single corneringStiffnessNPerRad (A61).
    maxDecelMps2 maps to max_brake_force (mass * decel) unless an
    explicit maxBrakeForceN is present.
    """
    out: dict = {}
    if snap_dyn.get("massKg") is not None:
        out["mass"] = float(snap_dyn["massKg"])
    if snap_dyn.get("wheelbaseM") is not None:
        out["wheelbase"] = float(snap_dyn["wheelbaseM"])
    if snap_dyn.get("lfM") is not None:
        out["lf"] = float(snap_dyn["lfM"])
    if snap_dyn.get("lrM") is not None:
        out["lr"] = float(snap_dyn["lrM"])
    single = snap_dyn.get("corneringStiffnessNPerRad")
    if snap_dyn.get("corneringStiffnessFrontNPerRad") is not None:
        out["cornering_front"] = float(snap_dyn["corneringStiffnessFrontNPerRad"])
    elif single is not None:
        out["cornering_front"] = float(single)
    if snap_dyn.get("corneringStiffnessRearNPerRad") is not None:
        out["cornering_rear"] = float(snap_dyn["corneringStiffnessRearNPerRad"])
    elif single is not None:
        out["cornering_rear"] = float(single)
    if snap_dyn.get("cgHeightM") is not None:
        out["cg_height"] = float(snap_dyn["cgHeightM"])
    if snap_dyn.get("maxEngineForceN") is not None:
        out["max_engine_force"] = float(snap_dyn["maxEngineForceN"])
    if snap_dyn.get("maxBrakeForceN") is not None:
        out["max_brake_force"] = float(snap_dyn["maxBrakeForceN"])
    elif snap_dyn.get("maxDecelMps2") is not None and out.get("mass"):
        out["max_brake_force"] = out["mass"] * float(snap_dyn["maxDecelMps2"])
    if snap_dyn.get("topSpeedMps") is not None:
        out["top_speed"] = float(snap_dyn["topSpeedMps"])
    return out


# ---------------------------------------------------------------------------
# In-memory stores (Phase 1-3: no Postgres/Redis yet)
# ---------------------------------------------------------------------------

MAPS = [
    {"id": "Town03", "name": "City Intersection"},
    {"id": "Town01", "name": "Small Town"},
    {"id": "Town05", "name": "Highway Loop"},
]
MAP_IDS = {m["id"] for m in MAPS}


# P16: scenario code derivation (§11 — code is unique within a project).
# Slug of the name; falls back to a short id-based code when the name
# yields nothing usable.
SCENARIO_STATUSES = ("draft", "active", "archived")


def _derive_scenario_code(name: str | None, scenario_id: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or f"sc-{str(scenario_id)[:8]}"


def _migrate_scenario_fields(sc: dict) -> bool:
    """P16: give a pre-P16 scenario its §11 fields (in place).

    projectId None (unassigned), code derived from the name, status
    active. Returns True when anything was added (caller re-persists).
    """
    changed = False
    if "projectId" not in sc:
        sc["projectId"] = None
        changed = True
    if not sc.get("code"):
        sc["code"] = _derive_scenario_code(sc.get("name"), sc.get("id", ""))
        changed = True
    if sc.get("status") not in SCENARIO_STATUSES:
        sc["status"] = "active"
        changed = True
    if "resourceIds" not in sc:
        sc["resourceIds"] = []
        changed = True
    return changed


def _seed_scenarios() -> dict:
    def sid(name: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aw-hil:scenario:{name}"))

    now = _now()
    seeds = [
        {"id": sid("urban-001"), "name": "City Intersection Cruise",
         "category": "urban", "tags": ["intersection", "traffic-light"],
         "version": 1, "engine": "CARLA", "map": {"mapId": "Town03"},
         "environment": {"weather": "clear", "roadFriction": 0.8}},
        {"id": sid("highway-001"), "name": "Highway Cruise",
         "category": "highway", "tags": ["highway", "cruise"],
         "version": 1, "engine": "CARLA", "map": {"mapId": "Town05"},
         "environment": {"weather": "clear", "roadFriction": 0.8}},
        {"id": sid("parking-001"), "name": "Parking Lot Maneuver",
         "category": "parking", "tags": ["parking", "low-speed"],
         "version": 1, "engine": "CARLA", "map": {"mapId": "Town01"},
         "environment": {"weather": "clear", "roadFriction": 0.8}},
    ]
    out = {}
    for s in seeds:
        # P05: every scenario carries a full SceneSnapshot (schema 1.0).
        # Seed ids are unchanged (uuid5 of the old names).
        # P16: scenario library extension (§11) — seeds are unassigned
        # (projectId None), code derived from the name, status active.
        s["projectId"] = None
        s["code"] = _derive_scenario_code(s["name"], s["id"])
        s["status"] = "active"
        s["resourceIds"] = []
        snap = default_snapshot(
            s["id"], s["name"], s["map"]["mapId"],
            weather=s["environment"]["weather"],
            road_friction=s["environment"]["roadFriction"],
            created_by="system", created_at=now,
        )
        s["snapshot"] = snap.model_dump(mode="json")
        s["currentVersionId"] = None  # filled by _seed_versions() below
        s["createdAt"] = now
        s["updatedAt"] = now
        out[s["id"]] = s
    return out


scenarios: dict[str, dict] = _seed_scenarios()
# P05: immutable published versions, per scenario (newest last).
# A version record is never mutated in place (§8: published versions
# cannot be tampered with); PUT edits only the working draft.
scenario_versions: dict[str, list[dict]] = {}


def _new_version_record(sc: dict, created_by: str = "user") -> dict:
    """Build an immutable ScenarioVersionRecord from a scenario's
    current snapshot. The record's snapshot is a deep copy."""
    import copy
    version_no = int(sc.get("version") or 1)
    if is_native(sc["snapshot"]):
        return {"id": str(uuid.uuid4()), "scenarioId": sc["id"], "version": f"v{version_no}",
            "mapId": (sc.get("map") or {}).get("mapId", ""),
            "snapshot": parse_scene_snapshot(copy.deepcopy(sc["snapshot"])),
            "validationStatus": "valid", "createdAt": _now(), "createdBy": created_by}
    rec = ScenarioVersionRecord(
        id=str(uuid.uuid4()),
        scenarioId=sc["id"],
        version=f"v{version_no}",
        mapId=(sc.get("map") or {}).get("mapId", ""),
        snapshot=SceneSnapshot.model_validate(copy.deepcopy(sc["snapshot"])),
        validationStatus="valid",
        createdAt=_now(),
        createdBy=created_by,
    )
    return rec.model_dump(mode="json")


def _seed_versions() -> None:
    for sc in scenarios.values():
        rec = _new_version_record(sc, created_by="system")
        scenario_versions.setdefault(sc["id"], []).append(rec)
        sc["currentVersionId"] = rec["id"]


_seed_versions()
tasks: dict[str, dict] = {}
run_history: list[dict] = []   # finished / stopped runs, newest last


# ---------------------------------------------------------------------------
# Scenario persistence (P12, A85)
# ---------------------------------------------------------------------------

scenario_storage = JsonFileScenarioStorage()


# ---------------------------------------------------------------------------
# Replay recording & storage (P15, A98)
# ---------------------------------------------------------------------------

# 回放录制上限：20 Hz 采样，单 Run 最多 3600 帧（= 180 s）。超限时停止
# 追加并标记 truncated（尾部缺失段写入 gaps），绝不静默丢帧。
MAX_REPLAY_FRAMES = 3600
# 单次 GET /replays/{runId} 返回的帧数上限（分页）。
REPLAY_PAGE_SIZE = 500

replay_store = JsonFileReplayStore()


def _frame_from_snapshot(snap: dict) -> dict:
    """把一次引擎 snapshot 修剪为一帧回放记录（纯函数，可单测）。

    只保留回放所需的位姿/速度/遥测字段；事件、算法、传感器、BSM 计数等
    不入帧（事件随记录整体归档）。CARLA snapshot 没有 participants 键，
    用 .get 容错。
    """
    ego = snap.get("ego") or {}
    npcs = []
    for n in snap.get("npcs") or []:
        npcs.append({
            "id": n.get("id"), "type": n.get("type"),
            "x": n.get("x"), "y": n.get("y"), "yaw": n.get("yaw"),
            "speed": n.get("speed"), "length": n.get("length"),
            "width": n.get("width"), "color": n.get("color"),
        })
    participants = []
    for p in snap.get("participants") or []:
        participants.append({
            "id": p.get("id"), "kind": p.get("kind"), "model": p.get("model"),
            "x": p.get("x"), "y": p.get("y"), "yaw": p.get("yaw"),
            "speed": p.get("speed"), "behavior": p.get("behavior"),
            "active": p.get("active"), "finished": p.get("finished"),
            "waypointIndex": p.get("waypointIndex"),
            "triggerType": p.get("triggerType"),
        })
    env = snap.get("environment") or {}
    traffic_light = snap.get("trafficLight") or {}
    return {
        "frameId": snap.get("frameId"),
        "simTime": snap.get("simulationTime"),
        "ego": {
            "x": ego.get("x"), "y": ego.get("y"), "yaw": ego.get("yaw"),
            "speed": ego.get("speed"), "steer": ego.get("steer"),
            "throttle": ego.get("throttle"), "brake": ego.get("brake"),
            "gear": ego.get("gear"), "accel": ego.get("accel"),
        },
        "npcs": npcs,
        "participants": participants,
        "trafficLight": {
            "phase": traffic_light.get("phase"),
            "timeInPhase": traffic_light.get("timeInPhase"),
        },
        "collisions": snap.get("collisions", 0),
        "nearMisses": snap.get("nearMisses", 0),
        "environment": {
            "weather": env.get("weather"), "friction": env.get("friction"),
            "timeOfDay": env.get("timeOfDay"), "rain": env.get("rain"),
            "fog": env.get("fog"), "snow": env.get("snow"),
            "roadState": env.get("roadState"),
            "clockTime": env.get("clockTime"), "lighting": env.get("lighting"),
        },
    }


def _compute_replay_gaps(frames: list[dict]) -> list[dict]:
    """从帧序列计算缺失帧段（纯函数，可单测）。

    帧按 frameId 递增；任意不连续处记一条 gap，含起止 frameId 与 simTime。
    连续无缺失返回 []。
    """
    gaps: list[dict] = []
    for prev, cur in zip(frames, frames[1:]):
        prev_id = prev.get("frameId")
        cur_id = cur.get("frameId")
        if isinstance(prev_id, int) and isinstance(cur_id, int) and cur_id > prev_id + 1:
            gaps.append({
                "fromFrameId": prev_id + 1,
                "toFrameId": cur_id - 1,
                "fromSimTime": prev.get("simTime"),
                "toSimTime": cur.get("simTime"),
            })
    return gaps


def _persist_scenario(scenario_id: str) -> None:
    """Write one scenario + its versions to disk (atomic).

    Raises OSError on failure; callers roll the in-memory change back
    and report 500 so a failed save never looks saved."""
    sc = scenarios.get(scenario_id)
    if sc is None:
        return
    scenario_storage.save(scenario_id, sc, scenario_versions.get(scenario_id, []))


def _load_persisted_scenarios() -> None:
    """Merge persisted scenarios over the in-memory seeds at startup.

    Persisted files win by id (they are newer edits); corrupt files
    are skipped with a warning and the seed for that id stays. On a
    first boot with an empty data dir, the seeds are persisted so the
    dir is populated."""
    try:
        stored = scenario_storage.load_all()
    except Exception as exc:  # noqa: BLE001 - storage must never break boot
        logger.warning("P12 storage: load_all failed, keeping seeds: %s", exc)
        return
    for sc_id, payload in stored.items():
        sc = payload.get("scenario")
        if not isinstance(sc, dict) or not isinstance(sc.get("snapshot"), dict):
            logger.warning("P12 storage: skipping %s (no valid snapshot)", sc_id)
            continue
        scenarios[sc_id] = sc
        if isinstance(payload.get("versions"), list):
            scenario_versions[sc_id] = payload["versions"]
        # P16: pre-P16 files lack the §11 fields — migrate in memory and
        # write the migrated file back (best effort, never breaks boot).
        if _migrate_scenario_fields(sc):
            try:
                _persist_scenario(sc_id)
            except OSError as exc:
                logger.warning("P16 migration: could not re-persist %s: %s", sc_id, exc)
    if not stored:
        for sc_id in list(scenarios):
            try:
                _persist_scenario(sc_id)
            except OSError as exc:
                logger.warning("P12 storage: could not persist seed %s: %s", sc_id, exc)


_load_persisted_scenarios()


# ---------------------------------------------------------------------------
# Management business (P16, spec §8 / §11) — file-JSON data layer.
#
# A22 (user decision 2026-12-01): keep file JSON, no database server.
# One directory per entity kind, one JSON file per record (P12/P15
# pattern), atomic writes, AW_HIL_MANAGEMENT_DIR override. The
# ManagementStore protocol is what a database backend would implement
# instead. All entities live in memory after a startup load; writes
# update memory first, then persist (rollback + 500 on failure).
# ---------------------------------------------------------------------------

# P16: reference data reused from earlier stages — NOT a second copy of
# the configuration. Vehicle models are the P08 catalog ids, sensor
# types the P11 SENSOR_CAPABILITY rows, weathers the P10 WEATHERS list.
VEHICLE_MODEL_IDS = (
    "ferrari-488", "tesla-model3", "sedan", "suv", "van", "bus",
    "carla-vehicle",
)
VEHICLE_MODEL_INFO: dict[str, dict] = {
    "ferrari-488": {"label": "Ferrari 488（自车）", "role": "ego",
                    "engine": "demo", "lengthM": 4.62, "widthM": 2.3,
                    "realModel": True},
    "tesla-model3": {"label": "Tesla Model 3（自车）", "role": "ego",
                     "engine": "carla", "lengthM": 4.69, "widthM": 1.85,
                     "realModel": True},
    "sedan": {"label": "轿车", "role": "traffic", "engine": "demo",
              "lengthM": 4.62, "widthM": 1.86, "realModel": True},
    "suv": {"label": "SUV", "role": "traffic", "engine": "demo",
            "lengthM": 4.75, "widthM": 1.9, "realModel": True},
    "van": {"label": "厢式货车", "role": "traffic", "engine": "demo",
            "lengthM": 5.1, "widthM": 2.0, "realModel": True},
    "bus": {"label": "公交车", "role": "traffic", "engine": "demo",
            "lengthM": 9.2, "widthM": 2.5, "realModel": False,
            "note": "程序化模型，无真实 GLB"},
    "carla-vehicle": {"label": "CARLA 车辆库", "role": "traffic",
                      "engine": "carla", "lengthM": None, "widthM": None,
                      "realModel": True, "note": "尺寸由 CARLA 蓝图决定"},
}
SENSOR_TYPES = ("camera", "lidar", "radar", "gnss", "imu", "ultrasonic")
# P11 capability table, mirrored (Demo supports all six; CARLA has no
# IMU mount and no ultrasonic blueprint).
SENSOR_CAPABILITY_MAP: dict[str, dict] = {
    "camera": {"demo": "supported", "carla": "supported",
               "note": "Demo：检测列表模型；CARLA：真实 RGB 图像"},
    "lidar": {"demo": "supported", "carla": "supported",
              "note": "Demo：2D 射线模型（32 线）；CARLA：真实 32 线点云"},
    "radar": {"demo": "supported", "carla": "supported",
              "note": "Demo：距离/径向速度/方位角模型；CARLA：真实毫米波雷达"},
    "gnss": {"demo": "supported", "carla": "supported",
             "note": "Demo：位姿 + 高斯噪声；CARLA：真实 GNSS 传感器"},
    "imu": {"demo": "supported", "carla": "unsupported",
            "note": "Demo：加速度/角速度模型；CARLA 未挂载 IMU"},
    "ultrasonic": {"demo": "supported", "carla": "unsupported",
                   "note": "Demo：最近障碍物距离模型；CARLA 无超声波蓝图"},
}
RESOURCE_TYPES = ("vehicle", "sensor", "environment")
RESOURCE_CONFIG_KEYS: dict[str, set[str]] = {
    "vehicle": {"model", "role", "dynamics", "notes"},
    "sensor": {"sensorType", "params", "mount"},
    "environment": {"weather", "friction", "rain", "fog", "snow",
                    "roadState", "clockTime", "lighting", "timeOfDay"},
}
DYNAMICS_PARAM_KEYS = {
    "massKg", "wheelbaseM", "lfM", "lrM", "corneringStiffnessNPerRad",
    "corneringStiffnessFrontNPerRad", "corneringStiffnessRearNPerRad",
    "cgHeightM", "maxEngineForceN", "maxBrakeForceN", "topSpeedMps",
    "maxDecelMps2", "dynamicsModel",
}
ALGORITHM_TYPES = ("perception", "planning", "control", "end_to_end", "other")
ALGORITHM_PROTOCOLS = ("http", "grpc", "ros2", "mcp", "none")
# Health is honest by construction (§8): a protocol option is not a
# connection. "contract_valid" means the declared contract passed
# structural validation — the algorithm is still NOT connected.
ALGORITHM_HEALTHS = ("unverified", "not_connected", "contract_valid", "failed")
CONTRACT_FIELD_TYPES = ("string", "number", "integer", "boolean", "array", "object")
PLAN_STATUSES = ("draft", "active", "archived")
# Task stored statuses; the effective status is derived from the Runs
# on read (see _task_derived_status).
TASK_STORED_STATUSES = ("draft", "submitted", "running", "paused",
                        "completed", "failed", "cancelled")
TASK_DERIVED_STATUSES = TASK_STORED_STATUSES + ("incomplete",)
USER_ROLES = ("admin", "operator", "viewer")
RESOURCE_HISTORY_LIMIT = 20
AUDIT_MEMORY_LIMIT = 1000

projects: dict[str, dict] = {}
resources: dict[str, dict] = {}
algorithms: dict[str, dict] = {}
test_plans: dict[str, dict] = {}
test_tasks: dict[str, dict] = {}
users: dict[str, dict] = {}
audit_log_entries: list[dict] = []

_MGMT: dict[str, dict[str, dict]] = {
    "projects": projects, "resources": resources, "algorithms": algorithms,
    "test-plans": test_plans, "test-tasks": test_tasks, "users": users,
}

management_store = JsonFileManagementStore()


def _load_management() -> None:
    """Load all management collections into memory; seed the admin user."""
    try:
        for kind, table in _MGMT.items():
            for rec in management_store.list(kind):
                if isinstance(rec, dict) and rec.get("id"):
                    table[rec["id"]] = rec
    except Exception as exc:  # noqa: BLE001 - storage must never break boot
        logger.warning("P16 storage: load failed, starting empty: %s", exc)
    try:
        entries = management_store.list("audit-logs")
        entries.sort(key=lambda e: e.get("createdAt") or "")
        audit_log_entries.extend(entries[-AUDIT_MEMORY_LIMIT:])
    except Exception as exc:  # noqa: BLE001
        logger.warning("P16 storage: audit load failed: %s", exc)
    if "admin" not in users:
        now = _now()
        admin = {"id": "admin", "name": "管理员", "role": "admin",
                 "createdAt": now, "updatedAt": now}
        users["admin"] = admin
        try:
            management_store.save("users", admin)
        except OSError as exc:
            logger.warning("P16 storage: could not persist seed admin: %s", exc)


_load_management()


def _mgmt_persist(kind: str, record_id: str, previous: dict | None) -> None:
    """Persist one management record; roll memory back and 500 on failure."""
    try:
        management_store.save(kind, _MGMT[kind][record_id])
    except OSError as exc:
        if previous is None:
            _MGMT[kind].pop(record_id, None)
        else:
            _MGMT[kind][record_id] = previous
        raise HTTPException(500, f"failed to persist {kind}: {exc}")


# --- P17 evaluation: metric definitions, rules, evaluation records ---------
# File JSON (user decision A22), same pattern as P12/P15/P16. In-memory
# tables mirror the files; writes persist first, then update memory
# (rollback on failure, mirroring _mgmt_persist).

# metric_defs: {(id, version): definition}; metric_latest: {id: definition}
metric_defs: dict[tuple, dict] = {}
metric_latest: dict[str, dict] = {}
# eval_rules: {rule id: rule}; evaluations: {evaluation id: record}
eval_rules: dict[str, dict] = {}
evaluations: dict[str, dict] = {}

evaluation_store = JsonFileEvaluationStore()


def _metric_key(metric_id: str, version: int) -> str:
    """Stored record id for one metric version (one file per version)."""
    return f"{metric_id}@v{version}"


def _load_evaluation() -> None:
    """Load metric definitions / rules / evaluations; seed rule v1."""
    try:
        for rec in evaluation_store.list("metrics"):
            mid = rec.get("metricId") or rec.get("id")
            key = (mid, rec.get("version", 1))
            metric_defs[key] = rec
            cur = metric_latest.get(mid or "")
            if cur is None or rec.get("version", 1) >= cur.get("version", 1):
                metric_latest[mid] = rec
        for rec in evaluation_store.list("evaluation-rules"):
            if isinstance(rec, dict) and rec.get("id"):
                eval_rules[rec["id"]] = rec
        for rec in evaluation_store.list("evaluations"):
            if isinstance(rec, dict) and rec.get("id"):
                evaluations[rec["id"]] = rec
    except Exception as exc:  # noqa: BLE001 - storage must never break boot
        logger.warning("P17 storage: load failed, starting empty: %s", exc)
    if not metric_latest:
        now = _now()
        for base in DEFAULT_METRICS:
            metric_id = base["id"]
            rec = dict(base, version=1, createdAt=now, updatedAt=now)
            rec["id"] = _metric_key(metric_id, 1)
            rec["metricId"] = metric_id
            metric_defs[(metric_id, 1)] = rec
            metric_latest[metric_id] = rec
            try:
                evaluation_store.save("metrics", rec)
            except OSError as exc:
                logger.warning("P17 storage: could not persist seed metric: %s", exc)
    if not eval_rules:
        now = _now()
        rule = {"id": str(uuid.uuid4()), "version": "v1",
                "metrics": list(DEFAULT_RULE_METRICS),
                "required": list(DEFAULT_RULE_REQUIRED),
                "note": "默认规则 v1（我方提议，A117）",
                "createdAt": now, "updatedAt": now}
        eval_rules[rule["id"]] = rule
        try:
            evaluation_store.save("evaluation-rules", rule)
        except OSError as exc:
            logger.warning("P17 storage: could not persist seed rule: %s", exc)


_load_evaluation()


def _eval_persist(kind: str, table: dict, record_id: str,
                  previous: dict | None) -> None:
    """Persist one evaluation record; roll memory back and 500 on failure."""
    try:
        evaluation_store.save(kind, table[record_id])
    except OSError as exc:
        if previous is None:
            table.pop(record_id, None)
        else:
            table[record_id] = previous
        raise HTTPException(500, f"failed to persist {kind}: {exc}")


def _latest_rule() -> dict | None:
    """The newest rule (highest v<N>)."""
    best = None
    best_n = -1
    for rule in eval_rules.values():
        version = str(rule.get("version") or "")
        try:
            n = int(version.lstrip("v"))
        except ValueError:
            continue
        if n > best_n:
            best, best_n = rule, n
    return best


def _rule_by_version(version: str) -> dict | None:
    for rule in eval_rules.values():
        if str(rule.get("version")) == str(version):
            return rule
    return None


# --- P18 data center: archive policies / archives / export jobs --------------
# File JSON (user decision A22), same pattern as P12/P15/P16/P17. In-memory
# tables mirror the files; export payloads live as separate <jobId>.payload
# files and are never loaded into memory.
data_center_store = JsonFileDataCenterStore()

# archive_policies: {id: policy}; archives: {id: archive manifest};
# export_jobs: {id: job metadata (no payload)}
archive_policies: dict[str, dict] = {}
archives: dict[str, dict] = {}
export_jobs: dict[str, dict] = {}


def _load_data_center() -> None:
    """Load archive policies / archives / export jobs; repair stale jobs."""
    try:
        for rec in data_center_store.list("archive-policies"):
            if isinstance(rec, dict) and rec.get("id"):
                archive_policies[rec["id"]] = rec
        for rec in data_center_store.list("archives"):
            if isinstance(rec, dict) and rec.get("id"):
                archives[rec["id"]] = rec
        for rec in data_center_store.list("export-jobs"):
            if isinstance(rec, dict) and rec.get("id"):
                export_jobs[rec["id"]] = rec
    except Exception as exc:  # noqa: BLE001 - storage must never break boot
        logger.warning("P18 storage: load failed, starting empty: %s", exc)
    # A job that claims ready but lost its payload file is failed, not
    # ready (a download would 404); repair the record on boot.
    for job in list(export_jobs.values()):
        if job.get("status") == "ready":
            try:
                data_center_store.load_payload(job["id"])
            except FileNotFoundError:
                job["status"] = "failed"
                job["reason"] = "导出文件缺失（清理或损坏）"
                try:
                    data_center_store.save("export-jobs", job)
                except OSError as exc:
                    logger.warning("P18 storage: could not repair job %s: %s",
                                   job["id"], exc)


_load_data_center()


def _dc_persist(kind: str, table: dict, record_id: str,
                previous: dict | None) -> None:
    """Persist one data-center record; roll memory back and 500 on failure."""
    try:
        data_center_store.save(kind, table[record_id])
    except OSError as exc:
        if previous is None:
            table.pop(record_id, None)
        else:
            table[record_id] = previous
        raise HTTPException(500, f"failed to persist {kind}: {exc}")


def _replay_file_sizes() -> dict[str, int]:
    """回放文件字节数（编目 size 用；stat 失败的跳过，不破坏请求）。"""
    sizes: dict[str, int] = {}
    try:
        directory = replay_store.directory
        if directory.is_dir():
            for path in directory.glob("*.json"):
                try:
                    sizes[f"replays/{path.stem}"] = path.stat().st_size
                except OSError:
                    continue
    except Exception:  # noqa: BLE001 - sizes are advisory only
        logger.warning("P18: replay file sizes unreadable", exc_info=True)
    return sizes


def _data_center_ctx() -> dict:
    """Build the derivation context for catalog / lineage / export."""
    return {
        "scenarios": scenarios,
        "projects": projects,
        "test_tasks": test_tasks,
        "resources": resources,
        "algorithms": algorithms,
        "run_history": run_history,
        "live_run": manager.run_record,
        "replays": replay_store.list(),
        "evaluations": evaluations,
        "metric_latest": metric_latest,
        "audit_logs": audit_log_entries,
        "sizes": _replay_file_sizes(),
        "replay_loader": replay_store.load,
    }


def _is_live_running() -> bool:
    """True while a live Run is RUNNING or PAUSED (blocks cleanup)."""
    rec = manager.run_record
    return bool(rec and rec.get("state") in ("RUNNING", "PAUSED"))


# --- actor / permissions / audit ------------------------------------------

def _actor_from_request(request: Request) -> dict:
    """Resolve the acting user from the X-AW-User header.

    Single-user default: no header means the seeded admin (the platform
    runs locally for one user). A header naming an unknown user is a 403
    — silently falling back to admin would hide a misconfiguration.
    """
    user_id = request.headers.get("X-AW-User")
    if not user_id:
        return users["admin"]
    user = users.get(user_id)
    if not user:
        raise HTTPException(403, f"unknown user '{user_id}'")
    return user


def _require_perm(request: Request, action: str) -> dict:
    """Enforce backend permission checks for management writes (§8).

    action "write": create / update / submit / cancel / retry /
    health-check / publish. action "delete": delete / archive / user
    management. admin: everything; operator: write only; viewer:
    read-only. Returns the actor (for audit).
    """
    actor = _actor_from_request(request)
    role = actor.get("role")
    if role == "admin":
        return actor
    if action == "write" and role == "operator":
        return actor
    raise HTTPException(
        403, f"permission denied: role '{role}' cannot '{action}'")


def _audit(actor: dict, action: str, entity_type: str, entity_id: str,
           detail: str = "") -> None:
    """Append an audit record (best effort — audit must never fail the op)."""
    entry = {"id": str(uuid.uuid4()), "actorId": actor.get("id"),
             "actorName": actor.get("name"), "action": action,
             "entityType": entity_type, "entityId": entity_id,
             "detail": detail, "createdAt": _now()}
    audit_log_entries.append(entry)
    if len(audit_log_entries) > AUDIT_MEMORY_LIMIT:
        del audit_log_entries[:len(audit_log_entries) - AUDIT_MEMORY_LIMIT]
    try:
        management_store.save("audit-logs", entry)
    except OSError as exc:
        logger.warning("P16 audit: could not persist entry: %s", exc)


# --- code uniqueness -------------------------------------------------------

def _slug_code(name: str | None, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or fallback


def _unique_project_code(base: str) -> str:
    taken = {p.get("code") for p in projects.values()}
    code, n = base, 2
    while code in taken:
        code = f"{base}-{n}"
        n += 1
    return code


def _unique_scenario_code(project_id: str | None, base: str,
                          exclude_id: str | None = None) -> str:
    taken = {s.get("code") for sid, s in scenarios.items()
             if sid != exclude_id and s.get("projectId") == project_id}
    code, n = base, 2
    while code in taken:
        code = f"{base}-{n}"
        n += 1
    return code


def _validate_scenario_assignment(project_id: str | None, code: str | None,
                                  status: str | None,
                                  exclude_id: str | None = None) -> str | None:
    """Validate a scenario's §11 assignment. Field-level error or None.

    Empty-string projectId means "unassigned" (the P16 unassign
    sentinel — PUT null is indistinguishable from "not sent").
    """
    if project_id == "":
        project_id = None
    if status is not None and status not in SCENARIO_STATUSES:
        return f"status: must be one of {', '.join(SCENARIO_STATUSES)}"
    if project_id is not None:
        proj = projects.get(project_id)
        if not proj:
            return f"projectId: project {project_id} not found"
        if proj.get("status") == "archived":
            return f"projectId: project '{proj.get('name')}' is archived"
    if code is not None:
        code = code.strip()
        if not code:
            return "code: must not be empty"
        for sid, s in scenarios.items():
            if (sid != exclude_id and s.get("projectId") == project_id
                    and s.get("code") == code):
                return f"code: code '{code}' already exists in this project"
    return None


def _validate_resource_ids(resource_ids: list | None) -> str | None:
    if not resource_ids:
        return None
    for rid in resource_ids:
        if rid not in resources:
            return f"resourceIds: resource {rid} not found"
    return None


# --- resource config validation + capabilities -----------------------------

def _validate_resource_config(res_type: str, config: dict) -> list[str]:
    """Validate a resource config against its real sources. Field errors."""
    issues: list[str] = []
    if not isinstance(config, dict):
        return ["config: must be an object"]
    unknown = sorted(set(config) - RESOURCE_CONFIG_KEYS[res_type])
    for key in unknown:
        issues.append(f"config.{key}: unknown key for type '{res_type}'")
    if res_type == "vehicle":
        model = config.get("model")
        if model not in VEHICLE_MODEL_IDS:
            issues.append(
                f"config.model: must be one of {', '.join(VEHICLE_MODEL_IDS)}")
        role = config.get("role")
        if role is not None and role not in ("ego", "traffic"):
            issues.append("config.role: must be 'ego' or 'traffic'")
        elif (role is not None and model in VEHICLE_MODEL_INFO
                and role != VEHICLE_MODEL_INFO[model]["role"]):
            issues.append(
                f"config.role: model '{model}' is a "
                f"{VEHICLE_MODEL_INFO[model]['role']} model")
        dyn = config.get("dynamics")
        if dyn is not None:
            if not isinstance(dyn, dict):
                issues.append("config.dynamics: must be an object")
            else:
                for key in sorted(set(dyn) - DYNAMICS_PARAM_KEYS):
                    issues.append(f"config.dynamics.{key}: unknown dynamics key")
                for key, val in dyn.items():
                    if key == "dynamicsModel":
                        if val not in ("kinematic", "bicycle"):
                            issues.append(
                                "config.dynamics.dynamicsModel: must be "
                                "'kinematic' or 'bicycle'")
                    elif not isinstance(val, (int, float)) or isinstance(val, bool):
                        issues.append(f"config.dynamics.{key}: must be a number")
    elif res_type == "sensor":
        stype = config.get("sensorType")
        if stype not in SENSOR_TYPES:
            issues.append(
                f"config.sensorType: must be one of {', '.join(SENSOR_TYPES)}")
        params = config.get("params")
        if params is not None and not isinstance(params, dict):
            issues.append("config.params: must be an object")
        mount = config.get("mount")
        if mount is not None and not isinstance(mount, dict):
            issues.append("config.mount: must be an object")
    elif res_type == "environment":
        weather = config.get("weather")
        if weather not in WEATHERS:
            issues.append(
                f"config.weather: must be one of {', '.join(WEATHERS)}")
        friction = config.get("friction")
        if friction is not None:
            if not isinstance(friction, (int, float)) or isinstance(friction, bool) \
                    or not 0.1 <= friction <= 0.9:
                issues.append("config.friction: must be 0.1..0.9")
        for key in ("rain", "fog", "snow"):
            val = config.get(key)
            if val is not None and (
                    not isinstance(val, (int, float)) or isinstance(val, bool)
                    or not 0.0 <= val <= 1.0):
                issues.append(f"config.{key}: must be 0..1")
        road = config.get("roadState")
        if road is not None and road not in ROAD_STATES:
            issues.append(f"config.roadState: must be one of {', '.join(ROAD_STATES)}")
        clock = config.get("clockTime")
        if clock is not None and not CLOCK_TIME_RE.match(str(clock)):
            issues.append("config.clockTime: must be HH:MM")
        lighting = config.get("lighting")
        if lighting is not None and lighting not in LIGHTINGS:
            issues.append(f"config.lighting: must be one of {', '.join(LIGHTINGS)}")
        tod = config.get("timeOfDay")
        if tod is not None and tod not in TIMES_OF_DAY:
            issues.append(f"config.timeOfDay: must be one of {', '.join(TIMES_OF_DAY)}")
    return issues


def _resource_capabilities(res_type: str, config: dict) -> dict:
    """Capabilities derived from the real config — never invented."""
    if res_type == "vehicle":
        info = VEHICLE_MODEL_INFO.get(config.get("model"), {})
        caps = {"model": config.get("model"), "label": info.get("label"),
                "role": info.get("role"), "engine": info.get("engine"),
                "lengthM": info.get("lengthM"), "widthM": info.get("widthM"),
                "realModel": info.get("realModel")}
        if info.get("note"):
            caps["note"] = info["note"]
        return caps
    if res_type == "sensor":
        row = SENSOR_CAPABILITY_MAP.get(config.get("sensorType"), {})
        return {"sensorType": config.get("sensorType"),
                "demo": row.get("demo"), "carla": row.get("carla"),
                "note": row.get("note")}
    return {"weather": config.get("weather"), "supportsFriction": True,
            "note": "摩擦系数仅 Demo 引擎生效（CARLA 无全局摩擦设置）"}


def _resource_references(resource_id: str) -> list[dict]:
    """Who references this resource (scenarios / plans / tasks)."""
    refs: list[dict] = []
    for sc in scenarios.values():
        if resource_id in (sc.get("resourceIds") or []):
            refs.append({"type": "scenario", "id": sc["id"],
                         "name": sc.get("name")})
    for plan in test_plans.values():
        for i, case in enumerate(plan.get("cases") or []):
            if resource_id in (case.get("resourceIds") or []):
                refs.append({"type": "test-plan", "id": plan["id"],
                             "name": plan.get("name"), "case": i})
    for task in test_tasks.values():
        if resource_id in ((task.get("executionConfig") or {}).get("resourceIds") or []):
            refs.append({"type": "test-task", "id": task["id"],
                         "name": task.get("name")})
    return refs


# --- algorithm contract ----------------------------------------------------

def _check_algorithm_contract(algorithm: dict) -> list[dict]:
    """Structural validation of the declared input/output contract.

    This checks the DECLARATION only — it never claims a live
    connection. A passing check means "contract valid, not connected".
    """
    checks: list[dict] = []
    try:
        validate_braking_registration(algorithm)
    except ValueError as exc:
        checks.append({"name": "braking.standard_contract", "passed": False, "detail": str(exc)})
    try:
        validate_sensor_rest_registration(algorithm)
    except ValueError as exc:
        checks.append({"name": "sensor_rest.standard_contract", "passed": False, "detail": str(exc)})
    contract = algorithm.get("contract") or {}
    for side in ("input", "output"):
        fields = contract.get(side)
        if not isinstance(fields, dict) or not fields:
            checks.append({"name": f"contract.{side}", "passed": False,
                           "detail": f"{side} must be a non-empty object"})
            continue
        for fname, fspec in fields.items():
            if not isinstance(fspec, dict) \
                    or not isinstance(fspec.get("type"), str) or fspec.get("type") not in CONTRACT_FIELD_TYPES:
                checks.append({
                    "name": f"contract.{side}.{fname}", "passed": False,
                    "detail": f"field '{fname}' must declare type in "
                              f"{', '.join(CONTRACT_FIELD_TYPES)}"})
            else:
                checks.append({
                    "name": f"contract.{side}.{fname}", "passed": True,
                    "detail": f"type {fspec['type']}"})
    protocol = algorithm.get("protocol")
    if protocol not in ALGORITHM_PROTOCOLS:
        checks.append({"name": "protocol", "passed": False,
                       "detail": f"unknown protocol '{protocol}'"})
    elif protocol == "none":
        checks.append({"name": "protocol", "passed": True,
                       "detail": "no protocol declared — algorithm is not "
                                 "connected (not_connected)"})
    else:
        checks.append({"name": "protocol", "passed": True,
                       "detail": f"protocol {protocol} declared "
                                 "(contract only — not a live connection)"})
    return checks


def _resolve_algorithm_version(ref: str) -> tuple[dict, int]:
    """Resolve "algorithmId" (current version) or "algorithmId@vN"."""
    if "@v" in ref:
        alg_id, _, v = ref.partition("@v")
        try:
            version = int(v)
        except ValueError:
            raise HTTPException(
                400, f"algorithmVersionId: bad version in '{ref}'")
    else:
        alg_id, version = ref, None
    alg = algorithms.get(alg_id)
    if not alg:
        raise HTTPException(404, f"algorithm {alg_id} not found")
    if version is None:
        version = alg["version"]
    if version < 1 or version > alg["version"]:
        raise HTTPException(
            404, f"algorithm version {version} not found for {alg_id}")
    if version == alg["version"]:
        return copy.deepcopy(alg), version
    historical = next((row for row in alg.get("history", [])
                       if row.get("version") == version), None)
    if historical is None or not all(key in historical for key in (
            "id", "version", "type", "protocol", "contract", "params", "environment")):
        raise HTTPException(400, f"algorithm version {version} lacks a complete configuration snapshot; current content cannot substitute for an old version")
    return copy.deepcopy(historical), version


def _resolve_scenario_version(version_id: str) -> tuple[dict, dict]:
    """Resolve a scenario version record id to (scenario, version record)."""
    for sc_id, versions in scenario_versions.items():
        for v in versions:
            if v["id"] == version_id:
                return scenarios[sc_id], v
    raise HTTPException(404, f"scenario version {version_id} not found")


# --- test-task Run aggregation ----------------------------------------------

def _norm_run_state(raw: str | None) -> str:
    if raw in RUN_STATES:
        return raw
    return {"running": "RUNNING", "paused": "PAUSED",
            "stopped": "STOPPED"}.get(raw or "", "unknown")


def _task_run_states(task: dict) -> list[dict]:
    """Per-Run state for a task, from the live record + run history.

    A runId found nowhere is "unknown" with dataStatus incomplete —
    missing data is never treated as a pass (spec §9).
    """
    out: list[dict] = []
    live = manager.run_record
    history = {h["runId"]: h for h in run_history}
    for run_id in task.get("runIds") or []:
        if live and live.get("runId") == run_id:
            state = live["state"]
            snap = live.get("lastSnapshot") or {}
            entry = {"runId": run_id, "state": state,
                     "dataStatus": "complete" if state in RUN_TERMINAL
                     else "incomplete",
                     "scenarioId": live.get("scenarioId"),
                     "frames": snap.get("frameId"),
                     "simulationTime": snap.get("simulationTime"),
                     "collisions": snap.get("collisions"),
                     "nearMisses": snap.get("nearMisses")}
            # A terminal Run's live record has no lastSnapshot (that is
            # only captured on disconnect) — fill real results from the
            # history entry written at completion/stop.
            h = history.get(run_id)
            if h:
                for key in ("frames", "simulationTime", "collisions",
                            "nearMisses"):
                    if entry.get(key) is None and h.get(key) is not None:
                        entry[key] = h[key]
            out.append(entry)
        elif run_id in history:
            h = history[run_id]
            state = _norm_run_state(h.get("runState") or h.get("status"))
            out.append({"runId": run_id, "state": state,
                        "dataStatus": "complete" if state in RUN_TERMINAL
                        else "incomplete",
                        "scenarioId": h.get("scenarioId"),
                        "frames": h.get("frames"),
                        "simulationTime": h.get("simulationTime"),
                        "collisions": h.get("collisions"),
                        "nearMisses": h.get("nearMisses")})
        else:
            out.append({"runId": run_id, "state": "unknown",
                        "dataStatus": "incomplete"})
    return out


def _task_derived_status(task: dict) -> str:
    """Effective task status, derived from its Runs (P16 proposal).

    Stored status only records the last explicit action (draft /
    cancelled); anything submitted derives from the Runs so a finished
    Run shows up without a manual refresh. Never "passed" — evaluation
    is P17; outcome "completed" only means every Run finished.
    """
    stored = task.get("status") or "draft"
    if stored in ("draft", "cancelled"):
        return stored
    runs = _task_run_states(task)
    if not runs:
        return "submitted" if stored == "submitted" else stored
    states = [r["state"] for r in runs]
    if any(s == "RUNNING" for s in states):
        return "running"
    if any(s == "PAUSED" for s in states):
        return "paused"
    if any(s == "FAILED" for s in states):
        return "failed"
    if any(s == "unknown" for s in states):
        return "incomplete"
    if all(s == "COMPLETED" for s in states):
        return "completed"
    if any(s == "STOPPED" for s in states):
        return "cancelled"
    return stored


def _task_view(task: dict) -> dict:
    """Task + live aggregation (runs, outcome, summary)."""
    runs = _task_run_states(task)
    status = _task_derived_status(task)
    outcome = {"completed": "completed", "failed": "failed",
               "running": "running", "paused": "running",
               "cancelled": "cancelled"}.get(status, "incomplete")
    declared_target = (task.get("executionConfig") or {}).get("executionTarget")
    return {**task, "status": status, "storedStatus": task.get("status"),
            "executionTarget": declared_target,
            "targetOrigin": "explicit" if declared_target is not None else "legacy",
            "aggregation": {
                "runs": runs, "outcome": outcome,
                "summary": {
                    "total": len(runs),
                    "completed": sum(1 for r in runs if r["state"] == "COMPLETED"),
                    "failed": sum(1 for r in runs if r["state"] == "FAILED"),
                    "running": sum(1 for r in runs
                                   if r["state"] in ("RUNNING", "PAUSED")),
                    "unknown": sum(1 for r in runs if r["state"] == "unknown"),
                }}}


def _validate_execution_config(cfg: dict | None) -> list[str]:
    """Validate a task executionConfig (Run parameter ranges, P13/P14)."""
    issues: list[str] = []
    if cfg is None:
        return issues
    if not isinstance(cfg, dict):
        return ["executionConfig: must be an object"]
    try:
        execution_target(cfg.get("executionTarget"))
    except ValueError as exc:
        issues.append(f"executionConfig.{exc}")
    npc = cfg.get("npcCount")
    if npc is not None and (not isinstance(npc, int) or isinstance(npc, bool)
                            or not 0 <= npc <= 16):
        issues.append("executionConfig.npcCount: must be an integer 0..16")
    seed = cfg.get("seed")
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
        issues.append("executionConfig.seed: must be an integer")
    ts = cfg.get("timeScale")
    if ts is not None and (not isinstance(ts, (int, float))
                           or isinstance(ts, bool) or not 0.25 <= ts <= 4.0):
        issues.append("executionConfig.timeScale: must be 0.25..4.0")
    dur = cfg.get("durationSec")
    if dur is not None:
        try:
            if not 1 <= float(dur) <= 3600:
                raise ValueError
        except (TypeError, ValueError):
            issues.append("executionConfig.durationSec: must be 1..3600")
    dyn = cfg.get("dynamicsModel")
    if dyn is not None and dyn not in ("kinematic", "bicycle"):
        issues.append("executionConfig.dynamicsModel: must be "
                      "'kinematic' or 'bicycle'")
    rerr = _validate_resource_ids(cfg.get("resourceIds"))
    if rerr:
        issues.append(f"executionConfig.{rerr}")
    parts = cfg.get("participants")
    if parts is not None and not isinstance(parts, list):
        issues.append("executionConfig.participants: must be an array")
    return issues


def _validate_plan_cases(cases: list | None) -> list[str]:
    """Validate test-plan cases (version + resource references exist)."""
    issues: list[str] = []
    if cases is None:
        return issues
    if not isinstance(cases, list):
        return ["cases: must be an array"]
    for i, case in enumerate(cases):
        if not isinstance(case, dict):
            issues.append(f"cases[{i}]: must be an object")
            continue
        vid = case.get("scenarioVersionId")
        if not vid:
            issues.append(f"cases[{i}].scenarioVersionId: required")
        else:
            try:
                _resolve_scenario_version(vid)
            except HTTPException:
                issues.append(
                    f"cases[{i}].scenarioVersionId: version {vid} not found")
        rerr = _validate_resource_ids(case.get("resourceIds"))
        if rerr:
            issues.append(f"cases[{i}].{rerr}")
    return issues


def _project_counts(project_id: str) -> dict:
    return {
        "scenarioCount": sum(1 for s in scenarios.values()
                             if s.get("projectId") == project_id),
        "testPlanCount": sum(1 for p in test_plans.values()
                             if p.get("projectId") == project_id),
        "testTaskCount": sum(1 for t in test_tasks.values()
                             if t.get("projectId") == project_id),
    }


def _gpu_info() -> dict:
    """Real GPU info via nvidia-smi, or an honest 'unavailable'."""
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,"
             "utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return {"available": False, "reason": "本机无 GPU（nvidia-smi 不可用）"}
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"available": False, "reason": "本机无 GPU（nvidia-smi 无输出）"}
    try:
        name, total, used, util = [
            p.strip() for p in proc.stdout.strip().split("\n")[0].split(",")]
        return {"available": True, "name": name,
                "memoryTotalMB": float(total), "memoryUsedMB": float(used),
                "utilizationPct": float(util)}
    except (ValueError, IndexError):
        return {"available": False, "reason": "本机无 GPU（nvidia-smi 输出无法解析）"}


def _node_info() -> dict:
    mem_total = mem_avail = None
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1]) // 1024
    except OSError:
        pass
    return {"cpuCount": os.cpu_count(), "memTotalMB": mem_total,
            "memAvailableMB": mem_avail}


# ---------------------------------------------------------------------------
# Engine manager: adapter + run lifecycle + background sim loop
# ---------------------------------------------------------------------------

# P13: the Run state machine (backend is the single source of truth).
# Legal transitions only; every other transition is rejected with 409.
RUN_STATES = ("CREATED", "VALIDATING", "INITIALIZING", "READY", "RUNNING",
              "PAUSED", "COMPLETED", "STOPPING", "STOPPED", "FAILED")
RUN_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "CREATED": ("VALIDATING",),
    "VALIDATING": ("INITIALIZING", "CREATED"),   # precheck fail returns to CREATED
    "INITIALIZING": ("READY", "FAILED", "STOPPING"),
    "READY": ("RUNNING", "STOPPING", "FAILED"),
    "RUNNING": ("PAUSED", "COMPLETED", "STOPPING", "FAILED"),
    "PAUSED": ("RUNNING", "STOPPING", "FAILED"),
    "COMPLETED": ("VALIDATING",),            # restart re-enters validation
    "STOPPING": ("STOPPED", "FAILED"),
    "STOPPED": ("VALIDATING",),              # restart re-enters validation
    "FAILED": ("VALIDATING",),               # retry / restart re-enter validation
}
# Terminal states: the Run record is kept, a new Run must be created to
# run again (restart reuses the binding, see restart_run).
RUN_TERMINAL = ("COMPLETED", "STOPPED", "FAILED")


def _run_illegal(record: dict | None, action: str, expected: str) -> HTTPException:
    """409 with a field-level reason for an illegal Run transition."""
    state = record["state"] if record else "none"
    return HTTPException(
        409,
        f"state: cannot {action} in state {state} "
        f"(expected {expected})")


def _validate_duration_sec(value) -> float | None:
    """P14: planned duration (A94) — None = no auto-completion, else
    1–3600 s of sim time. Shared by create and the READY-start override."""
    if value is None:
        return None
    try:
        duration_sec = float(value)
    except (TypeError, ValueError):
        raise HTTPException(400, "durationSec must be a number")
    if not (1 <= duration_sec <= 3600):
        raise HTTPException(400, "durationSec must be 1-3600")
    return duration_sec


class EngineManager:
    def __init__(self):
        self.demo = DemoAdapter()
        self.adapter = self.demo
        self.carla = CARLAAdapter()
        self.connected = False
        self.adapter_name = "demo"
        self.map_id = "Town03"
        self.status = "idle"          # idle | running | paused | stopped
        self.run_id: Optional[str] = None
        self.run_config: dict = {}
        self.started_at: Optional[str] = None
        self._loop_task: Optional[asyncio.Task] = None
        self.lock = asyncio.Lock()
        # Phase 4: sensor suite (seeded noise) for precision scans.
        self.sensor_suite = SensorSuite(seed=42)
        # P13: the current Run record (state machine + immutable binding).
        self.run_record: Optional[dict] = None
        # P13: stop requested while INITIALIZING (no loop task yet).
        self._stop_during_init = False
        # P14: WS message sequence (per-manager, monotonic across
        # reconnects so a client can compute exactly which frames it
        # missed; §12: every WS message carries type/runId/timestamp/
        # sequence/payload).
        self._ws_seq = 0
        # P14: sim time accumulated by the tick loop (DT per step, same
        # as both adapters advance per tick); drives the planned-duration
        # completion check (A94). Reset on every _begin_execution.
        self._run_sim_time = 0.0
        # P15: 当前执行的录制缓冲；执行结束归档后置回 None。
        self._recorder: dict | None = None
        self._creating_run = False
        self._starting_run = False
        self._start_outcome_unknown = False
        self._gateway_executor = None
        self._gateway_archive = None
        self._gateway_action_busy = False
        self._gateway_loop_task = None
        self._gateway_loop_requested_action = None

    def next_ws_seq(self) -> int:
        """P14: allocate the next WS message sequence number."""
        self._ws_seq += 1
        return self._ws_seq

    # -- P15 回放录制 ------------------------------------------------------
    def _start_recording(self, record: dict) -> None:
        """开始录制一次执行（在 _begin_execution 内调用）。"""
        self._guard_gateway_execution(record, "record")
        self._recorder = {
            "runId": self.run_id,
            "recordId": record.get("id"),
            "scenarioId": record.get("scenarioId"),
            "scenarioName": record.get("scenarioName"),
            "version": record.get("version"),
            "snapshotHash": record.get("snapshotHash"),
            "engine": record.get("engine"),
            "sampleRateHz": round(1.0 / DT, 1),
            "frames": [],
            "truncated": False,
        }

    def _record_frame(self) -> None:
        """采样当前快照为一帧并追加到录制缓冲（同步，步进后调用）。"""
        if self.run_record and self.run_record.get("executionTarget") == "carla-gateway":
            return
        rec = self._recorder
        if rec is None or self.adapter is None:
            return
        try:
            snap = self.adapter.snapshot()
        except Exception:
            logger.warning("Replay recording: snapshot failed, frame skipped",
                           exc_info=True)
            return
        frames = rec["frames"]
        if len(frames) >= MAX_REPLAY_FRAMES:
            if not rec["truncated"]:
                rec["truncated"] = True
                logger.warning(
                    "Replay recording truncated at %d frames (run %s)",
                    MAX_REPLAY_FRAMES, rec.get("runId"))
            return
        frames.append(_frame_from_snapshot(snap))

    def _archive_replay(self, record: dict) -> dict | None:
        """把录制缓冲归档为回放记录文件（终态时调用）。

        写入失败不中断运行：记日志并在 Run 记录上标注录制不完整。
        归档后清空缓冲（幂等：同一执行只归档一次）。
        """
        if record.get("executionTarget") == "carla-gateway":
            return None
        rec = self._recorder
        self._recorder = None
        if rec is None:
            return None
        frames = rec["frames"]
        if not frames:
            return None
        gaps = _compute_replay_gaps(frames)
        if rec["truncated"]:
            # 截断：尾部从最后一帧之后到终态快照为止无记录。
            try:
                last = frames[-1]
                final_id = (self.adapter.snapshot().get("frameId")
                            if self.adapter is not None else None)
                if (isinstance(final_id, int)
                        and isinstance(last.get("frameId"), int)
                        and final_id > last["frameId"]):
                    gaps.append({
                        "fromFrameId": last["frameId"] + 1,
                        "toFrameId": final_id,
                        "fromSimTime": last.get("simTime"),
                        "toSimTime": None,
                    })
            except Exception:
                logger.warning("Replay archive: tail gap unreadable (run %s)",
                               rec.get("runId"), exc_info=True)
        events: list[dict] = []
        sim = getattr(self.adapter, "sim", None)
        if sim is not None:
            try:
                events = [dict(e) for e in (getattr(sim, "events", None) or [])]
            except Exception:
                logger.warning("Replay archive: events unreadable (run %s)",
                               rec.get("runId"), exc_info=True)
        replay_record = {
            "formatVersion": REPLAY_FILE_FORMAT_VERSION,
            "runId": rec["runId"],
            "recordId": rec["recordId"],
            "scenarioId": rec["scenarioId"],
            "scenarioName": rec["scenarioName"],
            "version": rec["version"],
            "snapshotHash": rec["snapshotHash"],
            "engine": rec["engine"],
            "terminalState": record.get("state"),
            "terminalReason": record.get("stateReason"),
            "sampleRateHz": rec["sampleRateHz"],
            "frameCount": len(frames),
            "durationSec": frames[-1].get("simTime"),
            "truncated": bool(rec["truncated"]),
            "gaps": gaps,
            "events": events,
            "frames": frames,
            "createdAt": datetime.now(timezone.utc).isoformat(),
        }
        try:
            replay_store.save(replay_record)
        except OSError:
            logger.warning("Replay archive failed (run %s)",
                           rec.get("runId"), exc_info=True)
            record["replayNote"] = "recording incomplete: archive failed"
            return None
        return replay_record

    async def snapshot(self) -> dict:
        if self.run_record and self.run_record.get("executionTarget") == "carla-gateway":
            execution = self.run_record.get("gatewayExecution") or {}
            confirmed = execution.get("clock")
            phase = execution.get("confirmedPhase") or self.run_record["state"]
            unknown = self.run_record.get("gatewayOutcomeUnknown") is True
            if unknown:
                reason = f"gateway action outcome is unknown; last provider-confirmed phase is {phase}; only receipt/status reconciliation is available"
            elif confirmed:
                reason = f"gateway provider confirmed {phase}; frame/simulationTime are from its last confirmed receipt; no Demo recording, external AI or complete evaluation is implied"
            else:
                reason = "gateway Run has no provider-confirmed execution clock; inspect its current preflight or initialization result"
            return {"runId": self.run_record.get("runId"), "source": "carla-gateway",
                    "status": "unknown" if unknown else self.run_record["state"].lower() if confirmed else "unavailable",
                    "frameId": confirmed.get("frame") if confirmed else None,
                    "simulationTime": confirmed.get("simulationTime") if confirmed else None, "ego": None,
                    "npcs": [], "events": [], "collisions": None, "nearMisses": None,
                    "executionReady": False,
                    "reason": reason}
        async with self.lock:
            return self.adapter.snapshot()

    async def _loop(self):
        """Tick dt every 50 ms * (1/timeScale) while RUNNING."""
        try:
            while self.status in ("running", "paused"):
                self._guard_gateway_execution(self.run_record, "step")
                if self.status == "running":
                    async with self.lock:
                        await self.adapter.step()
                    # P15: 每步采样一帧（在完成判定之前，含终态那一步）。
                    self._record_frame()
                    # P14: planned-duration completion (A94). Each step
                    # advances sim time by exactly DT on both adapters,
                    # so the manager accumulation is exact in the normal
                    # path; the reason string uses the authoritative
                    # snapshot simTime (see _finish_complete).
                    self._run_sim_time += DT
                    record = self.run_record
                    if (record is not None
                            and record["state"] == "RUNNING"
                            and record.get("durationSec")
                            and self._run_sim_time >= record["durationSec"]):
                        await self._finish_complete(record)
                        return
                    ts = self.run_config.get("timeScale", 1.0) or 1.0
                    await asyncio.sleep(max(DT / max(ts, 0.1), 0.005))
                else:
                    await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            pass

    # -- P13 Run record / state machine --------------------------------------

    @staticmethod
    def _guard_gateway_execution(record, action):
        if record and record.get("executionTarget") == "carla-gateway":
            raise HTTPException(409, f"executionTarget carla-gateway cannot {action}: use an enabled explicit gateway lifecycle action; no fallback is allowed")

    async def execution_preflight(self, cfg, *, bound=None):
        return await execution_preflight(cfg, resolve_scene=self._resolve_binding,
            resolve_algorithm=lambda reference: _resolve_algorithm_version(reference)[0],
            gateway=gateway_client, bound=bound, transport_enabled=gateway_execution_enabled())

    def _gateway_adapter(self):
        if self._gateway_executor is None:
            self._gateway_executor = GatewayExecutionAdapter(gateway_client)
        return self._gateway_executor

    async def _gateway_confirmed(self, record, result):
        # The gateway has already committed the command. A disconnected
        # caller must not drop a confirmed frame or free admission while the
        # corresponding checkpoint is being written.
        committed = asyncio.create_task(self._apply_gateway_confirmation(record, result))
        try:
            return await asyncio.shield(committed)
        except asyncio.CancelledError:
            await committed
            raise

    async def _apply_gateway_confirmation(self, record, result):
        action = result.get("action")
        if not action:
            return record
        receipt = result.get("receipt") or {}
        evidence = receipt.get("result") or {}
        if action in {"step", "advance"}:
            if evidence.get("collisionStopRequired") is True:
                record["collisionStopRequired"] = True
            algorithm = ((record.get("executionBinding") or {}).get("algorithm") or {}).get("snapshot")
            sensor_rest = is_sensor_rest(algorithm)
            decision = None
            if sensor_rest:
                step = evidence.get("algorithmStep")
                clock = evidence["frame"]
                previous = record.get("lastSensorAlgorithmDecision")
                try:
                    gateway = record["executionBinding"]["gateway"]
                    sensors = sensor_rest_sensors(gateway, algorithm["params"]["sensors"])
                    measurement = evidence.get("recordedFrame")
                    previous_clock = result.get("previousClock")
                    if not previous_clock or set(sensors) != set(algorithm["params"]["sensors"]):
                        raise ValueError("sensor REST: receipt clock or binding is incomplete")
                    validate_recorded_frame(measurement, {"frame": clock, "simulationTime": evidence["simulationTime"]},
                        gateway["source"]["egoId"])
                    decision = validate_sensor_rest_step(step, measurement, sensors,
                        first_frame=previous is None, input_clock=previous_clock)
                except (ValueError, TypeError, KeyError):
                    logger.warning("Invalid sensor REST step evidence for run %s", record.get("runId"), exc_info=True)
                if decision is None:
                    record["lastSensorAlgorithmDecision"] = {"state": "invalid-evidence", "inputFrame": None,
                        "outputFrame": clock, "reason": "sensor REST evidence missing or inconsistent; stop the Run"}
                else:
                    record["lastSensorAlgorithmDecision"] = {key: decision[key] for key in ("state", "reason", "requestId") if key in decision}
                    record["lastSensorAlgorithmDecision"].update(inputFrame=step["observation"]["frame"], outputFrame=clock)
                record["gatewayExecution"]["algorithmRuntimeConnected"] = bool(decision and decision["state"] == "applied")
            archive = self._gateway_archive
            continuous = result.get("continuousSensorLoop") is True
            before_checkpoints = archive.frames_written if continuous and archive is not None else 0
            if archive is not None:
                try:
                    await asyncio.to_thread(archive.append, receipt,
                        include_algorithm_step=not sensor_rest or decision is not None)
                except (OSError, ValueError, KeyError, TypeError):
                    record["replayNote"] = "CARLA evidence capture incomplete; see replay gaps"
                    logger.warning("CARLA evidence checkpoint failed for run %s", record.get("runId"),
                                   exc_info=True)
            if continuous and (archive is None or archive.frames_written != before_checkpoints + 1):
                loop = record["algorithmLoop"]
                loop["checkpointFailures"] += 1
                reason = "confirmed CARLA advance is missing its durable replay checkpoint"
                loop["lastError"] = f"{loop['lastError']}; {reason}" if loop["lastError"] else reason
                record["replayNote"] = "CARLA replay evidence incomplete after a confirmed advance"
            if not sensor_rest:
                step = evidence.get("algorithmStep") or {}
                observation = step.get("observation") or {}
                if observation.get("brakePluginPolicy"):
                    gateway_state = record["gatewayExecution"]
                    gateway_state["algorithmRuntimeConnected"] = (observation.get("brakePluginOutput") is not None
                        and observation["brakePluginPolicy"].get("state") == "ok")
                    record["lastBrakeDecision"] = {
                        "frame": observation.get("frame"), "policy": observation["brakePluginPolicy"],
                        "requested": observation.get("brakePluginOutput"), "local": observation.get("brakingOutput"),
                        "applied": step.get("control")}
        if action == "initialize":
            if record["state"] == "CREATED":
                self._transition(record, "VALIDATING", "resumed confirmed initialization")
                self._transition(record, "INITIALIZING", "gateway initialization confirmed")
            self._transition(record, "READY", "provider confirmed existing-session initialization")
        elif action == "start":
            self.run_id = record["pendingRunId"]
            record["runId"] = self.run_id
            if evidence.get("rawSensorArchiveError") in RAW_SENSOR_ERRORS:
                record["rawSensorArchiveError"] = evidence["rawSensorArchiveError"]
            try:
                self._gateway_archive = CarlaRunArchive(replay_store, record, evidence)
            except (TypeError, ValueError, KeyError):
                self._gateway_archive = None
                record["replayNote"] = "CARLA recording could not be bound to the confirmed start"
                logger.warning("CARLA archive setup failed for run %s", self.run_id, exc_info=True)
            self.started_at = _now()
            self.status = "running"
            self._transition(record, "RUNNING", "provider confirmed explicit external-step start; no automatic algorithm loop")
        elif action == "pause":
            self.status = "paused"; self._transition(record, "PAUSED", "provider confirmed pause")
        elif action == "resume":
            self.status = "running"; self._transition(record, "RUNNING", "provider confirmed resume")
        elif action == "stop":
            record["gatewayExecution"]["algorithmRuntimeConnected"] = False
            if record["state"] != "STOPPING":
                self._transition(record, "STOPPING", "provider confirmed stop requested")
            self.status = "stopped"; self._transition(record, "STOPPED", "provider confirmed stop")
            archive, self._gateway_archive = self._gateway_archive, None
            if archive is not None:
                try:
                    replay = await asyncio.to_thread(archive.finish, record["stateReason"], _now(),
                        raw_sensor_archive=evidence.get("rawSensorArchive"),
                        raw_sensor_archive_error=evidence.get("rawSensorArchiveError") or record.get("rawSensorArchiveError"),
                        collision_evidence=evidence.get("collisionEvidence"))
                except (OSError, ValueError, KeyError, TypeError):
                    record["replayNote"] = "CARLA replay publication failed; durable checkpoints retained"
                    logger.warning("CARLA replay publication failed for run %s", record.get("runId"),
                                   exc_info=True)
                else:
                    if replay is not None:
                        recording = replay["recording"]
                        raw_summary = recording.get("rawSensorArchive")
                        if recording.get("rawSensorArchiveError"):
                            record["rawSensorArchiveError"] = recording["rawSensorArchiveError"]
                        if raw_summary is not None:
                            record["rawSensorArchive"] = raw_summary
                            note = f"CARLA raw-sensor coverage {recording['rawSensorCoverage']}"
                        elif recording.get("rawSensorArchiveError"):
                            note = "CARLA raw-sensor archive evidence was rejected"
                        else:
                            note = "partial CARLA replay; raw sensors unavailable"
                        collision = recording.get("collisionEvidence")
                        if collision is not None:
                            record["collisionEvidence"] = collision
                            note += f"; {collision['sampleCount']} confirmed native collision events (sparse coverage)"
                        else:
                            note += "; collision events unavailable"
                        if recording.get("collisionEvidenceError"):
                            record["collisionEvidenceError"] = recording["collisionEvidenceError"]
                        record["replayNote"] = note
                        await _auto_evaluate_run(record)
                    elif record.get("replayNote") is None:
                        record["replayNote"] = "No native step evidence was received for this Run"
            if (record.get("algorithmLoop") or {}).get("checkpointFailures"):
                record["replayNote"] = "CARLA replay evidence incomplete after a confirmed advance; check replay gaps and coverage"
        record["executionReady"] = False
        record["gatewayOutcomeUnknown"] = False
        return record

    def _active_gateway_loop(self):
        task = self._gateway_loop_task
        return task if task is not None and not task.done() else None

    async def gateway_action(self, action, payload=None, *, record_id=None, continuous=False):
        if local_versions.switching():
            raise HTTPException(409, "CARLA version switch in progress")
        owner = self._active_gateway_loop()
        if owner is not None and owner is not asyncio.current_task():
            raise HTTPException(409, "the active gateway loop owns Run actions; pause or stop the loop first")
        if continuous and (owner is not asyncio.current_task() or action != "advance"):
            raise HTTPException(409, "continuous advance requires the active gateway loop")
        if self._gateway_action_busy:
            raise HTTPException(409, "one gateway lifecycle action is in flight; nothing was queued")
        self._gateway_action_busy = True
        try:
            return await self._gateway_action_admitted(action, payload, record_id=record_id, continuous=continuous)
        finally:
            self._gateway_action_busy = False

    async def _gateway_action_admitted(self, action, payload=None, *, record_id=None, continuous=False):
        record = self.run_record
        if not record or record.get("executionTarget") != "carla-gateway" or record_id and record_id != record["id"]:
            raise HTTPException(404, "matching CARLA gateway Run record not found")
        if not gateway_execution_enabled():
            self._guard_gateway_execution(record, action)
        allowed = {"initialize": {"CREATED", "INITIALIZING"}, "start": {"READY"},
            "pause": {"RUNNING"}, "resume": {"PAUSED"}, "step": {"PAUSED"},
            "advance": {"RUNNING"}, "stop": {"READY", "RUNNING", "PAUSED", "STOPPING"}}
        if action not in allowed or record["state"] not in allowed[action]:
            raise _run_illegal(record, action, ", ".join(sorted(allowed.get(action, set()))))
        if record.get("gatewayOutcomeUnknown"):
            raise HTTPException(409, "gateway action result is unknown; use read-only reconciliation")
        if record.get("collisionStopRequired") and action in {"step", "advance", "resume"}:
            raise HTTPException(409, "native_collision_stop_required")
        algorithm = ((record.get("executionBinding") or {}).get("algorithm") or {}).get("snapshot")
        sensor_rest = is_sensor_rest(algorithm)
        if sensor_rest and action in {"step", "advance"}:
            if payload not in (None, {}):
                raise HTTPException(409, "bound sensor REST algorithm owns this Run's control input")
            state = (record.get("lastSensorAlgorithmDecision") or {}).get("state")
            if state in {"safe-stop", "invalid-evidence"}:
                raise HTTPException(409, "sensor REST Run requires stop after safety or evidence failure")
            state = (record.get("algorithmLoop") or {}).get("state")
            if state in {"failed", "unknown", "reconciled-stop-required", "cancelled"}:
                raise HTTPException(409, "sensor REST Run requires stop after a failed or interrupted loop")
        if self._creating_run or self._starting_run:
            raise HTTPException(409, "Run creation/start admission is in flight")
        try:
            if action == "initialize" and record["state"] == "CREATED":
                report = await self.execution_preflight({"executionTarget": "carla-gateway"}, bound=record["executionBinding"])
                hard = {"scene_binding", "algorithm_binding", "algorithm_contract", "gateway_available",
                        "gateway_connected", "gateway_identity", "gateway_clock", "gateway_run_lifecycle"}
                if sensor_rest:
                    hard.add("gateway_algorithm_sensors")
                checks = {row["name"]: row["passed"] for row in report["checks"]}
                if not all(checks.get(key) is True for key in hard):
                    raise HTTPException(409, "gateway initialization preflight gates failed")
                if sensor_rest:
                    status = await gateway_client.execute_request("GET", "/api/engine/execution/status")
                    capabilities = status.get("providerCapabilities") if isinstance(status, dict) else None
                    if (not isinstance(capabilities, dict) or status.get("enabled") is not True
                            or capabilities.get("sensorRestAlgorithm") is not True):
                        raise HTTPException(409, "the deployed CARLA gateway does not declare the sensor REST runtime")
                    record["algorithmLoopMaxSteps"] = algorithm_loop_limit(status)
                self._transition(record, "VALIDATING", "explicit gateway initialization requested")
                self._transition(record, "INITIALIZING", "acquiring existing-world lease and preparing bound scene")
            adapter = self._gateway_adapter()
            if not continuous:
                return await self._gateway_confirmed(record, await adapter.perform(record, action, payload))
            started = perf_counter()
            result = await adapter.perform(record, action, payload, continuous=True)
            received = perf_counter()
            result["continuousSensorLoop"] = True
            await self._gateway_confirmed(record, result)
            finished = perf_counter()
            timing = {**result.get("adapterTimingMs", {}),
                "platformConfirmationMs": round((finished - received) * 1000, 3),
                "totalMs": round((finished - started) * 1000, 3)}
            provider = result["receipt"]["result"].get("providerTimingMs")
            if (isinstance(provider, dict) and 0 < len(provider) <= 12
                    and all(type(key) is str and len(key) <= 40 and type(value) in (int, float)
                            and 0 <= value < 2**53 and math.isfinite(value) for key, value in provider.items())):
                timing["provider"] = provider
            record["algorithmLoop"]["stageTimingsMs"].append(timing)
            return record
        except GatewayOutcomeUnknown as exc:
            record["gatewayOutcomeUnknown"] = True
            record["stateReason"] = str(exc)
            raise HTTPException(409, str(exc)) from None
        except EngineGatewayError as exc:
            self._apply_collision_rejection(record)
            if record["state"] == "INITIALIZING" and not record.get("gatewayExecution", {}).get("pending"):
                self._transition(record, "FAILED", str(exc))
            raise HTTPException(409, str(exc)) from None

    @staticmethod
    def _apply_collision_rejection(record):
        receipt = (record.get("gatewayExecution") or {}).get("lastReceipt") or {}
        if receipt.get("status") == "rejected" and receipt.get("code") == "native_collision_stop_required":
            record["collisionStopRequired"] = True

    async def reconcile_gateway(self, record_id):
        owner = self._active_gateway_loop()
        if owner is not None and owner is not asyncio.current_task():
            raise HTTPException(409, "the active gateway loop owns reconciliation; nothing was queued")
        if self._gateway_action_busy:
            raise HTTPException(409, "a gateway action is in flight; no reconciliation was queued")
        self._gateway_action_busy = True
        try:
            return await self._reconcile_gateway_admitted(record_id)
        finally:
            self._gateway_action_busy = False

    async def _reconcile_gateway_admitted(self, record_id):
        record = self.run_record
        if not record or record.get("executionTarget") != "carla-gateway" or record["id"] != record_id:
            raise HTTPException(404, "CARLA gateway Run not found")
        try:
            result = await self._gateway_adapter().reconcile(record)
            loop = record.get("algorithmLoop")
            if result.get("action") == "advance" and loop and loop["state"] == "unknown":
                result["continuousSensorLoop"] = True
            record["gatewayOutcomeUnknown"] = False
            return await self._gateway_confirmed(record, result)
        except EngineGatewayError as exc:
            if not record.get("gatewayExecution", {}).get("pending"):
                self._apply_collision_rejection(record)
                record["gatewayOutcomeUnknown"] = False
                if record["state"] == "INITIALIZING":
                    self._transition(record, "FAILED", "gateway reconciliation confirmed rejection: " + str(exc))
            raise HTTPException(409, str(exc)) from None
        finally:
            loop = record.get("algorithmLoop")
            if loop and loop["state"] == "unknown" and not record.get("gatewayOutcomeUnknown"):
                loop["state"] = {"STOPPED": "stopped", "PAUSED": "paused"}.get(record["state"], "reconciled-stop-required")

    async def release_gateway(self, record_id):
        if self._gateway_action_busy:
            raise HTTPException(409, "a gateway action is in flight; no release was queued")
        self._gateway_action_busy = True
        try:
            return await self._release_gateway_admitted(record_id)
        finally:
            self._gateway_action_busy = False

    async def _release_gateway_admitted(self, record_id):
        record = self.run_record
        if not record or record.get("executionTarget") != "carla-gateway" or record["id"] != record_id:
            raise HTTPException(404, "CARLA gateway Run not found")
        leased = (record.get("gatewayExecution") or {}).get("lease") or {}
        if record["state"] != "STOPPED" and leased.get("phase") != "LEASED":
            raise _run_illegal(record, "release world lease", "STOPPED or a confirmed uninitialized lease")
        try:
            await self._gateway_adapter().release(record)
            record["gatewayOutcomeUnknown"] = False
            return record
        except GatewayOutcomeUnknown as exc:
            record["gatewayOutcomeUnknown"] = True
            raise HTTPException(409, str(exc)) from None
        except EngineGatewayError as exc:
            raise HTTPException(409, str(exc)) from None

    async def start_baseline_loop(self, record_id, max_steps):
        record, algorithm = self._gateway_loop_binding(record_id, max_steps, limit=LEGACY_ALGORITHM_LOOP_MAX_STEPS)
        if (algorithm.get("type") != "control" or algorithm.get("protocol") != "none"
                or (algorithm.get("params") or {}).get("runtime") != "carla-pid-baseline/v1"):
            raise HTTPException(409, "the bound algorithm must explicitly declare the CARLA PID functional baseline, not a tested AI")
        configured_limit = (algorithm.get("params") or {}).get("maxSteps")
        if type(configured_limit) is not int or not 1 <= configured_limit <= 60 or max_steps > configured_limit:
            raise HTTPException(400, "maxSteps must not exceed the immutable baseline algorithm limit")
        plugin = algorithm["params"].get("brakePlugin")
        source = ("CARLA official PID / map ground truth / version-bound " + plugin["transport"].upper() + " brake plugin"
                  if plugin else "CARLA official PID / map-ground-truth functional baseline; not tested AI")
        return self._start_gateway_loop(record, max_steps, "baselineLoop", source)

    async def start_algorithm_loop(self, record_id, max_steps):
        record, algorithm = self._gateway_loop_binding(record_id, max_steps, limit=ALGORITHM_LOOP_MAX_STEPS)
        if not is_sensor_rest(algorithm):
            raise HTTPException(409, "continuous algorithm runs require the bound carla-sensor-rest/v1 runtime")
        decision = (record.get("lastSensorAlgorithmDecision") or {}).get("state")
        existing = (record.get("algorithmLoop") or {}).get("state")
        if decision in {"safe-stop", "invalid-evidence"} or existing in {"failed", "unknown", "reconciled-stop-required", "cancelled"}:
            raise HTTPException(409, "sensor REST Run requires stop after safety, evidence or loop failure")
        if record.get("collisionStopRequired"):
            raise HTTPException(409, "native_collision_stop_required")
        if self._gateway_archive is None or self._gateway_archive.truncated:
            raise HTTPException(409, "continuous algorithm runs require an available native replay journal")
        self._check_gateway_loop_start(record)
        self._gateway_action_busy = True
        try:
            record["algorithmLoopMaxSteps"] = await self._gateway_adapter().admit_algorithm_loop(record, max_steps)
        except EngineGatewayError as exc:
            # Admission is read-only; a status failure did not send a command.
            raise HTTPException(409, str(exc)) from None
        finally:
            self._gateway_action_busy = False
        return self._start_gateway_loop(record, max_steps, "algorithmLoop", "CARLA native sensor REST / version-bound control")

    def _gateway_loop_binding(self, record_id, max_steps, *, limit):
        record = self.run_record
        if (not record or record["id"] != record_id or record.get("executionTarget") != "carla-gateway"
                or record["state"] != "RUNNING"):
            raise HTTPException(409, "an initialized and confirmed RUNNING CARLA gateway Run is required")
        if type(max_steps) is not int or not 1 <= max_steps <= limit:
            raise HTTPException(400, f"maxSteps must be an integer from 1 to {limit}")
        algorithm = ((record.get("executionBinding") or {}).get("algorithm") or {}).get("snapshot") or {}
        return record, algorithm

    def _check_gateway_loop_start(self, record):
        if self._active_gateway_loop() is not None:
            raise HTTPException(409, "one gateway loop is already active; nothing was queued")
        if local_versions.switching():
            raise HTTPException(409, "CARLA version switch in progress")
        if record.get("gatewayOutcomeUnknown") or self._gateway_action_busy:
            raise HTTPException(409, "a gateway result is unknown or an action is in flight")
        if not gateway_execution_enabled():
            self._guard_gateway_execution(record, "run a gateway loop")

    def _start_gateway_loop(self, record, max_steps, loop_name, source):
        self._check_gateway_loop_start(record)
        loop = {"state": "running", "completedSteps": 0, "maxSteps": max_steps,
            "startedAt": _now(), "finishedAt": None, "totalWallMs": 0.0, "stepWallMs": [],
            "lastError": None, "source": source}
        if loop_name == "algorithmLoop":
            loop.update(stepP95Ms=None, simulationDurationSec=0., stageTimingsMs=[], checkpointFailures=0)
        record[loop_name] = loop
        self._gateway_loop_requested_action = None
        self._gateway_loop_task = asyncio.create_task(self._run_gateway_loop(record, loop_name), name=f"carla-{loop_name}")
        return record

    async def _run_gateway_loop(self, record, loop_name):
        loop = record[loop_name]
        external = loop_name == "algorithmLoop"
        initial_time = record["gatewayExecution"]["clock"]["simulationTime"]
        began = perf_counter()
        action = "advance"
        started = None
        before_frame = None
        try:
            for _ in range(loop["maxSteps"]):
                if self.run_record is not record:
                    raise HTTPException(409, "Run ownership changed while the gateway loop was active")
                if self._gateway_loop_requested_action:
                    break
                started = perf_counter()
                before_frame = record["gatewayExecution"]["clock"]["frame"]
                await self.gateway_action("advance", {}, record_id=record["id"], continuous=external)
                self._record_gateway_loop_step(loop, record, started, initial_time, external=external)
                if external:
                    policy = record.get("lastSensorAlgorithmDecision") or {}
                else:
                    policy = (record.get("lastBrakeDecision") or {}).get("policy") or {}
                if policy.get("state") in {"safe-stop", "invalid-evidence"}:
                    reason = policy.get("reason") or policy["state"]
                    loop["lastError"] = f"{reason}; {loop['lastError']}" if loop["lastError"] else reason
                if record.get("collisionStopRequired"):
                    reason = "native_collision_stop_required"
                    loop["lastError"] = f"{reason}; {loop['lastError']}" if loop["lastError"] else reason
                if loop["lastError"]:
                    self._gateway_loop_requested_action = "stop"
                    break
            reached_limit = external and loop["completedSteps"] == loop["maxSteps"]
            action = "stop" if reached_limit else self._gateway_loop_requested_action or "stop"
            await self.gateway_action(action, record_id=record["id"])
            if action == "pause" and self._gateway_loop_requested_action == "stop":
                action = "stop"
                await self.gateway_action(action, record_id=record["id"])
            loop["state"] = "paused" if action == "pause" else "stopped"
        except asyncio.CancelledError:
            loop["state"] = "cancelled"
            loop["lastError"] = "gateway runner cancelled; no command is automatically retried"
            raise
        except Exception as exc:
            reason = str(getattr(exc, "detail", exc))
            loop["lastError"] = f"{loop['lastError']}; {reason}" if loop["lastError"] else reason
            loop["state"] = "failed"
            if (not record.get("gatewayOutcomeUnknown") and self.run_record is record
                    and record["state"] in {"RUNNING", "PAUSED", "READY"}
                    and (action == "advance" or action == "pause" and self._gateway_loop_requested_action == "stop")):
                # A rejected advance permits one different action to restore settings.
                # A rejected stop cannot automatically be sent again.
                try:
                    action = "stop"
                    await self.gateway_action("stop", record_id=record["id"])
                except Exception as stop_error:
                    loop["lastError"] += "; stop result: " + str(getattr(stop_error, "detail", stop_error))
            if record.get("gatewayOutcomeUnknown"):
                loop["state"] = "unknown"
                # The original write may have committed. Read its receipt once.
                try:
                    await self.reconcile_gateway(record["id"])
                except Exception:
                    pass
                if not record.get("gatewayOutcomeUnknown"):
                    loop["state"] = {"STOPPED": "stopped", "PAUSED": "paused"}.get(record["state"], "reconciled-stop-required")
                    if (external and action == "advance" and started is not None
                            and record["gatewayExecution"]["clock"]["frame"] == before_frame + 1):
                        self._record_gateway_loop_step(loop, record, started, initial_time, external=True)
        finally:
            loop["totalWallMs"] = round((perf_counter() - began) * 1000, 3)
            loop["finishedAt"] = _now()
            self._gateway_loop_requested_action = None

    @staticmethod
    def _record_gateway_loop_step(loop, record, started, initial_time, *, external):
        loop["completedSteps"] += 1
        loop["stepWallMs"].append(round((perf_counter() - started) * 1000, 3))
        if external:
            elapsed = sorted(loop["stepWallMs"])
            loop["stepP95Ms"] = elapsed[math.ceil(len(elapsed) * .95) - 1]
            loop["simulationDurationSec"] = round(record["gatewayExecution"]["clock"]["simulationTime"] - initial_time, 9)

    async def _request_gateway_loop_action(self, action):
        task = self._active_gateway_loop()
        if task is None or task is asyncio.current_task():
            return False
        record = self.run_record
        if action == "stop" or self._gateway_loop_requested_action != "stop":
            self._gateway_loop_requested_action = action
        await asyncio.shield(task)
        states = {"STOPPED", "PAUSED"} if action == "pause" else {"STOPPED"}
        if self.run_record is not record or record["state"] not in states or record.get("gatewayOutcomeUnknown"):
            raise HTTPException(409, f"gateway loop could not confirm {action}; check the Run status")
        return True

    def _apply_gateway_precheck(self, record, report):
        self._transition(record, "VALIDATING", "CARLA gateway read-only preflight started")
        record["precheck"] = {"passed": False, "checks": copy.deepcopy(report["checks"]),
                              "checkedAt": report["checkedAt"]}
        record["executionReady"] = False
        self._transition(record, "CREATED", "precheck failed: " + "; ".join(
            row["name"] for row in report["checks"] if not row["passed"]))
        return record

    async def _gateway_precheck(self, record):
        report = await self.execution_preflight({"executionTarget": "carla-gateway"},
                                               bound=record["executionBinding"])
        return self._apply_gateway_precheck(record, report)

    def _transition(self, record: dict, to: str, reason: str) -> dict:
        """Move a Run record to `to`, enforcing the transition table.

        Raises HTTPException(409) on an illegal transition. Every
        transition is appended to record["history"] for P14/P15.
        """
        cur = record["state"]
        if to not in RUN_TRANSITIONS.get(cur, ()):
            raise _run_illegal(record, f"transition to {to}", ", ".join(
                RUN_TRANSITIONS.get(cur, ())) or "no further transition")
        record["state"] = to
        record["stateReason"] = reason
        record["updatedAt"] = _now()
        record["history"].append({"state": to, "reason": reason, "at": _now()})
        return record

    def _new_run_record(self, binding: dict, run_cfg: dict) -> dict:
        now = _now()
        return {
            "id": str(uuid.uuid4()), "runId": None,
            "state": "CREATED", "stateReason": "run created",
            "scenarioId": binding["scenarioId"],
            "scenarioName": binding["scenarioName"],
            "versionId": binding["versionId"],
            "version": binding["version"],
            "snapshotId": binding["snapshotId"],
            "snapshotHash": binding["snapshotHash"],
            "engine": self.adapter_name,          # demo | carla (P13: demo labelling)
            "executionTarget": run_cfg.get("executionTarget"),
            "targetOrigin": "explicit" if run_cfg.get("executionTarget") is not None else "legacy",
            "algorithmVersionId": run_cfg.get("algorithmVersionId"),
            "npcCount": run_cfg["npcCount"], "seed": run_cfg["seed"],
            "timeScale": run_cfg["timeScale"],
            # P14: planned duration (A94); None = no auto-completion.
            "durationSec": run_cfg.get("durationSec"),
            "dynamicsModel": run_cfg["dynamicsModel"],
            "participants": run_cfg["participants"],
            # P13: the bound snapshot content itself (deep-copied at
            # creation). Restart / retry re-apply THESE values — they
            # never re-read the scenario store, so a later draft edit
            # cannot change what this Run runs (immutable binding).
            "boundEnvironment": run_cfg.get("environment"),
            "boundParticipants": run_cfg["participants"],
            "boundDynamicsModel": run_cfg["dynamicsModel"],
            "boundDynamicsParams": run_cfg.get("dynamicsParams"),
            # A81: sensor runtime config is NOT part of the snapshot; the
            # note records whether the engine's current sensor config was
            # kept instead of the snapshot's.
            "sensorNote": run_cfg.get("sensorNote"),
            "environmentNote": run_cfg.get("environmentNote"),
            "precheck": None,
            "lastSnapshot": None,
            "history": [{"state": "CREATED", "reason": "run created", "at": now}],
            "createdAt": now, "updatedAt": now,
        }

    def _resolve_binding(self, scenario_id: Optional[str],
                         version_id: Optional[str]) -> dict:
        """Resolve scenarioId + versionId to an immutable snapshot copy.

        versionId None -> latest published version; a scenario without
        versions -> its working draft (noted in the binding). No
        scenarioId -> the default scene, unbound. Returns a binding dict
        with a deep-copied snapshot and its content hash.
        """
        if not scenario_id:
            return {"scenarioId": None, "scenarioName": None,
                    "versionId": None, "version": None,
                    "snapshotId": None, "snapshotHash": None,
                    "snapshot": None, "draftBinding": False}
        sc = scenarios.get(scenario_id)
        if not sc:
            raise HTTPException(404, f"scenario {scenario_id} not found")
        # P12: published versions live in scenario_versions (newest last),
        # not on the scenario dict.
        versions = scenario_versions.get(scenario_id, [])
        version = None
        if version_id:
            version = next((v for v in versions if v["id"] == version_id), None)
            if not version:
                raise HTTPException(
                    404, f"version {version_id} not found in scenario {scenario_id}")
        elif versions:
            version = versions[-1]
        snapshot = copy.deepcopy(version["snapshot"]) if version else \
            copy.deepcopy(sc.get("snapshot"))
        return {"scenarioId": sc["id"], "scenarioName": sc.get("name"),
                "versionId": version["id"] if version else None,
                "version": version["version"] if version else None,
                "snapshotId": snapshot.get("sceneId") if snapshot else None,
                "snapshotHash": _snapshot_hash(snapshot) if snapshot else None,
                "snapshot": snapshot, "draftBinding": version is None}

    def _snapshot_to_run_config(self, binding: dict, cfg: dict) -> dict:
        """Build the effective run config from the binding + overrides.

        Snapshot environment / participants / ego dynamics apply at the
        next Run start (P08/P09/P10 legacy); explicit cfg values override
        the snapshot. Snapshot traffic vehicles are NOT applied — NPC
        spawning still uses the npcCount run parameter (A89).
        """
        snapshot = binding["snapshot"] or {}
        if is_native(snapshot):
            raise HTTPException(400, "native bind-existing snapshots require explicit executionTarget carla-gateway; normalized/Demo adapters cannot interpret them")
        snap_env = snapshot.get("environment") or {}
        snap_ego = snapshot.get("egoVehicle") or {}
        snap_dyn = snap_ego.get("dynamics") or {}
        # P05/A93: snapshot traffic IS the participant list
        # (list[ParticipantEntity]), not a {"participants": [...]} dict.
        snap_traffic = snapshot.get("traffic") or []

        # P13/A63: the snapshot's dynamicsModel reference applies at the
        # next Run start unless the create call overrides it explicitly.
        dynamics_model = cfg.get("dynamicsModel")
        if dynamics_model is None:
            dynamics_model = snap_dyn.get("dynamicsModel") or "kinematic"
        if self.adapter_name == "carla":
            dynamics_model = "carla"
        elif dynamics_model not in ("kinematic", "bicycle"):
            raise HTTPException(400, "dynamicsModel must be 'kinematic' or 'bicycle'")

        npc_count = cfg.get("npcCount", 8)
        if npc_count is None:
            npc_count = 8
        if not (0 <= npc_count <= 16):
            raise HTTPException(400, "npcCount must be 0-16")
        time_scale = cfg.get("timeScale", 1.0)
        if time_scale is None:
            time_scale = 1.0
        if not (0.25 <= time_scale <= 4.0):
            raise HTTPException(400, "timeScale must be 0.25-4.0")

        # P14: planned duration (A94) — a run parameter, not snapshot
        # content; None = no auto-completion.
        duration_sec = _validate_duration_sec(cfg.get("durationSec"))

        participants = cfg.get("participants")
        if participants is None:
            # Snapshot traffic is the participant list itself (A93).
            participants = snap_traffic if isinstance(snap_traffic, list) else []
        if not participants:
            # No participants: keep the pre-fix record shape (None) and
            # skip the validation below — an empty list must not trip the
            # CARLA guard (precheck-failure path depends on this).
            participants = None
        if participants is not None:
            if self.adapter_name == "carla":
                raise HTTPException(400, "participants are Demo-only in P09")
            if not isinstance(participants, list):
                raise HTTPException(400, "participants must be an array")
            if len(participants) > MAX_PARTICIPANTS_PER_RUN:
                raise HTTPException(
                    400, f"at most {MAX_PARTICIPANTS_PER_RUN} participants per run")
            for p in participants:
                if isinstance(p, dict) and p.get("kind") == "vehicle":
                    raise HTTPException(
                        400, "kind 'vehicle' is not a participant — use npcCount for vehicles")
            p_issues = validate_participant_configs(participants)
            if p_issues:
                first = p_issues[0]
                raise HTTPException(400, f"{first.field}: {first.message}")

        return {
            "scenarioId": binding["scenarioId"], "npcCount": npc_count,
            "seed": cfg.get("seed", 42), "timeScale": time_scale,
            "durationSec": duration_sec,
            "dynamicsModel": dynamics_model,
            # P13/A63: snapshot ego dynamics params (P08) apply at Run
            # start; explicit per-run params are not supported — the
            # snapshot is the source of truth.
            "dynamicsParams": _snapshot_dynamics_to_params(snap_dyn) or None,
            "participants": participants,
            # The snapshot environment replaces the engine environment at
            # Run start (P10 legacy, A86); mapped to engine keys
            # (roadFriction -> friction). Empty when unbound.
            "environment": _snapshot_env_to_engine_env(snap_env) if snap_env else None,
            "sensorNote": ("sensor runtime config kept as-is "
                           "(not part of snapshot, A81)") if binding["snapshot"] else None,
            "environmentNote": ("snapshot environment applies at Run start")
            if snap_env else None,
        }

    async def _validate_and_init(self, record: dict, run_cfg: dict) -> dict:
        """VALIDATING -> INITIALIZING -> READY for an existing record.

        Precheck failure returns the record to CREATED with all issues
        (retryable). Initialization failure moves it to FAILED with the
        reason. Returns the record.
        """
        if record.get("executionTarget") == "carla-gateway":
            return await self._gateway_precheck(record)
        if record.get("executionTarget") == "demo" and self.adapter_name != "demo":
            raise HTTPException(409, "executionTarget demo does not match the selected adapter; explicitly connect Demo first")
        # P13: the Demo adapter connects in-process and always succeeds,
        # so auto-connect it before the precheck — a direct start without
        # an explicit connect (P09 behaviour) still runs. CARLA is NOT
        # auto-connected here (host/port live on the connect endpoint);
        # an unconnected CARLA fails the engine_connected precheck item
        # and the Run returns to CREATED with all issues listed.
        if not self.connected and self.adapter_name == "demo":
            await _connect_demo()
        self._transition(record, "VALIDATING", "precheck started")
        probe = {"scenarioId": record["scenarioId"],
                 "algorithmId": "DemoAlgorithm", "repeats": 1, "parameters": {}}
        result = _precheck(probe)
        record["precheck"] = result
        if not result["passed"]:
            self._transition(
                record, "CREATED",
                "precheck failed: " + "; ".join(
                    c["name"] for c in result["checks"] if not c["passed"]))
            return record
        self._transition(record, "INITIALIZING", "initializing engine")
        try:
            # Engine connection (existing connect logic, 30 s timeout).
            # Demo connects in-process and always succeeds, so a direct
            # start without an explicit connect (P09 behaviour) still
            # runs; CARLA must already be connected (host/port live on
            # the connect endpoint) — otherwise this raises -> FAILED.
            if not self.connected:
                if self.adapter_name == "demo":
                    await _connect_demo()
                else:
                    raise RuntimeError(
                        "engine carla is not connected — connect first")
            # Snapshot environment replaces the running engine environment.
            if run_cfg.get("environment"):
                await self.adapter.set_environment(run_cfg["environment"])
            # Snapshot participants / ego dynamics are applied via the
            # adapter run config at start (see _begin_execution).
            if record["scenarioId"]:
                scene_binding = (record.get("executionBinding") or {}).get("scene")
                frozen_scene = ({"id": scene_binding["scenarioId"],
                    "name": scene_binding.get("scenarioName"),
                    "snapshot": copy.deepcopy(scene_binding["snapshot"])}
                    if scene_binding is not None else scenarios[record["scenarioId"]])
                await self.adapter.load_scenario(frozen_scene)
        except Exception as exc:
            self._transition(record, "FAILED", f"initialization failed: {exc}")
            return record
        if self._stop_during_init:
            self._stop_during_init = False
            self._transition(record, "STOPPING", "stop requested during initialization")
            await self._finish_stop(record)
            return record
        self._transition(record, "READY", "engine ready")
        return record

    async def _begin_execution(self, record: dict) -> dict:
        if local_versions.switching():
            raise HTTPException(409, "CARLA version switch in progress")
        if self._starting_run or self._start_outcome_unknown:
            raise HTTPException(409, "a Run start is in flight or has an unknown result; no new start was queued")
        self._starting_run = True
        try:
            return await self._begin_execution_admitted(record)
        finally:
            self._starting_run = False

    async def _begin_execution_admitted(self, record: dict) -> dict:
        """READY -> RUNNING: start the adapter and the tick loop.

        A start failure moves the record to FAILED (with the reason) and
        raises — the failure is kept on the record, never swallowed.
        """
        self._guard_gateway_execution(record, "start")
        if not self.connected:
            # A READY Run whose engine was disconnected meanwhile must not
            # start silently; stop it first, then create a new Run.
            raise _run_illegal(record, "start a run",
                               "READY with a connected engine")
        adapter = self.adapter
        target_binding = (record.get("executionTarget"), record.get("algorithmVersionId"), record.get("snapshotHash"))
        submitted = False
        try:
            async with self.lock:
                if (self.run_record is not record or record["state"] != "READY"
                        or not self.connected or self.adapter is not adapter
                        or target_binding != (record.get("executionTarget"), record.get("algorithmVersionId"), record.get("snapshotHash"))):
                    raise HTTPException(409, "Run identity/state changed before adapter start; expected the bound READY Run")
                submitted = True
                res = await adapter.start_run({
                    "scenarioId": record["scenarioId"],
                    "npcCount": record["npcCount"], "seed": record["seed"],
                    "timeScale": record["timeScale"],
                    "dynamicsModel": record["dynamicsModel"],
                    "dynamicsParams": record.get("boundDynamicsParams"),
                    "participants": record["participants"],
                })
                if (not isinstance(res, dict) or type(res.get("runId")) is not str
                        or not res["runId"].strip() or len(res["runId"]) > 256):
                    raise HTTPException(502, "adapter returned an invalid start receipt; execution outcome is unknown")
                if self.run_record is not record or record["state"] != "READY" or self.adapter is not adapter:
                    self._start_outcome_unknown = True
                    raise HTTPException(409, "Run ownership changed during adapter start; execution outcome is unknown and admission is blocked")
        except asyncio.CancelledError:
            # A cancelled waiter cannot prove a native/to_thread call stopped.
            # Keep admission closed until an explicit future reconciliation.
            if submitted:
                self._start_outcome_unknown = True
                if record["state"] == "READY":
                    self._transition(record, "FAILED", "start cancelled; adapter execution outcome is unknown and further admission is blocked")
            raise
        except HTTPException as exc:
            if submitted:
                self._start_outcome_unknown = True
                if record["state"] == "READY":
                    self._transition(record, "FAILED", f"run start result is unknown: {exc.detail}; further admission is blocked")
            raise
        except Exception as exc:
            if submitted:
                self._start_outcome_unknown = True
            self._transition(record, "FAILED", f"run start failed: {exc}; execution outcome is unknown and further admission is blocked")
            raise HTTPException(500, f"run start failed: {exc}")
        self.run_id = res["runId"]
        self.run_config = {"scenarioId": record["scenarioId"],
                           "npcCount": record["npcCount"],
                           "seed": record["seed"],
                           "timeScale": record["timeScale"],
                           "durationSec": record.get("durationSec"),
                           "dynamicsModel": record["dynamicsModel"],
                           "participants": record["participants"]}
        # P14: the completion clock starts when execution begins.
        self._run_sim_time = 0.0
        record["runId"] = self.run_id
        self.status = "running"
        self.started_at = _now()
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
        self._loop_task = asyncio.create_task(self._loop())
        # P15: 执行开始时启动录制（runId 已定，终态时归档）。
        self._start_recording(record)
        self._transition(record, "RUNNING", "run started")
        return record

    async def create_run(self, cfg: dict) -> dict:
        if local_versions.switching():
            raise HTTPException(409, "CARLA version switch in progress")
        if self._creating_run or self._starting_run or self._start_outcome_unknown or self._gateway_action_busy:
            raise HTTPException(409, "a Run creation is already in flight; no request was queued")
        self._creating_run = True
        try:
            return await self._create_run(cfg)
        finally:
            self._creating_run = False

    async def _create_run(self, cfg: dict) -> dict:
        """POST /engine/run: create a Run bound to an immutable snapshot.

        Runs the CREATED -> VALIDATING -> INITIALIZING -> READY chain and
        returns the record. A record already in RUNNING/PAUSED (or in an
        in-flight non-terminal state) rejects a second creation with 409.
        A CREATED record (precheck failed, nothing executed yet) is
        discarded and replaced — otherwise it would block every later
        Run with no way out.
        """
        try:
            target = execution_target(cfg.get("executionTarget"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if target == "demo" and self.adapter_name != "demo":
            raise HTTPException(409, "executionTarget demo does not match the selected adapter; explicitly connect Demo first")
        if (self.run_record and self.run_record.get("executionTarget") == "carla-gateway"
                and target is None):
            raise HTTPException(409, "the previous Run declared carla-gateway; a new execution target must be explicit")
        if (self.run_record and self.run_record.get("executionTarget") == "carla-gateway"
                and (self.run_record.get("gatewayOutcomeUnknown") or self.run_record.get("gatewayExecution", {}).get("lease") is not None)):
            raise HTTPException(409, "the existing gateway lease/outcome must be reconciled and released before another Run")
        if self.run_record and self.run_record["state"] == "CREATED":
            self.run_record = None
        if self.run_record and self.run_record["state"] not in RUN_TERMINAL:
            raise _run_illegal(
                self.run_record, "create a new run",
                "stop the current run first (STOPPED/COMPLETED/FAILED)")
        if target == "carla-gateway":
            report = await self.execution_preflight(cfg)
            binding = report["binding"]["scene"] or {
                "scenarioId": cfg.get("scenarioId"), "scenarioName": None,
                "versionId": cfg.get("versionId"), "version": None,
                "snapshotId": None, "snapshotHash": None, "snapshot": None}
            run_cfg = {"npcCount": cfg.get("npcCount"), "seed": cfg.get("seed"),
                "timeScale": cfg.get("timeScale"), "durationSec": cfg.get("durationSec"),
                "dynamicsModel": "carla", "participants": None,
                "executionTarget": target, "algorithmVersionId": cfg.get("algorithmVersionId")}
            record = self._new_run_record(binding, run_cfg)
            record.update(engine="carla-gateway", executionBinding=copy.deepcopy(report["binding"]),
                          executionReady=False)
            self.run_record = record
            self.run_id = None
            self.status = "idle"
            return self._apply_gateway_precheck(record, report)
        binding = self._resolve_binding(cfg.get("scenarioId"), cfg.get("versionId"))
        run_cfg = self._snapshot_to_run_config(binding, cfg)
        run_cfg.update(executionTarget=target, algorithmVersionId=cfg.get("algorithmVersionId"))
        record = self._new_run_record(binding, run_cfg)
        report = await self.execution_preflight(cfg)
        record["executionBinding"] = report["binding"]
        self.run_record = record
        return await self._validate_and_init(record, run_cfg)

    async def start_run(self, cfg: dict) -> dict:
        """Legacy start entry (tasks + workstation boot).

        Starts the current Run when it is READY (a conflicting
        scenarioId in cfg is rejected with 409 — a READY Run keeps its
        binding). With no record yet, or a terminal record
        (STOPPED/COMPLETED/FAILED), creates a fresh Run from cfg and
        starts it — the old record keeps its terminal state, so no
        record ever transitions out of a terminal state. Any other
        existing state (RUNNING/PAUSED/CREATED/VALIDATING/INITIALIZING)
        is rejected with 409: use restart for STOPPED/COMPLETED/FAILED,
        retry for FAILED, or create a new Run.
        """
        if self._starting_run or self._start_outcome_unknown or self._creating_run:
            raise HTTPException(409, "Run creation/start is in flight or its result is unknown; no new start was queued")
        record = self.run_record
        try:
            requested_target = execution_target(cfg.get("executionTarget"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if (record and record.get("executionTarget") == "carla-gateway"
                and record["state"] in RUN_TERMINAL and requested_target is None):
            self._guard_gateway_execution(record, "start without an explicit new execution target")
        if record and record["state"] not in RUN_TERMINAL:
            if requested_target is not None and requested_target != record.get("executionTarget"):
                raise HTTPException(409, "executionTarget differs from the bound Run; create a new Run")
            if cfg.get("algorithmVersionId") is not None and cfg["algorithmVersionId"] != record.get("algorithmVersionId"):
                raise HTTPException(409, "algorithmVersionId differs from the bound Run")
        if record and record.get("executionTarget") == "carla-gateway" and record["state"] in ("CREATED", "READY"):
            if gateway_execution_enabled() and record["state"] == "READY":
                return await self.gateway_action("start")
            self._guard_gateway_execution(record, "start")
        if record and record["state"] == "READY":
            if cfg.get("scenarioId") and cfg["scenarioId"] != record["scenarioId"]:
                raise HTTPException(
                    409, "state: a READY run is bound to scenario "
                    f"{record['scenarioId']}; stop it first or start it")
            # P14: a durationSec supplied at start overrides the value
            # stored at creation (same validation); omitting it keeps
            # the stored value. The state machine itself is unchanged.
            if cfg.get("durationSec") is not None:
                record["durationSec"] = _validate_duration_sec(cfg["durationSec"])
            return await self._begin_execution(record)
        if record and record["state"] not in RUN_TERMINAL:
            raise _run_illegal(record, "start a run", "READY")
        # No record, or a terminal record: create (validates +
        # initializes) then start.
        record = await self.create_run(cfg)
        if record["state"] != "READY":
            # Precheck failure (CREATED) or init failure (FAILED): keep
            # the record and its reason, do not silently swallow it.
            raise HTTPException(400, f"run cannot start: {record['stateReason']}")
        return await self._begin_execution(record)

    async def _record_history(self):
        snap = await self.snapshot()
        run_history.append({
            "runId": self.run_id, "scenarioId": self.run_config.get("scenarioId"),
            "seed": self.run_config.get("seed"),
            "npcCount": self.run_config.get("npcCount"),
            "timeScale": self.run_config.get("timeScale"),
            "status": self.status, "startedAt": self.started_at,
            "endedAt": _now(), "frames": snap["frameId"],
            "simulationTime": snap["simulationTime"],
            "collisions": snap["collisions"], "nearMisses": snap["nearMisses"],
            # P17 (additive): BSM counts for the evaluation completeness
            # check (spec §9: at least 4 connected vehicles).
            "bsmCount": snap.get("bsmCount"),
            "bsmVutCount": snap.get("bsmVutCount"),
            # P13: run record fields for P14/P15 reuse.
            "runRecordId": self.run_record["id"] if self.run_record else None,
            "runState": self.run_record["state"] if self.run_record else None,
            "version": self.run_record["version"] if self.run_record else None,
            "snapshotId": self.run_record["snapshotId"] if self.run_record else None,
        })

    async def _finish_stop(self, record: dict) -> dict:
        """STOPPING -> STOPPED: stop the adapter/loop, record history."""
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        if self.status in ("running", "paused"):
            async with self.lock:
                await self.adapter.stop_run()
        self.status = "stopped"
        self._transition(record, "STOPPED", "run stopped")
        # P16 fix: history used to be recorded BEFORE the terminal
        # transition, so runState was "RUNNING"/"PAUSED" for a finished
        # run (exposed by task aggregation, which reads history for
        # older runs). Record after the transition so runState is the
        # terminal state.
        if self.run_id is not None:
            await self._record_history()
        # P15: 终态归档（无录制时为空操作；写入失败不影响停止）。
        self._archive_replay(record)
        # P17: 终态自动测评一次（尽力而为，失败只记日志，绝不影响停止）。
        await _auto_evaluate_run(record)
        return record

    async def _finish_complete(self, record: dict) -> dict:
        """P14: RUNNING -> COMPLETED (planned duration reached, A94).

        Called from the tick loop itself, so the loop task is NOT
        cancelled here — setting status to "completed" makes the loop
        exit after this iteration. The adapter is stopped the same way
        as _finish_stop (sim-level status stays "stopped"; the Run
        record COMPLETED is authoritative). The reason string uses the
        authoritative snapshot simTime, not the accumulated counter.
        """
        if self.status in ("running", "paused"):
            async with self.lock:
                await self.adapter.stop_run()
        self.status = "completed"
        snap = await self.snapshot()
        self._transition(
            record, "COMPLETED",
            f"planned duration {record['durationSec']}s reached "
            f"(simTime {snap['simulationTime']:.1f}s)")
        # P16 fix: see _finish_stop — history is recorded AFTER the
        # terminal transition so runState is COMPLETED, not RUNNING.
        if self.run_id is not None:
            await self._record_history()
        # P15: 终态归档（无录制时为空操作；写入失败不影响完成）。
        self._archive_replay(record)
        # P17: 终态自动测评一次（尽力而为，失败只记日志，绝不影响完成）。
        await _auto_evaluate_run(record)
        return record

    async def stop_run(self) -> dict:
        if await self._request_gateway_loop_action("stop"):
            return self.run_record
        if self._starting_run or self._start_outcome_unknown:
            raise HTTPException(409, "adapter start is in flight or its result is unknown; no stop was sent")
        record = self.run_record
        if record and record.get("executionTarget") == "carla-gateway" and gateway_execution_enabled():
            return await self.gateway_action("stop")
        self._guard_gateway_execution(record, "stop")
        if not record:
            raise HTTPException(400, "no run to stop")
        if record["state"] in ("RUNNING", "PAUSED", "READY"):
            self._transition(record, "STOPPING", "stop requested")
            return await self._finish_stop(record)
        if record["state"] == "INITIALIZING":
            # No loop task yet; the flag makes _validate_and_init finish
            # as STOPPING -> STOPPED instead of READY.
            self._stop_during_init = True
            return record
        raise _run_illegal(record, "stop a run", "RUNNING, PAUSED, READY or INITIALIZING")

    async def pause_run(self) -> dict:
        if await self._request_gateway_loop_action("pause"):
            return self.run_record
        record = self.run_record
        if record and record.get("executionTarget") == "carla-gateway" and gateway_execution_enabled():
            return await self.gateway_action("pause")
        self._guard_gateway_execution(record, "pause")
        if not record:
            raise HTTPException(400, "no run to pause")
        if record["state"] != "RUNNING":
            raise _run_illegal(record, "pause a run", "RUNNING")
        async with self.lock:
            await self.adapter.pause_run()
        self.status = "paused"
        self._transition(record, "PAUSED", "run paused")
        snap = await self.snapshot()
        return {"runId": self.run_id, "status": "paused",
                "frameId": snap["frameId"], "simulationTime": snap["simulationTime"],
                "run": record}

    async def resume_run(self) -> dict:
        record = self.run_record
        if record and record.get("executionTarget") == "carla-gateway" and gateway_execution_enabled():
            return await self.gateway_action("resume")
        self._guard_gateway_execution(record, "resume")
        if not record:
            raise HTTPException(400, "no run to resume")
        if record["state"] != "PAUSED":
            raise _run_illegal(record, "resume a run", "PAUSED")
        async with self.lock:
            await self.adapter.resume_run()
        self.status = "running"
        self._transition(record, "RUNNING", "run resumed")
        snap = await self.snapshot()
        return {"runId": self.run_id, "status": "running",
                "frameId": snap["frameId"], "simulationTime": snap["simulationTime"],
                "run": record}

    async def step_once(self) -> dict:
        record = self.run_record
        if record and record.get("executionTarget") == "carla-gateway" and gateway_execution_enabled():
            return await self.gateway_action("step")
        self._guard_gateway_execution(record, "step")
        if not record:
            raise HTTPException(400, "no run to step")
        if record["state"] != "PAUSED":
            raise _run_illegal(record, "step a run", "PAUSED")
        async with self.lock:
            snap = await self.adapter.step()
        # P15: 暂停时单步也录制一帧。
        self._record_frame()
        return {"runId": self.run_id, "status": "paused",
                "frameId": snap["frameId"], "simulationTime": snap["simulationTime"],
                "state": snap, "run": record}

    async def restart_run(self) -> dict:
        """Restart reuses the bound snapshot + config (A70).

        The same Run record re-enters VALIDATING with its original
        binding; a different scenario requires a new Run.
        """
        record = self.run_record
        if not record:
            raise HTTPException(400, "no run to restart")
        if record["state"] in ("CREATED", "VALIDATING", "INITIALIZING", "READY"):
            raise _run_illegal(record, "restart a run",
                               "RUNNING, PAUSED, STOPPED, COMPLETED or FAILED")
        self._guard_gateway_execution(record, "restart")
        if record["state"] in ("RUNNING", "PAUSED"):
            self._transition(record, "STOPPING", "restart requested")
            await self._finish_stop(record)
        # Re-apply the BOUND snapshot content from the record itself —
        # never re-read the scenario store (immutable binding, A89).
        run_cfg = {"scenarioId": record["scenarioId"],
                   "npcCount": record["npcCount"], "seed": record["seed"],
                   "timeScale": record["timeScale"],
                   "durationSec": record.get("durationSec"),
                   "dynamicsModel": record["boundDynamicsModel"],
                   "dynamicsParams": record.get("boundDynamicsParams"),
                   "participants": record["boundParticipants"],
                   "environment": record["boundEnvironment"]}
        record = await self._validate_and_init(record, run_cfg)
        if record["state"] != "READY":
            raise HTTPException(400, f"run cannot restart: {record['stateReason']}")
        return await self._begin_execution(record)

    async def retry_run(self, run_id: str) -> dict:
        """FAILED -> VALIDATING (retry entry); FAILED may not jump to RUNNING."""
        record = self.run_record
        if not record or record["id"] != run_id:
            raise HTTPException(404, f"run {run_id} not found")
        if record["state"] != "FAILED":
            raise _run_illegal(record, "retry a run", "FAILED")
        if record.get("executionTarget") == "carla-gateway":
            return await self._gateway_precheck(record)
        # Re-apply the BOUND snapshot content from the record itself —
        # never re-read the scenario store (immutable binding, A89).
        run_cfg = {"scenarioId": record["scenarioId"],
                   "npcCount": record["npcCount"], "seed": record["seed"],
                   "timeScale": record["timeScale"],
                   "durationSec": record.get("durationSec"),
                   "dynamicsModel": record["boundDynamicsModel"],
                   "dynamicsParams": record.get("boundDynamicsParams"),
                   "participants": record["boundParticipants"],
                   "environment": record["boundEnvironment"]}
        return await self._validate_and_init(record, run_cfg)

    async def trigger_participant(self, participant_id: str) -> dict:
        """P13: manual trigger for a waiting 'manual' participant."""
        record = self.run_record
        self._guard_gateway_execution(record, "trigger a participant")
        if not record:
            raise HTTPException(400, "no run to trigger a participant in")
        if record["state"] not in ("RUNNING", "PAUSED"):
            raise _run_illegal(
                record, "trigger a participant", "RUNNING or PAUSED")
        if self.adapter_name == "carla":
            raise HTTPException(400, "participants are Demo-only in P09")
        try:
            participant = await self.adapter.trigger_participant(participant_id)
        except KeyError:
            raise HTTPException(404, f"participant {participant_id} not found")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"participant": participant, "run": record}

    async def disconnect(self):
        if self._starting_run or self._start_outcome_unknown:
            raise HTTPException(409, "adapter start is in flight or its result is unknown; no disconnect was sent")
        self._guard_gateway_execution(self.run_record, "disconnect an execution adapter")
        if self.run_record and self.run_record["state"] in (
                "RUNNING", "PAUSED", "INITIALIZING"):
            # Engine dropped mid-run: FAILED with the reason, keep the
            # last state for diagnosis (P13 §4).
            try:
                self.run_record["lastSnapshot"] = await self.snapshot()
            except Exception:
                self.run_record["lastSnapshot"] = None
            if self._loop_task and not self._loop_task.done():
                self._loop_task.cancel()
                try:
                    await self._loop_task
                except asyncio.CancelledError:
                    pass
            self._transition(self.run_record, "FAILED", "engine disconnected")
            # P15: 断开导致的 FAILED 也是终态，归档已有录制。
            self._archive_replay(self.run_record)
            # P17: 断开导致的 FAILED 也自动测评一次（尽力而为）。
            await _auto_evaluate_run(self.run_record)
        async with self.lock:
            await self.adapter.disconnect()
        self.connected = False
        self.status = "idle"
        self.run_id = None
        return {"connected": False}


manager = EngineManager()


def _run_blocks_version_change():
    record = manager.run_record or {}
    return (record.get("state") not in (*RUN_TERMINAL, "CREATED", None)
            or manager._creating_run or manager._starting_run or manager._start_outcome_unknown
            or manager._gateway_action_busy or record.get("gatewayOutcomeUnknown") is True)


app.include_router(create_version_router(ok, _require_perm, _run_blocks_version_change, _audit))


# ---------------------------------------------------------------------------
# P17 evaluation: source gathering + execution (A117)
# ---------------------------------------------------------------------------

def _find_terminal_run(run_id: str) -> tuple[dict | None, dict | None]:
    """Find a Run by execution runId: (live record or None, history or None).

    The live record matches only while it is still the current run; the
    history entry survives after the next run starts (in-memory only —
    a backend restart loses it, the replay archive does not).
    """
    live = manager.run_record
    live_match = live if (live and live.get("runId") == run_id) else None
    history = next((h for h in run_history if h.get("runId") == run_id), None)
    if live_match is None and history is None:
        try:
            archive = replay_store.load(run_id)
        except (FileNotFoundError, ValueError):
            archive = None
        if isinstance(archive, dict) and (archive.get("recording") or {}).get("source") == "carla-gateway":
            history = {"runId": run_id, "runRecordId": archive["recordId"],
                       "runState": archive["terminalState"], "executionTarget": "carla-gateway"}
    return live_match, history


def _task_for_run(run_id: str) -> dict | None:
    for task in test_tasks.values():
        if run_id in (task.get("runIds") or []):
            return task
    return None


async def _gather_evaluation_sources(run_id: str) -> dict:
    """Collect the real data sources for one run's evaluation.

    Live data (scan / step / latency stats) is only gathered while the
    live run is still this run; otherwise liveMatches is False and the
    engine marks those metrics missing — never attribute another run's
    live state to this run.
    """
    live, history = _find_terminal_run(run_id)
    record = live or ({"id": (history or {}).get("runRecordId"),
                       "state": (history or {}).get("runState")}
                      if history else None)
    try:
        replay = replay_store.load(run_id)
    except (FileNotFoundError, ValueError):
        replay = None
    native = ((live or history or {}).get("executionTarget") == "carla-gateway"
              or ((replay or {}).get("recording") or {}).get("source") == "carla-gateway")
    live_matches = live is not None
    scan = None
    step_stats = None
    latency_stats = None
    if live_matches and live.get("executionTarget") != "carla-gateway":
        try:
            snap = await manager.snapshot()
            ego_state, actors = _actors_for_sensors(snap)
            scan = manager.sensor_suite.scan(
                ego_state, actors, snap["simulationTime"], snap["frameId"])
            sim = getattr(manager.adapter, "sim", None)
            if sim is not None:
                step_stats = sim.step_time_stats()
                latency_stats = sim.latency_stats()
        except Exception:  # noqa: BLE001 - a failed scan is missing data
            logger.warning("P17: live scan failed for run %s", run_id,
                           exc_info=True)
            scan = None
    node_info = {} if native else dict(_node_info())
    # Windows has no getloadavg; a missing or unsupported OS probe must
    # not turn an otherwise valid evaluation into HTTP 500. This is a
    # one-minute system load average, never a synthetic CPU percentage.
    node_info["load1Min"] = None
    node_info["load1MinStatus"] = "unsupported"
    node_info["load1MinReason"] = "OS does not expose a load-average probe"
    loadavg_probe = getattr(os, "getloadavg", None)
    if callable(loadavg_probe):
        try:
            load1, _, _ = loadavg_probe()
            if (isinstance(load1, bool)
                    or not isinstance(load1, (int, float))
                    or not math.isfinite(load1) or load1 < 0):
                raise ValueError("invalid one-minute load average")
            node_info["load1Min"] = round(load1, 3)
            node_info["load1MinStatus"] = "available"
            node_info["load1MinReason"] = None
        except (AttributeError, NotImplementedError):
            node_info["load1MinReason"] = "OS load-average probe is unsupported"
        except OSError:
            node_info["load1MinStatus"] = "unavailable"
            node_info["load1MinReason"] = "OS load-average probe failed"
        except (TypeError, ValueError, OverflowError):
            node_info["load1MinStatus"] = "invalid"
            node_info["load1MinReason"] = "OS load-average probe returned invalid data"
    return {
        "runId": run_id,
        "carlaNative": native,
        "recordId": (record or {}).get("id"),
        "history": history,
        "liveRecord": live,
        "replay": replay,
        "liveMatches": live_matches,
        "scan": scan,
        "stepStats": step_stats,
        "latencyStats": latency_stats,
        "nodeInfo": node_info,
        "dynamicsModel": "carla-native" if native else (record or {}).get("boundDynamicsModel"),
        "dynamicsParams": (record or {}).get("boundDynamicsParams"),
    }


def _resolve_rule_for_run(run_id: str, body_rule_version: str | None,
                          body_required: list | None,
                          body_eval_config: dict | None) -> tuple[dict, list, list]:
    """Resolve (rule, required metric ids, config notes) for an evaluation.

    Precedence: explicit body ruleVersion > the owning task's
    evaluationConfig.ruleVersion > the latest rule. The task config's
    required list overrides the rule's required set (unknown ids are
    dropped and noted, never invented). An unknown rule version in an
    explicit request is a 400.
    """
    notes: list[str] = []
    task = _task_for_run(run_id)
    task_config = (task or {}).get("evaluationConfig") or {}
    rule_version = body_rule_version or task_config.get("ruleVersion")
    if rule_version is not None:
        rule = _rule_by_version(str(rule_version))
        if rule is None:
            raise HTTPException(400, f"evaluation rule version '{rule_version}' not found")
    else:
        rule = _latest_rule()
    if rule is None:
        raise HTTPException(400, "no evaluation rule defined")
    required = None
    if body_required is not None:
        required = [m for m in body_required if m in rule["metrics"]]
        dropped = [m for m in body_required if m not in rule["metrics"]]
        if dropped:
            notes.append(f"必填指标忽略未知项：{', '.join(dropped)}")
    elif body_eval_config is not None and body_eval_config.get("required") is not None:
        cfg_required = body_eval_config.get("required") or []
        required = [m for m in cfg_required if m in rule["metrics"]]
        dropped = [m for m in cfg_required if m not in rule["metrics"]]
        if dropped:
            notes.append(f"evaluationConfig 必填指标忽略未知项：{', '.join(dropped)}")
    elif isinstance(task_config.get("required"), list):
        cfg_required = task_config.get("required") or []
        required = [m for m in cfg_required if m in rule["metrics"]]
        dropped = [m for m in cfg_required if m not in rule["metrics"]]
        if dropped:
            notes.append(f"任务 evaluationConfig 必填指标忽略未知项：{', '.join(dropped)}")
    if required is None:
        required = list(rule.get("required") or [])
    return rule, required, notes


async def _execute_evaluation(run_id: str, rule: dict, required: list,
                              notes: list, actor_id: str | None) -> dict:
    """Gather sources, run the engine, persist the evaluation record."""
    sources = await _gather_evaluation_sources(run_id)
    task = _task_for_run(run_id)
    body = _evaluate_engine(metric_latest, dict(rule, required=required), sources)
    now = _now()
    record = {
        "id": str(uuid.uuid4()),
        "runId": run_id,
        "recordId": sources.get("recordId"),
        "taskId": task.get("id") if task else None,
        "ruleId": body["ruleId"],
        "ruleVersion": body["ruleVersion"],
        "status": "completed",
        "verdict": body["verdict"],
        "metrics": body["metrics"],
        "completeness": body["completeness"],
        "events": body["events"],
        "counts": body["counts"],
        "configNotes": notes,
        "createdAt": now,
        "createdBy": actor_id or "system",
    }
    evaluations[record["id"]] = record
    _eval_persist("evaluations", evaluations, record["id"], None)
    return record


async def _auto_evaluate_run(record: dict | None) -> None:
    """Auto-evaluate once when a Run reaches a terminal state.

    Best effort: any failure is logged and never breaks run completion.
    Runs that failed during initialization have no execution data, so
    they are left for manual evaluation.
    """
    if not record:
        return
    run_id = record.get("runId")
    if not run_id:
        return
    if any(e.get("runId") == run_id for e in evaluations.values()):
        return
    try:
        # The owning task's evaluationConfig (rule version + required
        # set) applies to the automatic evaluation too (P17).
        rule, required, _notes = _resolve_rule_for_run(run_id, None, None, None)
        await _execute_evaluation(run_id, rule, required, _notes, "system")
    except Exception:  # noqa: BLE001 - auto-evaluation must never break a run
        logger.warning("P17: auto-evaluation failed for run %s", run_id,
                       exc_info=True)


async def _recover_carla_run_archives():
    """Recover terminal publication and evaluation without contacting CARLA."""
    try:
        await asyncio.to_thread(recover_carla_archives, replay_store)
        archives = await asyncio.to_thread(replay_store.list)
        for archive in archives:
            if (archive.get("recording") or {}).get("source") == "carla-gateway":
                await _auto_evaluate_run(archive)
    except (OSError, ValueError):
        logger.warning("Could not finish CARLA archive recovery", exc_info=True)


# ---------------------------------------------------------------------------
# Engine connect helpers (shared by the endpoint and Run initialization)
# ---------------------------------------------------------------------------

async def _connect_demo() -> bool:
    """Connect the in-process Demo adapter (always succeeds)."""
    async with manager.lock:
        manager.adapter = manager.demo
        await manager.adapter.connect({"adapter": "demo"})
    manager.connected = True
    manager.adapter_name = "demo"
    return True


async def _connect_carla(host, port, map_id):
    """Try to connect the CARLA adapter. On failure the Demo adapter is
    restored and the reason is returned; nothing is left half-connected."""
    async with manager.lock:
        manager.adapter = manager.carla
        res = await manager.carla.connect(
            {"host": host, "port": port, "mapId": map_id})
    if not res.get("connected"):
        manager.adapter = manager.demo
        return res
    manager.connected = True
    manager.adapter_name = "carla"
    manager.map_id = res.get("server", {}).get("map") or manager.map_id
    return res


async def _autoconnect_carla_task():
    """Startup auto-connect for AW_HIL_ADAPTER=carla.

    CARLA needs 1-3 min to boot, so retry every 10 s for up to ~5 min.
    Stops early if the user explicitly connects Demo in the meantime.
    Never raises: on failure the platform simply stays on DemoAdapter.
    """
    host = os.environ.get("CARLA_HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("CARLA_PORT", "2000"))
    except ValueError:
        port = 2000
    map_id = os.environ.get("CARLA_MAP", "Town03")
    for attempt in range(1, 31):
        if manager.connected and manager.adapter_name == "demo":
            print("[startup] user selected Demo; CARLA auto-connect stopped",
                  flush=True)
            return
        try:
            res = await _connect_carla(host, port, map_id)
        except Exception as exc:  # noqa: BLE001 - background task must not die
            res = {"connected": False, "reason": str(exc)}
        if res.get("connected"):
            print(f"[startup] auto-connected to CARLA at {host}:{port} "
                  f"({map_id})", flush=True)
            return
        if attempt == 1 or attempt % 6 == 0:
            print(f"[startup] CARLA auto-connect attempt {attempt}/30 "
                  f"failed: {res.get('reason')}", flush=True)
        await asyncio.sleep(10)
    print("[startup] CARLA auto-connect gave up after 30 attempts; "
          "staying on DemoAdapter", flush=True)


# ---------------------------------------------------------------------------
# Health / root
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/")
async def root():
    return ok({"service": "aw-hil-platform-api", "version": "0.1.0",
               "source": "demo", "docs": "/docs"})


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

async def _request_opendrive_operation(method, source_id, request_id, **kwargs):
    if not gateway_execution_enabled():
        raise HTTPException(503, "opendrive_execution_disabled")
    if method == "GET":
        return await gateway_client.opendrive_request(method, source_id, request_id)
    execution = (manager.run_record or {}).get("gatewayExecution") or {}
    if (local_versions.switching() or _run_blocks_version_change()
            or execution.get("lease") is not None or execution.get("pending") is not None):
        raise HTTPException(409, "opendrive_run_or_engine_change_active")
    manager._gateway_action_busy = True
    try:
        return await gateway_client.opendrive_request(method, source_id, request_id, **kwargs)
    finally:
        manager._gateway_action_busy = False


async def _current_opendrive_source():
    session = (await gateway_client.observe())["session"]
    return {"gatewayId": session["gatewayId"], "worldId": session["source"]["worldId"]}


app.include_router(create_standard_scene_router(
    scenario_storage.data_dir / "source-files", ok, _require_perm, _audit, map_request=_request_opendrive_operation,
    current_map_source=_current_opendrive_source))


@app.get("/api/v1/scenarios")
async def list_scenarios(projectId: str | None = Query(None),
                         status: str | None = Query(None)):
    # P16: filter by project / status (§11 extension).
    out = [{**scenario, "snapshotSchemaVersion": (scenario.get("snapshot") or {}).get("schemaVersion")}
           for scenario in scenarios.values()]
    if projectId is not None:
        out = [s for s in out if s.get("projectId") == projectId]
    if status is not None:
        out = [s for s in out if s.get("status") == status]
    return ok({"scenarios": out})


@app.post("/api/v1/scenarios")
async def create_scenario(request: Request, body: ScenarioCreate):
    actor = _require_perm(request, "write")
    # P16: validate the §11 assignment before building anything.
    assign_err = _validate_scenario_assignment(
        body.projectId, body.code, body.status)
    if assign_err:
        return err(400, assign_err)
    rerr = _validate_resource_ids(body.resourceIds)
    if rerr:
        return err(400, rerr)
    now = _now()
    sc_id = str(uuid.uuid4())
    # P05: an explicit snapshot is validated (field-path issues -> 400);
    # without one, a valid default snapshot is built for the map.
    if body.snapshot is not None:
        issues = validate_scene_snapshot(body.snapshot)
        if issues:
            return err(400, "invalid snapshot: " + "; ".join(
                f"{i.field}: {i.message}" for i in issues))
        snap = parse_scene_snapshot(body.snapshot)
        snap["sceneId"] = sc_id
        map_id = snap["map"]["nativeName"].rsplit("/", 1)[-1] if is_native(snap) else snap["map"]["mapId"]
        env = snap["nativeWeather"] if is_native(snap) else snap["environment"]
    else:
        map_id = (body.map or {}).get("mapId") or manager.map_id
        env = body.environment or {"weather": "clear", "roadFriction": 0.8}
        snap = default_snapshot(
            sc_id, body.name or "Untitled Scenario", map_id,
            weather=env.get("weather", "clear"),
            road_friction=float(env.get("roadFriction", 0.8)),
            created_by="user", created_at=now,
        ).model_dump(mode="json")
    # P16: code — explicit code is used as-is (validated unique above);
    # otherwise derive from the name and dedupe within the project.
    code = body.code.strip() if body.code else _unique_scenario_code(
        body.projectId or None, _derive_scenario_code(body.name, sc_id))
    sc = {
        "id": sc_id,
        "name": body.name or "Untitled Scenario",
        "category": body.category or "urban",
        "tags": body.tags or [],
        "version": 1,
        "engine": body.engine or "CARLA",
        "map": body.map or {"mapId": map_id},
        "environment": copy.deepcopy(env) if is_native(snap) else body.environment or {"weather": "clear", "roadFriction": 0.8},
        "snapshot": snap,
        "currentVersionId": None,
        "createdAt": now, "updatedAt": now,
        "projectId": body.projectId or None,
        "code": code,
        "status": body.status or "active",
        "resourceIds": body.resourceIds or [],
    }
    snap["metadata"]["name"] = sc["name"]
    scenarios[sc["id"]] = sc
    rec = _new_version_record(sc)
    scenario_versions.setdefault(sc["id"], []).append(rec)
    sc["currentVersionId"] = rec["id"]
    # P12: persist (atomic file write); on failure roll the in-memory
    # create back and report 500 so the create never looks saved.
    try:
        _persist_scenario(sc["id"])
    except OSError as exc:
        scenarios.pop(sc["id"], None)
        scenario_versions.pop(sc["id"], None)
        return err(500, f"failed to persist scenario: {exc}")
    _audit(actor, "create", "scenario", sc["id"], sc.get("name") or "")
    return ok(sc)


@app.post("/api/v1/scenarios/capture-existing")
async def capture_existing_scenario(request: Request, body: CaptureExistingScenarioRequest):
    actor = _require_perm(request, "write")
    name = body.name.strip()
    if not name or not same_gateway(body.expectedGateway, body.expectedGateway):
        return err(400, "capture requires a name and complete current gateway/source/sensor identities")
    scenario_id = str(uuid.uuid4())
    try:
        captured = await gateway_client.execute_request("POST", "/api/engine/execution/capture", {
            "sceneId": scenario_id, "name": name, "expectedGateway": copy.deepcopy(body.expectedGateway)})
    except EngineGatewayError as exc:
        raise HTTPException(503, "native capture unavailable: " + str(exc)) from None
    if (type(captured) is not dict or set(captured) != {"snapshot", "profileHash", "observedAt", "limitations"}
            or type(captured["profileHash"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", captured["profileHash"])
            or type(captured["observedAt"]) not in (int, float) or not 0 <= captured["observedAt"] <= 2**53 - 1
            or not math.isfinite(captured["observedAt"]) or type(captured["limitations"]) is not list
            or len(captured["limitations"]) > 64 or any(type(item) is not str or not item.strip() or len(item) > 1024 for item in captured["limitations"])):
        raise HTTPException(502, "native capture response is invalid; no scenario was saved")
    issues = validate_scene_snapshot(captured["snapshot"])
    if issues or not is_native(captured["snapshot"]):
        raise HTTPException(502, "native capture snapshot failed strict validation; no scenario was saved")
    snapshot = parse_scene_snapshot(captured["snapshot"])
    if (snapshot["sceneId"] != scenario_id or snapshot["metadata"]["name"] != name
            or snapshot["captureEvidence"]["observedAt"] != captured["observedAt"]
            or not same_gateway(body.expectedGateway, snapshot["identity"])):
        raise HTTPException(502, "native capture identity or request binding differs; no scenario was saved")
    now = _now()
    native_name = snapshot["map"]["nativeName"]
    scenario = {"id": scenario_id, "name": name, "category": "native-existing", "tags": ["CARLA", "native-capture"],
        "version": 1, "engine": "CARLA", "map": {"mapId": native_name.rsplit("/", 1)[-1], "nativeName": native_name},
        "environment": copy.deepcopy(snapshot["nativeWeather"]), "snapshot": snapshot,
        "currentVersionId": None, "createdAt": now, "updatedAt": now, "projectId": None,
        "code": _unique_scenario_code(None, _derive_scenario_code(name, scenario_id)), "status": "active", "resourceIds": [],
        "capture": {"profileHash": captured["profileHash"], "observedAt": captured["observedAt"],
                    "limitations": copy.deepcopy(captured["limitations"])}}
    scenario["snapshotSchemaVersion"] = snapshot["schemaVersion"]
    record = _new_version_record(scenario, created_by=actor.get("id") or "user")
    scenario["currentVersionId"] = record["id"]
    scenarios[scenario_id] = scenario
    scenario_versions[scenario_id] = [record]
    try:
        _persist_scenario(scenario_id)
    except OSError:
        scenarios.pop(scenario_id, None); scenario_versions.pop(scenario_id, None)
        raise HTTPException(500, "native capture could not be persisted; no business record was retained") from None
    _audit(actor, "capture-existing", "scenario", scenario_id, name)
    return ok(scenario)


@app.post("/api/v1/scenarios/import")
async def import_scenario(request: Request, body: dict):
    actor = _require_perm(request, "write")
    # P12: import accepts two shapes — a raw scenario object, or the
    # export file shape {"scenario": {...}, "versions": [...]} produced
    # by GET /{id}/export (versions are NOT restored: the import gets
    # a fresh v1 record; see A86). Unknown top-level keys are rejected
    # (field-path issues), never silently dropped.
    inner = body
    if isinstance(body.get("scenario"), dict):
        wrapper_issues = _unknown_keys(body, {"scenario", "versions", "format", "formatVersion", "exportedAt"}, "")
        if wrapper_issues:
            return err(400, "invalid import: " + "; ".join(f"{i.field}: {i.message}" for i in wrapper_issues))
        inner = body["scenario"]
    elif "scenario" in body:
        return err(400, "invalid import: 'scenario' must be an object")
    if not isinstance(inner, dict):
        return err(400, "invalid import: body must be an object")
    top_issues = _unknown_keys(inner, {
        "id", "name", "category", "tags", "version", "engine", "map",
        "environment", "snapshot", "createdAt", "updatedAt",
        "currentVersionId", "projectId", "code", "status", "resourceIds",
        "snapshotSchemaVersion", "capture",
    }, "")
    if top_issues:
        return err(400, "invalid import: " + "; ".join(
            f"{i.field}: {i.message}" for i in top_issues))
    for field in ("id", "name", "category", "code", "projectId", "engine", "status"):
        value = inner.get(field)
        if value is not None and not isinstance(value, str):
            return err(400, f"invalid import: {field} must be a string")
    requested_id = inner.get("id")
    # Imported ids also become local filenames. Keep legitimate portable ids,
    # but never allow a client to select an arbitrary path.
    if requested_id and (not re.fullmatch(r"[\w-](?:[\w.-]{0,126}[\w-])?", requested_id)
                         or requested_id.split(".")[0].upper() in {
                             "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                             *(f"LPT{i}" for i in range(1, 10))}):
        return err(400, "invalid import: id must be a portable scene identifier")
    for field in ("resourceIds", "tags"):
        value = inner.get(field)
        if value is not None and (not isinstance(value, list) or any(not isinstance(item, str) for item in value)):
            return err(400, f"invalid import: {field} must be an array of strings")
    for field in ("map", "environment"):
        if inner.get(field) is not None and not isinstance(inner[field], dict):
            return err(400, f"invalid import: {field} must be an object")
    # P16: validate the §11 assignment / resource references. Unlike a
    # fresh create, a colliding code is NOT a 400 here: P12 import
    # always creates a NEW scenario (never overwrites), so the code is
    # deduped with a suffix when it already exists in the project.
    assign_err = _validate_scenario_assignment(
        inner.get("projectId"), None,
        inner.get("status") or "active")
    if assign_err:
        return err(400, "invalid import: " + assign_err)
    rerr = _validate_resource_ids(inner.get("resourceIds"))
    if rerr:
        return err(400, "invalid import: " + rerr)
    now = _now()
    # P12: an imported id that already exists is reassigned a fresh
    # uuid (import always creates a NEW scenario, never overwrites).
    # The reassignment is reported in the response.
    id_reassigned = bool(requested_id) and requested_id in scenarios
    final_id = str(uuid.uuid4()) if id_reassigned else (requested_id or str(uuid.uuid4()))
    sc = {
        "id": final_id,
        "name": inner.get("name") or "Imported Scenario",
        "category": inner.get("category") or "urban",
        "tags": inner.get("tags") or [],
        # P12: import always starts at v1 (a fresh version record is
        # created below); the exported version number is NOT carried
        # over — otherwise the import would claim v2 with no v1 history.
        "version": 1,
        "engine": inner.get("engine") or "CARLA",
        "map": inner.get("map") or {"mapId": manager.map_id},
        "environment": inner.get("environment") or {"weather": "clear", "roadFriction": 0.8},
        "createdAt": now, "updatedAt": now,
        # P16: assignment — explicit code as-is when free, otherwise
        # deduped with a suffix (see above); status defaults to active.
        "projectId": inner.get("projectId") or None,
        "code": _unique_scenario_code(
            inner.get("projectId") or None,
            (inner.get("code").strip() if inner.get("code")
             else _derive_scenario_code(inner.get("name"), final_id))),
        "status": inner.get("status") or "active",
        "resourceIds": inner.get("resourceIds") or [],
    }
    # P05: import with an explicit snapshot validates it; otherwise a
    # default snapshot is built (imported scenes are never snapshot-less).
    if inner.get("snapshot") is not None:
        issues = validate_scene_snapshot(inner["snapshot"])
        if issues:
            return err(400, "invalid snapshot: " + "; ".join(
                f"{i.field}: {i.message}" for i in issues))
        snap = parse_scene_snapshot(inner["snapshot"])
    else:
        try:
            snap = default_snapshot(
                sc["id"], sc["name"], sc["map"]["mapId"],
                weather=sc["environment"].get("weather", "clear"),
                road_friction=float(sc["environment"].get("roadFriction", 0.8)),
                created_by="user", created_at=now,
            ).model_dump(mode="json")
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            return err(400, f"invalid legacy scene map/environment: {exc}")
        issues = validate_snapshot(snap)
        if issues:
            return err(400, "invalid legacy scene: " + "; ".join(f"{i.field}: {i.message}" for i in issues))
    snap["sceneId"] = sc["id"]
    snap["metadata"]["name"] = sc["name"]
    sc["snapshot"] = snap
    if inner.get("snapshotSchemaVersion", snap["schemaVersion"]) != snap["schemaVersion"]:
        return err(400, "import snapshotSchemaVersion differs from the actual snapshot")
    if is_native(snap):
        # Revalidate after assigning imported scenario identity, retaining
        # the canonical UUID requirement for this native schema variant.
        native_issues = validate_scene_snapshot(snap)
        if native_issues:
            return err(400, "invalid native imported identity: " + "; ".join(i.message for i in native_issues))
        sc["map"] = {"mapId": snap["map"]["nativeName"].rsplit("/", 1)[-1], "nativeName": snap["map"]["nativeName"]}
        sc["environment"] = copy.deepcopy(snap["nativeWeather"])
        sc["snapshotSchemaVersion"] = snap["schemaVersion"]
        capture = inner.get("capture")
        if capture is not None:
            if (type(capture) is not dict or set(capture) != {"profileHash", "observedAt", "limitations"}
                    or type(capture["profileHash"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", capture["profileHash"])
                    or capture["observedAt"] != snap["captureEvidence"]["observedAt"]
                    or type(capture["limitations"]) is not list or len(capture["limitations"]) > 64
                    or any(type(text) is not str or not text.strip() or len(text) > 1024 for text in capture["limitations"])):
                return err(400, "invalid native capture evidence in imported scenario")
            sc["capture"] = copy.deepcopy(capture)
    sc["currentVersionId"] = None
    scenarios[sc["id"]] = sc
    rec = _new_version_record(sc)
    scenario_versions.setdefault(sc["id"], []).append(rec)
    sc["currentVersionId"] = rec["id"]
    # P12: persist; on failure roll the import back and report 500.
    try:
        _persist_scenario(sc["id"])
    except OSError as exc:
        scenarios.pop(sc["id"], None)
        scenario_versions.pop(sc["id"], None)
        return err(500, f"failed to persist scenario: {exc}")
    _audit(actor, "import", "scenario", sc["id"], sc.get("name") or "")
    if id_reassigned:
        sc = {**sc, "importedAsNewId": True}
    return ok(sc)


@app.get("/api/v1/scenarios/{scenario_id}/export")
async def export_scenario(scenario_id: str):
    """Download a scenario as a JSON file (P12).

    Body: {"format": "aw-hil-scenario-export", "formatVersion": 1,
    "exportedAt": ..., "scenario": {...}, "versions": [...]} — the
    shape POST /scenarios/import accepts (versions are not restored
    on import, see A86). A file download, not the standard envelope:
    the raw JSON is the file content.
    """
    sc = scenarios.get(scenario_id)
    if not sc:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    payload = {
        "format": "aw-hil-scenario-export",
        "formatVersion": 1,
        "exportedAt": _now(),
        "scenario": sc,
        "versions": scenario_versions.get(scenario_id, []),
    }
    filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", sc.get("name") or scenario_id) + ".json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/v1/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str):
    sc = scenarios.get(scenario_id)
    if not sc:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    return ok({**sc, "snapshotSchemaVersion": (sc.get("snapshot") or {}).get("schemaVersion")})


@app.put("/api/v1/scenarios/{scenario_id}")
async def update_scenario(request: Request, scenario_id: str, body: ScenarioUpdate):
    actor = _require_perm(request, "write")
    sc = scenarios.get(scenario_id)
    if not sc:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    if is_native(sc.get("snapshot")) and any(getattr(body, key) is not None for key in ("snapshot", "map", "environment", "engine")):
        return err(400, "native bind-existing scenes are captured records; the normalized editor cannot alter their source/world constraints")
    # P16: validate the new assignment (project move / code / status /
    # resource references) before touching the draft. The archived
    # check only applies to a real project MOVE — editing a scenario
    # that already belongs to an archived project stays allowed.
    # Empty-string projectId is the unassign sentinel ("" -> None).
    if body.projectId:
        proj = projects.get(body.projectId)
        if not proj:
            return err(400, f"projectId: project {body.projectId} not found")
        if proj.get("status") == "archived":
            return err(400, f"projectId: project '{proj.get('name')}' is archived")
    if body.projectId is not None or body.code is not None:
        new_project = (body.projectId or None
                       if body.projectId is not None
                       else sc.get("projectId"))
        code_to_check = (body.code if body.code is not None
                         else sc.get("code") or "")
        for sid, s in scenarios.items():
            if (sid != scenario_id and s.get("projectId") == new_project
                    and s.get("code") == code_to_check.strip()):
                return err(400, f"code: code '{code_to_check.strip()}' "
                                "already exists in this project")
    if body.status is not None and body.status not in SCENARIO_STATUSES:
        return err(400, f"status: must be one of {', '.join(SCENARIO_STATUSES)}")
    if body.resourceIds is not None:
        rerr = _validate_resource_ids(body.resourceIds)
        if rerr:
            return err(400, rerr)
    # P05: PUT edits the working draft only. It never mutates a
    # published version record (see A46).
    # P12: keep a rollback copy — a failed persist must not leave a
    # half-saved working draft on disk or in memory.
    previous = copy.deepcopy(sc)
    if body.snapshot is not None:
        if is_native(body.snapshot):
            return err(400, "a normalized scene cannot be converted through the old editor; explicitly capture an existing native scene")
        issues = validate_snapshot(body.snapshot)
        if issues:
            return err(400, "invalid snapshot: " + "; ".join(
                f"{i.field}: {i.message}" for i in issues))
        snap = SceneSnapshot.model_validate(body.snapshot).model_dump(mode="json")
        snap["sceneId"] = scenario_id
        sc["snapshot"] = snap
    for key in ("name", "category", "tags", "engine", "map", "environment"):
        val = getattr(body, key)
        if val is not None:
            sc[key] = val
    # P16: assignment fields (only the ones explicitly sent).
    # Empty-string projectId is the unassign sentinel ("" -> None).
    if body.projectId is not None:
        sc["projectId"] = body.projectId or None
    if body.code is not None:
        sc["code"] = body.code.strip()
    if body.status is not None:
        sc["status"] = body.status
    if body.resourceIds is not None:
        sc["resourceIds"] = body.resourceIds
    sc["updatedAt"] = _now()
    try:
        _persist_scenario(scenario_id)
    except OSError as exc:
        scenarios[scenario_id] = previous
        return err(500, f"failed to persist scenario: {exc}")
    _audit(actor, "update", "scenario", scenario_id, sc.get("name") or "")
    return ok(sc)


@app.post("/api/v1/scenarios/{scenario_id}/validate")
async def validate_scenario(scenario_id: str):
    sc = scenarios.get(scenario_id)
    if not sc:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    # P05: validate the stored snapshot (field-path issues). Legacy
    # flat fields are still checked when no snapshot is present.
    if sc.get("snapshot") is not None:
        issues = validate_scene_snapshot(sc["snapshot"])
    else:
        issues = []
        if not sc.get("name"):
            issues.append(ValidationIssue(field="name", message="name is empty"))
        if not sc.get("category"):
            issues.append(ValidationIssue(field="category", message="category is empty"))
        map_id = (sc.get("map") or {}).get("mapId")
        if map_id and map_id not in MAP_IDS:
            issues.append(ValidationIssue(field="map.mapId", message=f"unknown map {map_id}"))
        if not sc.get("engine"):
            issues.append(ValidationIssue(field="engine", message="engine is empty"))
    return ok({"valid": len(issues) == 0,
               "issues": [{"field": i.field, "message": i.message} for i in issues],
               "scenarioId": scenario_id})


@app.get("/api/v1/scenarios/{scenario_id}/versions")
async def list_scenario_versions(scenario_id: str):
    if scenario_id not in scenarios:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    return ok({"versions": list(scenario_versions.get(scenario_id, []))})


@app.get("/api/v1/scenarios/{scenario_id}/versions/{version_id}")
async def get_scenario_version(scenario_id: str, version_id: str):
    if scenario_id not in scenarios:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    for rec in scenario_versions.get(scenario_id, []):
        if rec["id"] == version_id:
            return ok(rec)
    raise HTTPException(404, f"version {version_id} not found")


@app.post("/api/v1/scenarios/{scenario_id}/versions")
async def publish_version(request: Request, scenario_id: str):
    actor = _require_perm(request, "write")
    sc = scenarios.get(scenario_id)
    if not sc:
        raise HTTPException(404, f"scenario {scenario_id} not found")
    # P05: publishing validates the current snapshot first; an invalid
    # snapshot cannot be published. The new record is immutable.
    if sc.get("snapshot") is not None:
        issues = validate_scene_snapshot(sc["snapshot"])
        if issues:
            return err(400, "cannot publish invalid snapshot: " + "; ".join(
                f"{i.field}: {i.message}" for i in issues))
    sc["version"] = int(sc.get("version") or 1) + 1
    sc["updatedAt"] = _now()
    rec = _new_version_record(sc)
    scenario_versions.setdefault(scenario_id, []).append(rec)
    sc["currentVersionId"] = rec["id"]
    # P12: persist; on failure roll the version bump back.
    try:
        _persist_scenario(scenario_id)
    except OSError as exc:
        scenario_versions[scenario_id] = scenario_versions[scenario_id][:-1]
        sc["version"] = int(sc["version"]) - 1
        sc["currentVersionId"] = (
            scenario_versions[scenario_id][-1]["id"]
            if scenario_versions[scenario_id] else None)
        return err(500, f"failed to persist scenario: {exc}")
    _audit(actor, "publish", "scenario", scenario_id,
           f"version {rec['version']}")
    return ok({"scenario": sc, "version": sc["version"], "id": sc["id"],
               "versionRecord": rec})


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

@app.get("/api/v1/engine/status")
async def engine_status():
    if manager.run_record and manager.run_record.get("executionTarget") == "carla-gateway":
        execution = manager.run_record.get("gatewayExecution") or {}
        return ok({"connected": False, "adapter": "carla-gateway", "engine": "CARLAGateway",
                   "status": manager.run_record["state"].lower(), "capabilities": {},
                   "run": await manager.snapshot() if execution.get("clock") else None,
                   "runRecord": manager.run_record, "mapId": None, "source": "carla-gateway"})
    run = None
    if manager.run_id is not None:
        run = await manager.snapshot()
    caps = await manager.adapter.get_capabilities()
    return ok({
        "connected": manager.connected,
        "adapter": manager.adapter_name,
        "engine": "DemoAdapter" if manager.adapter_name == "demo" else "CARLAAdapter",
        "status": manager.status,
        "capabilities": caps,
        "run": run,
        # P13: the current Run record (state machine + immutable binding).
        "runRecord": manager.run_record,
        "mapId": manager.map_id,
        "source": manager.adapter_name,
    })


@app.get("/api/v1/engine/capabilities")
async def engine_capabilities():
    return ok({
        "adapter": manager.adapter_name,
        "capabilities": await manager.adapter.get_capabilities(),
        "demo": dict(DEMO_CAPABILITIES),
        "carla": await manager.carla.get_capabilities(),
    })


@app.post("/api/v1/engine/connect")
async def engine_connect(body: EngineConnect):
    if type(body.adapter) is not str or body.adapter.lower() not in ("demo", "carla"):
        raise HTTPException(400, "adapter must be demo or carla; carla-gateway is an explicit execution target, not a legacy connect adapter")
    if (body.adapter or "demo").lower() == "carla":
        # Real CARLA server (Phase 5). host/port/mapId come from the
        # request body; defaults: 127.0.0.1:2000, current map.
        res = await _connect_carla(body.host, body.port, body.mapId)
        if not res.get("connected"):
            return err(501, res.get("reason") or CARLA_UNAVAILABLE,
                       status=200)
        return ok({"connected": True, "adapter": "carla",
                   "engine": "CARLAAdapter", "status": manager.status,
                   "server": res.get("server")})
    await _connect_demo()
    return ok({"connected": True, "adapter": "demo",
               "engine": "DemoAdapter", "status": manager.status})


@app.get("/api/v1/engine/carla/lidar")
async def carla_lidar():
    """Latest downsampled LiDAR points from the CARLA ego sensor
    (platform coords, ego-centred). Only available on the CARLA adapter."""
    if manager.adapter_name != "carla":
        return err(501, "LiDAR stream is only available on the CARLA "
                        "adapter — connect with {\"adapter\": \"carla\"}",
                   status=200)
    return ok(manager.carla.latest_lidar())


@app.get("/api/v1/engine/carla/radar")
async def carla_radar():
    """Latest radar detections from the CARLA ego sensor
    (platform coords). Only available on the CARLA adapter."""
    if manager.adapter_name != "carla":
        return err(501, "Radar stream is only available on the CARLA "
                        "adapter — connect with {\"adapter\": \"carla\"}",
                   status=200)
    return ok(manager.carla.latest_radar())


@app.get("/api/v1/engine/carla/radar/accuracy")
async def carla_radar_accuracy():
    """Measured radar error vs NPC ground truth from the live snapshot.
    Only available on the CARLA adapter. Thresholds in the response
    are proposed values, not spec values."""
    if manager.adapter_name != "carla":
        return err(501, "Radar accuracy is only available on the CARLA "
                        "adapter — connect with {\"adapter\": \"carla\"}",
                   status=200)
    return ok(manager.carla.radar_error_stats(manager.adapter.snapshot()))


@app.websocket("/ws/v1/engine/carla/lidar")
async def ws_carla_lidar(ws: WebSocket):
    """Full raw XYZI stream, with one acknowledged frame in flight per client."""
    def snapshot():
        return {"available": manager.adapter_name == "carla" and manager.connected
                and manager.adapter is manager.carla and manager.carla.connected,
                **manager.carla.lidar_stream_snapshot()}
    await serve_lidar_stream(ws, snapshot)


@app.get("/api/v1/engine/carla/camera")
async def carla_camera():
    """Latest CARLA RGB camera frame as JPEG.

    Dev-grade polling transport (~8 Hz from the workstation). The
    production video path is WebRTC (see docs/architecture-carla.md).
    Returns 501 on the Demo adapter, 404 while no frame has arrived yet.
    """
    if manager.adapter_name != "carla":
        return err(501, "Camera stream is only available on the CARLA "
                        "adapter — connect with {\"adapter\": \"carla\"}",
                   status=200)
    latest = manager.carla.latest_camera_jpeg()
    if latest is None:
        raise HTTPException(404, "no camera frame received yet")
    frame, jpeg = latest
    return Response(content=jpeg, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store",
                             "X-Carla-Frame": str(frame)})


@app.post("/api/v1/engine/disconnect")
async def engine_disconnect():
    res = await manager.disconnect()
    return ok(res)


@app.get("/api/v1/engine/maps")
async def list_maps():
    return ok({"maps": MAPS})


@app.post("/api/v1/engine/maps/load")
async def load_map(body: MapLoad):
    manager._guard_gateway_execution(manager.run_record, "load a map")
    if body.mapId not in MAP_IDS:
        raise HTTPException(404, f"unknown map {body.mapId}")
    async with manager.lock:
        await manager.adapter.load_map(body.mapId)
    manager.map_id = body.mapId
    name = next(m["name"] for m in MAPS if m["id"] == body.mapId)
    return ok({"mapId": body.mapId, "name": name})


@app.get("/api/v1/engine/run/state")
async def run_state():
    return ok(await manager.snapshot())


@app.post("/api/v1/engine/preflight")
async def engine_execution_preflight(body: ExecutionPreflightRequest):
    return ok(await manager.execution_preflight(body.model_dump()))


@app.post("/api/v1/engine/run")
async def run_create(request: Request, body: RunCreate):
    """P13: create a Run bound to an immutable snapshot (VALIDATING ->
    INITIALIZING -> READY). The returned record carries the binding
    (scenarioId / version / snapshotId / snapshotHash) and, when the
    precheck fails, the full issue list in `precheck` (state CREATED).
    """
    _require_perm(request, "write")
    record = await manager.create_run({
        "executionTarget": body.executionTarget, "algorithmVersionId": body.algorithmVersionId,
        "expectedGateway": body.expectedGateway,
        "scenarioId": body.scenarioId, "versionId": body.versionId,
        "npcCount": body.npcCount, "seed": body.seed,
        "timeScale": body.timeScale,
        "durationSec": body.durationSec,
        "dynamicsModel": body.dynamicsModel,
        "participants": body.participants,
    })
    return ok(record)


@app.get("/api/v1/engine/run/{run_id}")
async def run_detail(run_id: str):
    """P13: Run detail with binding, state history and precheck result."""
    record = manager.run_record
    if not record or record["id"] != run_id:
        raise HTTPException(404, f"run {run_id} not found")
    return ok(record)


@app.post("/api/v1/engine/run/{run_id}/initialize")
async def run_gateway_initialize(request: Request, run_id: str):
    _require_perm(request, "write")
    return ok(await manager.gateway_action("initialize", record_id=run_id))


@app.get("/api/v1/engine/run/{run_id}/reconcile")
async def run_gateway_reconcile(run_id: str):
    return ok(await manager.reconcile_gateway(run_id))


@app.post("/api/v1/engine/run/{run_id}/advance")
async def run_gateway_advance(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    return ok(await manager.gateway_action("advance", body, record_id=run_id))


@app.post("/api/v1/engine/run/{run_id}/release")
async def run_gateway_release(request: Request, run_id: str):
    _require_perm(request, "write")
    return ok(await manager.release_gateway(run_id))


@app.post("/api/v1/engine/run/{run_id}/baseline-loop")
async def run_gateway_baseline_loop(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    if set(body) != {"maxSteps"}:
        raise HTTPException(400, "baseline loop body requires exactly maxSteps")
    return ok(await manager.start_baseline_loop(run_id, body["maxSteps"]))


@app.post("/api/v1/engine/run/{run_id}/algorithm-loop")
async def run_gateway_algorithm_loop(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    if set(body) != {"maxSteps"}:
        raise HTTPException(400, "algorithm loop body requires exactly maxSteps")
    return ok(await manager.start_algorithm_loop(run_id, body["maxSteps"]))


@app.post("/api/v1/engine/run/{run_id}/retry")
async def run_retry(request: Request, run_id: str):
    """P13: retry a FAILED Run (FAILED -> VALIDATING -> ... -> READY)."""
    _require_perm(request, "write")
    record = await manager.retry_run(run_id)
    return ok(record)


@app.post("/api/v1/engine/run/participants/{participant_id}/trigger")
async def run_trigger_participant(request: Request, participant_id: str):
    """P13: manually trigger a waiting 'manual' participant (RUNNING/PAUSED)."""
    _require_perm(request, "write")
    return ok(await manager.trigger_participant(participant_id))


@app.post("/api/v1/engine/run/start")
async def run_start(request: Request, body: RunStart):
    _require_perm(request, "write")
    data = await manager.start_run({
        "executionTarget": body.executionTarget, "algorithmVersionId": body.algorithmVersionId,
        "expectedGateway": body.expectedGateway,
        "scenarioId": body.scenarioId, "versionId": body.versionId,
        "npcCount": body.npcCount,
        "seed": body.seed, "timeScale": body.timeScale,
        "durationSec": body.durationSec,
        "dynamicsModel": body.dynamicsModel or "kinematic",
        # P09: traffic participants (pedestrians / cyclists).
        "participants": body.participants,
    })
    return ok(data)


@app.post("/api/v1/engine/run/pause")
async def run_pause(request: Request):
    _require_perm(request, "write")
    return ok(await manager.pause_run())


@app.post("/api/v1/engine/run/resume")
async def run_resume(request: Request):
    _require_perm(request, "write")
    return ok(await manager.resume_run())


@app.post("/api/v1/engine/run/stop")
async def run_stop(request: Request):
    _require_perm(request, "write")
    return ok(await manager.stop_run())


@app.post("/api/v1/engine/run/step")
async def run_step(request: Request):
    _require_perm(request, "write")
    return ok(await manager.step_once())


@app.post("/api/v1/engine/run/restart")
async def run_restart(request: Request):
    _require_perm(request, "write")
    return ok(await manager.restart_run())


# ---------------------------------------------------------------------------
# Replay (P15): archived runs, list / paged frames / delete
# ---------------------------------------------------------------------------

@app.get("/api/v1/replays")
async def list_replays():
    """回放列表：仅已归档（终态）Run 的摘要，按归档时间倒序。"""
    return ok({"replays": replay_store.list()})


@app.get("/api/v1/replays/{run_id}")
async def get_replay(
    run_id: str,
    fromFrame: int = Query(0, ge=0),
    toFrame: int = Query(REPLAY_PAGE_SIZE - 1, ge=0),
):
    """取一条回放记录（分页取帧：fromFrame/toFrame 为帧下标，含两端，
    单次上限 REPLAY_PAGE_SIZE 帧）。记录缺失 -> 404；损坏/越界 -> 400。"""
    try:
        record = replay_store.load(run_id)
    except FileNotFoundError:
        raise HTTPException(404, f"replay record not found: {run_id}")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    frames = record.get("frames") or []
    total = len(frames)
    if not total and fromFrame == 0 and (record.get("recording") or {}).get("source") == "carla-gateway":
        return ok({**replay_summary(record), "events": record.get("events") or [], "gaps": record.get("gaps") or [],
                   "frames": [], "fromFrame": 0, "toFrame": -1, "totalFrames": 0})
    if fromFrame >= total:
        raise HTTPException(
            400, f"fromFrame {fromFrame} out of range (total frames: {total})")
    if toFrame < fromFrame:
        raise HTTPException(
            400, f"toFrame {toFrame} must be >= fromFrame {fromFrame}")
    if toFrame - fromFrame + 1 > REPLAY_PAGE_SIZE:
        raise HTTPException(
            400, f"page too large: at most {REPLAY_PAGE_SIZE} frames per call")
    end = min(toFrame, total - 1)
    summary = replay_summary(record)
    return ok({**summary,
               "sampleRateHz": record.get("sampleRateHz"),
               "events": record.get("events") or [],
               "gaps": record.get("gaps") or [],
               "frames": frames[fromFrame:end + 1],
               "fromFrame": fromFrame, "toFrame": end, "totalFrames": total})


@app.delete("/api/v1/replays/{run_id}")
async def delete_replay(run_id: str):
    """删除一条回放归档（只删记录文件，不动场景与 Run 记录）。"""
    if not replay_store.delete(run_id):
        raise HTTPException(404, f"replay record not found: {run_id}")
    return ok({"deleted": run_id})


@app.put("/api/v1/engine/environment")
async def set_environment(request: Request):
    manager._guard_gateway_execution(manager.run_record, "set an execution environment")
    # P10: validate every field and collect ALL field-level issues
    # (previously: raise on the first bad field). Invalid -> HTTP 400
    # with the standard envelope and data.issues = [{field, message}].
    # P12: the body is read as a raw dict so unknown keys (e.g.
    # "roadFriction") are reported instead of silently dropped (A86).
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - malformed JSON is a 400, not a 500
        return err(400, "environment body must be a JSON object")
    if not isinstance(body, dict):
        return err(400, "environment body must be a JSON object")
    issues, updates = validate_environment_update(body)
    if issues:
        return JSONResponse(status_code=400, content={
            "code": 400, "message": "environment invalid",
            "data": {"issues": issues}, "traceId": str(uuid.uuid4()),
        })
    # Derivation (A74): explicit timeOfDay wins; otherwise clockTime,
    # then lighting. Adapters that ignore the new keys (CARLA) simply
    # do not store them — see the capability table (A77).
    if "timeOfDay" not in updates:
        derived = derive_time_of_day(
            lighting=str(updates["lighting"]) if "lighting" in updates else None,
            clock=str(updates["clockTime"]) if "clockTime" in updates else None,
        )
        if derived is not None:
            updates["timeOfDay"] = derived
    async with manager.lock:
        env = await manager.adapter.set_environment(updates)
    return ok(env)


@app.put("/api/v1/engine/vehicle/control")
async def set_vehicle_control(body: VehicleControl):
    manager._guard_gateway_execution(manager.run_record, "send vehicle control")
    updates = {}
    if body.steer is not None:
        updates["steer"] = _clamp(body.steer, -1.0, 1.0)
    if body.throttle is not None:
        updates["throttle"] = _clamp(body.throttle, 0.0, 1.0)
    if body.brake is not None:
        updates["brake"] = _clamp(body.brake, 0.0, 1.0)
    if body.targetSpeed is not None:
        if not (0.0 <= body.targetSpeed <= 30.0):
            raise HTTPException(400, "targetSpeed must be 0-30 m/s")
        updates["targetSpeed"] = body.targetSpeed
    if body.mode is not None:
        if body.mode not in CONTROL_MODES:
            raise HTTPException(400, f"unknown control mode {body.mode}")
        updates["mode"] = body.mode
    if body.emergency is not None:
        updates["emergency"] = bool(body.emergency)
    async with manager.lock:
        control = await manager.adapter.apply_vehicle_control(updates)
    return ok(control)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def _precheck(task: dict) -> dict:
    checks = [
        {"name": "engine_connected", "passed": manager.connected,
         "detail": "DemoAdapter connected" if manager.connected
                   else "engine not connected -- POST /engine/connect first"},
        {"name": "map_loaded", "passed": manager.map_id in MAP_IDS,
         "detail": f"map {manager.map_id} loaded"},
        {"name": "scenario_exists",
         "passed": (not task.get("scenarioId")) or task["scenarioId"] in scenarios,
         "detail": f"scenario {task.get('scenarioId')} exists"
                   if task.get("scenarioId") in scenarios
                   else "no scenario selected (run uses default scene)"},
        {"name": "sensors_ok", "passed": True,
         "detail": "DemoAdapter sensors camera/lidar/radar ok"},
        {"name": "algorithm_configured", "passed": True,
         "detail": "DemoAlgorithm configured"},
        {"name": "storage_ok", "passed": True,
         "detail": "in-memory store available (no Postgres/Redis in this phase)"},
    ]
    return {"passed": all(c["passed"] for c in checks), "checks": checks}


@app.get("/api/v1/tasks")
async def list_tasks():
    return ok({"tasks": list(tasks.values())})


@app.post("/api/v1/tasks")
async def create_task(body: TaskCreate):
    now = _now()
    t = {
        "id": str(uuid.uuid4()),
        "name": body.name or "Untitled Task",
        "scenarioId": body.scenarioId,
        "algorithmId": body.algorithmId or "DemoAlgorithm",
        "repeats": body.repeats or 1,
        "parameters": body.parameters or {},
        "status": "Draft",
        "precheck": None,
        "runs": [],
        "createdAt": now, "updatedAt": now,
    }
    tasks[t["id"]] = t
    return ok(t)


@app.get("/api/v1/tasks/{task_id}")
async def get_task(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    return ok(t)


@app.post("/api/v1/tasks/{task_id}/precheck")
async def task_precheck(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    result = _precheck(t)
    t["precheck"] = result
    t["status"] = "Precheck" if result["passed"] else "Failed"
    t["updatedAt"] = _now()
    return ok(result)


@app.post("/api/v1/tasks/{task_id}/start")
async def task_start(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    if t["status"] not in ("Draft", "Queued", "Precheck", "Failed", "Paused"):
        raise HTTPException(400, f"task in status {t['status']} cannot be started")
    result = _precheck(t)
    t["precheck"] = result
    if not result["passed"]:
        t["status"] = "Failed"
        t["updatedAt"] = _now()
        raise HTTPException(400, "precheck failed: " +
                            "; ".join(c["name"] for c in result["checks"]
                                      if not c["passed"]))
    if manager.status == "paused":
        # P13: a paused Run resumes (start from PAUSED is a 409).
        data = await manager.resume_run()
        t["runs"].append(data["runId"])
    elif manager.status != "running":
        # P13: start_run creates a fresh Run when the record is terminal
        # (STOPPED/COMPLETED/FAILED) and starts a READY record as-is.
        data = await manager.start_run({
            "scenarioId": t.get("scenarioId"), "npcCount": 8,
            "seed": 42, "timeScale": 1.0,
        })
        t["runs"].append(data["runId"])
    else:
        t["runs"].append(manager.run_id)
    t["status"] = "Running"
    t["updatedAt"] = _now()
    return ok(t)


@app.post("/api/v1/tasks/{task_id}/pause")
async def task_pause(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    if t["status"] != "Running":
        raise HTTPException(400, f"task in status {t['status']} cannot be paused")
    if manager.status == "running":
        await manager.pause_run()
    t["status"] = "Paused"
    t["updatedAt"] = _now()
    return ok(t)


@app.post("/api/v1/tasks/{task_id}/stop")
async def task_stop(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    if t["status"] not in ("Running", "Paused", "Queued"):
        raise HTTPException(400, f"task in status {t['status']} cannot be stopped")
    if manager.status in ("running", "paused"):
        await manager.stop_run()
    t["status"] = "Cancelled"
    t["updatedAt"] = _now()
    return ok(t)


@app.post("/api/v1/tasks/{task_id}/retry")
async def task_retry(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    t["status"] = "Queued"
    t["precheck"] = None
    t["updatedAt"] = _now()
    return ok(t)


@app.get("/api/v1/tasks/{task_id}/runs")
async def task_runs(task_id: str):
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, f"task {task_id} not found")
    wanted = set(t.get("runs") or [])
    runs = [r for r in run_history if r["runId"] in wanted]
    if manager.run_id in wanted and manager.status in ("running", "paused"):
        snap = await manager.snapshot()
        runs.append({
            "runId": manager.run_id, "scenarioId": manager.run_config.get("scenarioId"),
            "seed": manager.run_config.get("seed"),
            "npcCount": manager.run_config.get("npcCount"),
            "timeScale": manager.run_config.get("timeScale"),
            "status": manager.status, "startedAt": manager.started_at,
            "endedAt": None, "frames": snap["frameId"],
            "simulationTime": snap["simulationTime"],
            "collisions": snap["collisions"], "nearMisses": snap["nearMisses"],
        })
    return ok({"runs": runs})


# ---------------------------------------------------------------------------
# Management business (P16, spec §8 / §11)
# ---------------------------------------------------------------------------

async def _submit_test_task(task: dict) -> dict:
    """Submit a task: create + start a Run via the P13 flow (reused).

    Raises 400 when the Run cannot start (precheck / init failure) and
    409 when another Run is still live. Only mutates the task after the
    Run has started (runId appended, status -> submitted).
    """
    sc, version = _resolve_scenario_version(task["scenarioVersionId"])
    cfg: dict = {"scenarioId": sc["id"], "versionId": version["id"],
                 "algorithmVersionId": task.get("algorithmVersionId")}
    exec_cfg = task.get("executionConfig") or {}
    for key in ("npcCount", "seed", "timeScale", "durationSec",
                "dynamicsModel", "participants", "executionTarget", "expectedGateway"):
        if exec_cfg.get(key) is not None:
            cfg[key] = exec_cfg[key]
    record = await manager.create_run(cfg)
    if record["state"] != "READY":
        raise HTTPException(
            400, f"run cannot start: {record.get('stateReason') or record['state']}")
    record = await manager.start_run({})
    run_id = record.get("runId")
    if run_id:
        task.setdefault("runIds", []).append(run_id)
    task["status"] = "submitted"
    task["updatedAt"] = _now()
    return record


# --- projects ---------------------------------------------------------------

@app.get("/api/v1/projects")
async def list_projects(status: str | None = Query(None)):
    out = list(projects.values())
    if status is not None:
        out = [p for p in out if p.get("status") == status]
    return ok({"projects": out})


@app.post("/api/v1/projects")
async def create_project(request: Request, body: ProjectCreate):
    actor = _require_perm(request, "write")
    now = _now()
    name = (body.name or "").strip() or "Untitled Project"
    code = (body.code.strip() if body.code
            else _slug_code(name, f"project-{uuid.uuid4().hex[:8]}"))
    if any(p.get("code") == code for p in projects.values()):
        return err(400, f"code: code '{code}' already exists")
    proj = {"id": str(uuid.uuid4()), "code": code, "name": name,
            "description": body.description or "", "status": "active",
            "createdAt": now, "updatedAt": now}
    projects[proj["id"]] = proj
    _mgmt_persist("projects", proj["id"], None)
    _audit(actor, "create", "project", proj["id"], name)
    return ok(proj)


@app.get("/api/v1/projects/{project_id}")
async def get_project(project_id: str):
    proj = projects.get(project_id)
    if not proj:
        raise HTTPException(404, f"project {project_id} not found")
    return ok({**proj, **_project_counts(project_id)})


@app.put("/api/v1/projects/{project_id}")
async def update_project(request: Request, project_id: str, body: ProjectUpdate):
    actor = _require_perm(request, "write")
    proj = projects.get(project_id)
    if not proj:
        raise HTTPException(404, f"project {project_id} not found")
    previous = copy.deepcopy(proj)
    if body.name is not None:
        proj["name"] = body.name.strip() or proj["name"]
    if body.description is not None:
        proj["description"] = body.description
    proj["updatedAt"] = _now()
    _mgmt_persist("projects", project_id, previous)
    _audit(actor, "update", "project", project_id, proj["name"])
    return ok(proj)


@app.post("/api/v1/projects/{project_id}/archive")
async def archive_project(request: Request, project_id: str):
    actor = _require_perm(request, "delete")
    proj = projects.get(project_id)
    if not proj:
        raise HTTPException(404, f"project {project_id} not found")
    if proj.get("status") == "archived":
        return err(400, "project is already archived")
    previous = copy.deepcopy(proj)
    proj["status"] = "archived"
    proj["updatedAt"] = _now()
    _mgmt_persist("projects", project_id, previous)
    _audit(actor, "archive", "project", project_id, proj["name"])
    return ok(proj)


@app.delete("/api/v1/projects/{project_id}")
async def delete_project(request: Request, project_id: str):
    actor = _require_perm(request, "delete")
    proj = projects.get(project_id)
    if not proj:
        raise HTTPException(404, f"project {project_id} not found")
    counts = _project_counts(project_id)
    if any(counts.values()):
        return err(400, f"project has linked items: {counts} — "
                        "remove them before deleting the project")
    del projects[project_id]
    management_store.delete("projects", project_id)
    _audit(actor, "delete", "project", project_id, proj["name"])
    return ok({"deleted": project_id})


# --- resources (library + monitoring) ---------------------------------------

# NOTE: the literal /resources/monitoring route must be registered before
# /resources/{resource_id}, or "monitoring" would match the id parameter.
@app.get("/api/v1/resources/monitoring")
async def resources_monitoring():
    derived = [_task_derived_status(t) for t in test_tasks.values()]
    return ok({
        "node": _node_info(),
        "engine": {"adapter": manager.adapter_name, "status": manager.status,
                   "connected": manager.connected,
                   "runState": manager.run_record["state"]
                   if manager.run_record else None},
        "queue": {"submittedTestTasks": sum(1 for s in derived if s == "submitted"),
                  "runningTestTasks": sum(1 for s in derived
                                          if s in ("running", "paused")),
                  "totalTestTasks": len(test_tasks),
                  "legacyTasks": len(tasks)},
        "gpu": _gpu_info(),
    })


@app.get("/api/v1/resources")
async def list_resources(type: str | None = Query(None)):
    out = list(resources.values())
    if type is not None:
        out = [r for r in out if r.get("type") == type]
    return ok({"resources": out})


@app.post("/api/v1/resources")
async def create_resource(request: Request, body: ResourceCreate):
    actor = _require_perm(request, "write")
    if body.type not in RESOURCE_TYPES:
        return err(400, f"type: must be one of {', '.join(RESOURCE_TYPES)}")
    config = body.config or {}
    issues = _validate_resource_config(body.type, config)
    if issues:
        return err(400, "; ".join(issues))
    now = _now()
    rec = {"id": str(uuid.uuid4()), "type": body.type,
           "name": (body.name or "").strip() or "Untitled Resource",
           "version": 1, "config": config,
           "capabilities": _resource_capabilities(body.type, config),
           "status": "active", "history": [],
           "createdAt": now, "updatedAt": now}
    resources[rec["id"]] = rec
    _mgmt_persist("resources", rec["id"], None)
    _audit(actor, "create", "resource", rec["id"], rec["name"])
    return ok(rec)


@app.get("/api/v1/resources/{resource_id}")
async def get_resource(resource_id: str):
    rec = resources.get(resource_id)
    if not rec:
        raise HTTPException(404, f"resource {resource_id} not found")
    refs = _resource_references(resource_id)
    return ok({**rec, "referenceCount": len(refs), "referencedBy": refs})


@app.get("/api/v1/resources/{resource_id}/export")
async def export_resource(resource_id: str):
    rec = resources.get(resource_id)
    if not rec:
        raise HTTPException(404, f"resource {resource_id} not found")
    payload = {"format": "aw-hil-resource-export", "formatVersion": 1,
               "exportedAt": _now(), "resource": rec}
    filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", rec.get("name") or resource_id) + ".json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/v1/resources/import")
async def import_resource(request: Request, body: dict):
    actor = _require_perm(request, "write")
    inner = body
    if isinstance(body.get("resource"), dict):
        inner = body["resource"]
    elif "resource" in body:
        return err(400, "invalid import: 'resource' must be an object")
    if not isinstance(inner, dict):
        return err(400, "invalid import: body must be an object")
    unknown = sorted(set(inner) - {
        "id", "type", "name", "config", "version", "status", "history",
        "createdAt", "updatedAt", "capabilities"})
    if unknown:
        return err(400, "invalid import: unknown field(s) " + ", ".join(unknown))
    if inner.get("type") not in RESOURCE_TYPES:
        return err(400, f"type: must be one of {', '.join(RESOURCE_TYPES)}")
    config = inner.get("config") or {}
    issues = _validate_resource_config(inner["type"], config)
    if issues:
        return err(400, "; ".join(issues))
    now = _now()
    # Import always creates a NEW resource (never overwrites); the
    # version restarts at 1 with an empty history.
    rec = {"id": str(uuid.uuid4()), "type": inner["type"],
           "name": (inner.get("name") or "").strip() or "Imported Resource",
           "version": 1, "config": config,
           "capabilities": _resource_capabilities(inner["type"], config),
           "status": "active", "history": [],
           "createdAt": now, "updatedAt": now}
    resources[rec["id"]] = rec
    _mgmt_persist("resources", rec["id"], None)
    _audit(actor, "import", "resource", rec["id"], rec["name"])
    return ok(rec)


@app.put("/api/v1/resources/{resource_id}")
async def update_resource(request: Request, resource_id: str, body: ResourceUpdate):
    actor = _require_perm(request, "write")
    rec = resources.get(resource_id)
    if not rec:
        raise HTTPException(404, f"resource {resource_id} not found")
    previous = copy.deepcopy(rec)
    if body.name is not None:
        rec["name"] = body.name.strip() or rec["name"]
    if body.config is not None:
        issues = _validate_resource_config(rec["type"], body.config)
        if issues:
            return err(400, "; ".join(issues))
        if body.config != rec["config"]:
            # Config change = new version; the old version stays in
            # history (never edited in place).
            rec["history"] = ([{"version": rec["version"],
                                "config": rec["config"],
                                "updatedAt": rec["updatedAt"]}]
                              + rec.get("history", []))[:RESOURCE_HISTORY_LIMIT]
            rec["version"] = rec["version"] + 1
            rec["config"] = body.config
            rec["capabilities"] = _resource_capabilities(rec["type"], body.config)
    rec["updatedAt"] = _now()
    _mgmt_persist("resources", resource_id, previous)
    _audit(actor, "update", "resource", resource_id, rec["name"])
    return ok(rec)


@app.delete("/api/v1/resources/{resource_id}")
async def delete_resource(request: Request, resource_id: str):
    actor = _require_perm(request, "delete")
    rec = resources.get(resource_id)
    if not rec:
        raise HTTPException(404, f"resource {resource_id} not found")
    refs = _resource_references(resource_id)
    if refs:
        return err(400, f"resource is referenced by {len(refs)} item(s): "
                        + "; ".join(
                            f"{r['type']} '{r.get('name')}'" for r in refs[:5]))
    del resources[resource_id]
    management_store.delete("resources", resource_id)
    _audit(actor, "delete", "resource", resource_id, rec["name"])
    return ok({"deleted": resource_id})


# --- algorithms ---------------------------------------------------------------

@app.get("/api/v1/algorithms")
async def list_algorithms():
    return ok({"algorithms": [algorithm_response(rec, include_current_file=False) for rec in algorithms.values()]})


@app.post("/api/v1/algorithms")
async def create_algorithm(request: Request, body: AlgorithmCreate):
    actor = _require_perm(request, "write")
    if body.type not in ALGORITHM_TYPES:
        return err(400, f"type: must be one of {', '.join(ALGORITHM_TYPES)}")
    if body.protocol not in ALGORITHM_PROTOCOLS:
        return err(400, f"protocol: must be one of {', '.join(ALGORITHM_PROTOCOLS)}")
    contract = body.contract or {}
    if (not isinstance(contract, dict)
            or not isinstance(contract.get("input"), dict)
            or not contract.get("input")
            or not isinstance(contract.get("output"), dict)
            or not contract.get("output")):
        return err(400, "contract: must declare non-empty input and output objects")
    try:
        registration = {"type": body.type, "protocol": body.protocol, "contract": contract, "params": body.params or {}}
        validate_braking_registration(registration)
        validate_sensor_rest_registration(registration)
    except ValueError as exc:
        return err(400, str(exc))
    now = _now()
    rec = {"id": str(uuid.uuid4()),
           "name": (body.name or "").strip() or "Untitled Algorithm",
           "type": body.type, "protocol": body.protocol, "version": 1,
           "contract": contract, "params": body.params or {},
           "environment": body.environment or {}, "status": "registered",
           # A protocol option is not a connection: a fresh registration
           # is "unverified" (or "not_connected" with protocol none).
           "health": "not_connected" if body.protocol == "none" else "unverified",
           "healthDetail": None, "history": [],
           "createdAt": now, "updatedAt": now}
    algorithms[rec["id"]] = rec
    _mgmt_persist("algorithms", rec["id"], None)
    _audit(actor, "create", "algorithm", rec["id"], rec["name"])
    return ok(algorithm_response(rec, include_current_file=True))


@app.get("/api/v1/algorithms/{algorithm_id}")
async def get_algorithm(algorithm_id: str):
    rec = algorithms.get(algorithm_id)
    if not rec:
        raise HTTPException(404, f"algorithm {algorithm_id} not found")
    return ok(algorithm_response(rec, include_current_file=True))


@app.put("/api/v1/algorithms/{algorithm_id}")
async def update_algorithm(request: Request, algorithm_id: str, body: AlgorithmUpdate):
    actor = _require_perm(request, "write")
    rec = algorithms.get(algorithm_id)
    if not rec:
        raise HTTPException(404, f"algorithm {algorithm_id} not found")
    if body.expectedVersion is not None and body.expectedVersion != rec["version"]:
        return err(409, "算法版本已更新，请刷新后核对配置再保存", status=409)
    if body.type is not None and body.type not in ALGORITHM_TYPES:
        return err(400, f"type: must be one of {', '.join(ALGORITHM_TYPES)}")
    if body.protocol is not None and body.protocol not in ALGORITHM_PROTOCOLS:
        return err(400, f"protocol: must be one of {', '.join(ALGORITHM_PROTOCOLS)}")
    if body.contract is not None:
        contract = body.contract
        if (not isinstance(contract, dict)
                or not isinstance(contract.get("input"), dict)
                or not contract.get("input")
                or not isinstance(contract.get("output"), dict)
                or not contract.get("output")):
            return err(400, "contract: must declare non-empty input and output objects")
    candidate = {**rec, **{key: getattr(body, key) for key in ("type", "protocol", "contract", "params") if getattr(body, key) is not None}}
    try:
        validate_braking_registration(candidate)
        validate_sensor_rest_registration(candidate)
    except ValueError as exc:
        return err(400, str(exc))
    previous = copy.deepcopy(rec)
    if body.name is not None:
        rec["name"] = body.name.strip() or rec["name"]
    changed = False
    for key in ("type", "protocol", "contract", "params", "environment"):
        val = getattr(body, key)
        if val is not None and val != rec.get(key):
            changed = True
            rec[key] = val
    if changed:
        rec["history"] = ([algorithm_configuration(previous)]
                          + rec.get("history", []))[:RESOURCE_HISTORY_LIMIT]
        rec["version"] = rec["version"] + 1
        # A contract/protocol change invalidates the previous check.
        rec["health"] = "not_connected" if rec["protocol"] == "none" else "unverified"
        rec["healthDetail"] = None
    rec["updatedAt"] = _now()
    _mgmt_persist("algorithms", algorithm_id, previous)
    _audit(actor, "update", "algorithm", algorithm_id, rec["name"])
    return ok(algorithm_response(rec, include_current_file=True))


@app.post("/api/v1/algorithms/{algorithm_id}/health-check")
async def health_check_algorithm(request: Request, algorithm_id: str):
    """Validate the declared contract. Never 500s, never claims a live
    connection: success means "contract valid, not connected"."""
    actor = _require_perm(request, "write")
    rec = algorithms.get(algorithm_id)
    if not rec:
        raise HTTPException(404, f"algorithm {algorithm_id} not found")
    previous = copy.deepcopy(rec)
    checks = _check_algorithm_contract(rec)
    failed = [c for c in checks if not c["passed"]]
    now = _now()
    if failed:
        rec["health"] = "failed"
    elif rec.get("protocol") == "none":
        rec["health"] = "not_connected"
    else:
        rec["health"] = "contract_valid"
    rec["healthDetail"] = {"checks": checks, "checkedAt": now}
    rec["updatedAt"] = now
    _mgmt_persist("algorithms", algorithm_id, previous)
    _audit(actor, "health-check", "algorithm", algorithm_id,
           f"health={rec['health']}")
    return ok({"algorithm": algorithm_response(rec, include_current_file=True), "checks": checks})


# --- test plans ---------------------------------------------------------------

@app.get("/api/v1/test-plans")
async def list_test_plans(projectId: str | None = Query(None),
                          status: str | None = Query(None)):
    out = list(test_plans.values())
    if projectId is not None:
        out = [p for p in out if p.get("projectId") == projectId]
    if status is not None:
        out = [p for p in out if p.get("status") == status]
    return ok({"testPlans": out})


@app.post("/api/v1/test-plans")
async def create_test_plan(request: Request, body: TestPlanCreate):
    actor = _require_perm(request, "write")
    if not body.projectId or body.projectId not in projects:
        return err(400, f"projectId: project {body.projectId} not found")
    if projects[body.projectId].get("status") == "archived":
        return err(400, "projectId: project is archived")
    cases = body.cases or []
    issues = _validate_plan_cases(cases)
    if issues:
        return err(400, "; ".join(issues))
    now = _now()
    rec = {"id": str(uuid.uuid4()), "projectId": body.projectId,
           "name": (body.name or "").strip() or "Untitled Test Plan",
           "cases": cases, "status": "draft",
           "createdAt": now, "updatedAt": now}
    test_plans[rec["id"]] = rec
    _mgmt_persist("test-plans", rec["id"], None)
    _audit(actor, "create", "test-plan", rec["id"], rec["name"])
    return ok(rec)


@app.get("/api/v1/test-plans/{plan_id}")
async def get_test_plan(plan_id: str):
    rec = test_plans.get(plan_id)
    if not rec:
        raise HTTPException(404, f"test plan {plan_id} not found")
    return ok(rec)


@app.put("/api/v1/test-plans/{plan_id}")
async def update_test_plan(request: Request, plan_id: str, body: TestPlanUpdate):
    actor = _require_perm(request, "write")
    rec = test_plans.get(plan_id)
    if not rec:
        raise HTTPException(404, f"test plan {plan_id} not found")
    if rec.get("status") == "archived":
        return err(400, "test plan is archived and cannot be modified")
    if body.status is not None and body.status not in PLAN_STATUSES:
        return err(400, f"status: must be one of {', '.join(PLAN_STATUSES)}")
    if body.cases is not None:
        issues = _validate_plan_cases(body.cases)
        if issues:
            return err(400, "; ".join(issues))
    previous = copy.deepcopy(rec)
    if body.name is not None:
        rec["name"] = body.name.strip() or rec["name"]
    if body.cases is not None:
        rec["cases"] = body.cases
    if body.status is not None:
        rec["status"] = body.status
    rec["updatedAt"] = _now()
    _mgmt_persist("test-plans", plan_id, previous)
    _audit(actor, "update", "test-plan", plan_id, rec["name"])
    return ok(rec)


@app.delete("/api/v1/test-plans/{plan_id}")
async def delete_test_plan(request: Request, plan_id: str):
    actor = _require_perm(request, "delete")
    rec = test_plans.get(plan_id)
    if not rec:
        raise HTTPException(404, f"test plan {plan_id} not found")
    refs = [t for t in test_tasks.values() if t.get("testPlanId") == plan_id]
    if refs:
        return err(400, f"test plan is referenced by {len(refs)} task(s): "
                        + "; ".join(f"'{t.get('name')}'" for t in refs[:5]))
    del test_plans[plan_id]
    management_store.delete("test-plans", plan_id)
    _audit(actor, "delete", "test-plan", plan_id, rec["name"])
    return ok({"deleted": plan_id})


# --- test tasks ---------------------------------------------------------------

@app.get("/api/v1/test-tasks")
async def list_test_tasks(projectId: str | None = Query(None),
                          status: str | None = Query(None)):
    out = [_task_view(t) for t in test_tasks.values()]
    if projectId is not None:
        out = [t for t in out if t.get("projectId") == projectId]
    if status is not None:
        out = [t for t in out if t.get("status") == status]
    return ok({"testTasks": out})


@app.post("/api/v1/test-tasks")
async def create_test_task(request: Request, body: TestTaskCreate):
    actor = _require_perm(request, "write")
    if not body.projectId or body.projectId not in projects:
        return err(400, f"projectId: project {body.projectId} not found")
    if projects[body.projectId].get("status") == "archived":
        return err(400, "projectId: project is archived")
    if not body.scenarioVersionId:
        return err(400, "scenarioVersionId: required")
    try:
        _resolve_scenario_version(body.scenarioVersionId)
    except HTTPException:
        return err(400, f"scenarioVersionId: version {body.scenarioVersionId} not found")
    if body.algorithmVersionId:
        try:
            _resolve_algorithm_version(body.algorithmVersionId)
        except HTTPException as exc:
            return err(400, f"algorithmVersionId: {exc.detail}")
    if body.testPlanId and body.testPlanId not in test_plans:
        return err(400, f"testPlanId: test plan {body.testPlanId} not found")
    exec_cfg = body.executionConfig or {}
    issues = _validate_execution_config(exec_cfg)
    if issues:
        return err(400, "; ".join(issues))
    if body.evaluationConfig is not None and not isinstance(body.evaluationConfig, dict):
        return err(400, "evaluationConfig: must be an object")
    now = _now()
    rec = {"id": str(uuid.uuid4()), "projectId": body.projectId,
           "name": (body.name or "").strip() or "Untitled Test Task",
           "scenarioVersionId": body.scenarioVersionId,
           "algorithmVersionId": body.algorithmVersionId,
           "testPlanId": body.testPlanId,
           "executionConfig": exec_cfg,
           "evaluationConfig": body.evaluationConfig or {},
           "status": "draft", "runIds": [],
           "createdAt": now, "updatedAt": now}
    test_tasks[rec["id"]] = rec
    _mgmt_persist("test-tasks", rec["id"], None)
    _audit(actor, "create", "test-task", rec["id"], rec["name"])
    return ok(_task_view(rec))


@app.get("/api/v1/test-tasks/{task_id}")
async def get_test_task(task_id: str):
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    return ok(_task_view(task))


@app.get("/api/v1/test-tasks/{task_id}/preflight")
async def test_task_execution_preflight(task_id: str):
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    cfg = copy.deepcopy(task.get("executionConfig") or {})
    cfg["algorithmVersionId"] = task.get("algorithmVersionId")
    try:
        scene, version = _resolve_scenario_version(task["scenarioVersionId"])
        cfg.update(scenarioId=scene["id"], versionId=version["id"])
    except HTTPException:
        # Resolve through the common report so failure is an explicit check,
        # without changing a Task or manufacturing a replacement snapshot.
        cfg.update(scenarioId="missing-task-scenario", versionId=task.get("scenarioVersionId"))
    return ok(await manager.execution_preflight(cfg))


@app.post("/api/v1/test-tasks/{task_id}/submit")
async def submit_test_task(request: Request, task_id: str):
    actor = _require_perm(request, "write")
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    status = _task_derived_status(task)
    if status not in ("draft", "completed", "failed", "cancelled", "incomplete"):
        raise HTTPException(
            409, f"state: cannot submit a task in state {status} "
                 "(expected draft or a terminal state)")
    previous = copy.deepcopy(task)
    record = await _submit_test_task(task)
    _mgmt_persist("test-tasks", task_id, previous)
    _audit(actor, "submit", "test-task", task_id,
           f"run {record.get('runId')}")
    return ok(_task_view(task))


@app.post("/api/v1/test-tasks/{task_id}/cancel")
async def cancel_test_task(request: Request, task_id: str):
    actor = _require_perm(request, "write")
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    status = _task_derived_status(task)
    if status not in ("submitted", "running", "paused"):
        raise HTTPException(
            409, f"state: cannot cancel a task in state {status} "
                 "(expected submitted/running/paused)")
    previous = copy.deepcopy(task)
    live = manager.run_record
    if (live and live.get("runId") in (task.get("runIds") or [])
            and live["state"] in ("RUNNING", "PAUSED")):
        await manager.stop_run()
    task["status"] = "cancelled"
    task["updatedAt"] = _now()
    _mgmt_persist("test-tasks", task_id, previous)
    _audit(actor, "cancel", "test-task", task_id, task.get("name") or "")
    return ok(_task_view(task))


@app.post("/api/v1/test-tasks/{task_id}/retry")
async def retry_test_task(request: Request, task_id: str):
    actor = _require_perm(request, "write")
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    status = _task_derived_status(task)
    if status not in ("completed", "failed", "cancelled", "incomplete"):
        raise HTTPException(
            409, f"state: cannot retry a task in state {status} "
                 "(expected a terminal state)")
    previous = copy.deepcopy(task)
    record = await _submit_test_task(task)
    _mgmt_persist("test-tasks", task_id, previous)
    _audit(actor, "retry", "test-task", task_id,
           f"run {record.get('runId')}")
    return ok(_task_view(task))


# --- P17 evaluation ---------------------------------------------------------
# Metric definitions are versioned: the stored record id is
# "<metricId>@v<version>" (one file per version, old versions retained);
# the API presents the public metric id + version. Rules are immutable;
# evaluations are append-only (a re-evaluation creates a new record).

_METRIC_RULES = ("eq", "le", "ge", "abs_dev_le")
_METRIC_TYPES = ("count", "number")


def _public_metric(rec: dict) -> dict:
    """Stored metric record -> API shape (public id + version)."""
    out = dict(rec)
    out["id"] = rec.get("metricId") or rec.get("id")
    return out


@app.get("/api/v1/metrics")
async def list_metrics():
    return ok({"metrics": [_public_metric(metric_latest[mid])
                           for mid in sorted(metric_latest)]})


@app.post("/api/v1/metrics")
async def create_metric(request: Request, body: MetricCreate):
    actor = _require_perm(request, "write")
    metric_id = (body.id or "").strip()
    if not metric_id:
        return err(400, "id: required")
    if metric_id in metric_latest:
        return err(400, f"id: metric '{metric_id}' already exists")
    if not (body.category or "").strip():
        return err(400, "category: required")
    if not (body.name or "").strip():
        return err(400, "name: required")
    if body.threshold is None:
        return err(400, "threshold: required")
    if body.rule not in _METRIC_RULES:
        return err(400, f"rule: must be one of {', '.join(_METRIC_RULES)}")
    if body.type not in _METRIC_TYPES:
        return err(400, f"type: must be one of {', '.join(_METRIC_TYPES)}")
    now = _now()
    rec = {"id": _metric_key(metric_id, 1), "metricId": metric_id, "version": 1,
           "category": body.category, "name": body.name,
           "type": body.type, "description": body.description or "",
           "dataSource": body.dataSource or "", "formula": body.formula or "",
           "unit": body.unit or "", "threshold": body.threshold,
           "rule": body.rule, "validity": body.validity or "valid",
           "createdAt": now, "updatedAt": now}
    try:
        evaluation_store.save("metrics", rec)
    except OSError as exc:
        raise HTTPException(500, f"failed to persist metrics: {exc}")
    metric_defs[(metric_id, 1)] = rec
    metric_latest[metric_id] = rec
    _audit(actor, "create", "metric", metric_id)
    return ok(_public_metric(rec))


@app.get("/api/v1/metrics/{metric_id}")
async def get_metric(metric_id: str, version: int | None = Query(None, ge=1)):
    if version is not None:
        rec = metric_defs.get((metric_id, version))
        if not rec:
            raise HTTPException(
                404, f"metric '{metric_id}' version {version} not found")
        return ok(_public_metric(rec))
    rec = metric_latest.get(metric_id)
    if not rec:
        raise HTTPException(404, f"metric '{metric_id}' not found")
    return ok(_public_metric(rec))


@app.put("/api/v1/metrics/{metric_id}")
async def update_metric(request: Request, metric_id: str, body: MetricUpdate):
    actor = _require_perm(request, "write")
    current = metric_latest.get(metric_id)
    if not current:
        raise HTTPException(404, f"metric '{metric_id}' not found")
    if body.rule is not None and body.rule not in _METRIC_RULES:
        return err(400, f"rule: must be one of {', '.join(_METRIC_RULES)}")
    if body.type is not None and body.type not in _METRIC_TYPES:
        return err(400, f"type: must be one of {', '.join(_METRIC_TYPES)}")
    changes = {}
    for field in ("category", "name", "type", "description", "dataSource",
                  "formula", "unit", "threshold", "rule", "validity"):
        value = getattr(body, field)
        if value is not None and value != current.get(field):
            changes[field] = value
    if not changes:
        return err(400, "no changes: update changes nothing")
    version = int(current.get("version", 1)) + 1
    now = _now()
    rec = dict(current, **changes)
    rec["id"] = _metric_key(metric_id, version)
    rec["metricId"] = metric_id
    rec["version"] = version
    rec["updatedAt"] = now
    try:
        evaluation_store.save("metrics", rec)
    except OSError as exc:
        raise HTTPException(500, f"failed to persist metrics: {exc}")
    metric_defs[(metric_id, version)] = rec
    metric_latest[metric_id] = rec
    _audit(actor, "update", "metric", metric_id,
           f"version {version} ({', '.join(sorted(changes))})")
    return ok(_public_metric(rec))


@app.get("/api/v1/evaluation-rules")
async def list_evaluation_rules():
    rules = sorted(eval_rules.values(),
                   key=lambda r: r.get("createdAt") or "", reverse=True)
    return ok({"evaluationRules": rules})


@app.post("/api/v1/evaluation-rules")
async def create_evaluation_rule(request: Request, body: RuleCreate):
    actor = _require_perm(request, "write")
    metrics = body.metrics or []
    if not metrics or not isinstance(metrics, list):
        return err(400, "metrics: must be a non-empty list")
    unknown = [m for m in metrics if m not in metric_latest]
    if unknown:
        return err(400, f"metrics: unknown metric(s): {', '.join(unknown)}")
    required = body.required or []
    if not isinstance(required, list):
        return err(400, "required: must be a list")
    outside = [m for m in required if m not in metrics]
    if outside:
        return err(400, f"required: not in metrics: {', '.join(outside)}")
    max_n = 0
    for rule in eval_rules.values():
        try:
            max_n = max(max_n, int(str(rule.get("version") or "").lstrip("v")))
        except ValueError:
            continue
    now = _now()
    rule = {"id": str(uuid.uuid4()), "version": f"v{max_n + 1}",
            "metrics": list(metrics), "required": list(required),
            "note": body.note or "", "createdAt": now, "updatedAt": now}
    try:
        evaluation_store.save("evaluation-rules", rule)
    except OSError as exc:
        raise HTTPException(500, f"failed to persist evaluation-rules: {exc}")
    eval_rules[rule["id"]] = rule
    _audit(actor, "create", "evaluation-rule", rule["id"],
           f"version {rule['version']}")
    return ok(rule)


@app.get("/api/v1/evaluation-rules/{rule_id}")
async def get_evaluation_rule(rule_id: str):
    rule = eval_rules.get(rule_id)
    if not rule:
        raise HTTPException(404, f"evaluation rule '{rule_id}' not found")
    return ok(rule)


@app.post("/api/v1/runs/{run_id}/evaluate")
async def evaluate_run_endpoint(request: Request, run_id: str,
                                body: EvaluateRequest | None = None):
    actor = _require_perm(request, "write")
    live, history = _find_terminal_run(run_id)
    if live is None and history is None:
        raise HTTPException(404, f"run {run_id} not found")
    state = (live or {}).get("state") or (history or {}).get("runState")
    if state not in RUN_TERMINAL:
        raise HTTPException(
            409, f"state: cannot evaluate a run in state {state} "
                 "(expected a terminal state)")
    rule, required, notes = _resolve_rule_for_run(
        run_id,
        (body.ruleVersion if body else None),
        (body.required if body else None),
        (body.evaluationConfig if body else None))
    record = await _execute_evaluation(
        run_id, rule, required, notes, actor.get("id"))
    _audit(actor, "evaluate", "evaluation", record["id"],
           f"run {run_id} verdict {record['verdict']}")
    return ok(record)


@app.get("/api/v1/evaluations/{evaluation_id}")
async def get_evaluation(evaluation_id: str):
    rec = evaluations.get(evaluation_id)
    if not rec:
        raise HTTPException(404, f"evaluation '{evaluation_id}' not found")
    return ok(rec)


@app.get("/api/v1/evaluations")
async def list_evaluations(runId: str | None = Query(None),
                           taskId: str | None = Query(None)):
    items = sorted(evaluations.values(),
                   key=lambda r: r.get("createdAt") or "", reverse=True)
    if runId is not None:
        items = [r for r in items if r.get("runId") == runId]
    if taskId is not None:
        items = [r for r in items if r.get("taskId") == taskId]
    return ok({"evaluations": items})


@app.get("/api/v1/test-tasks/{task_id}/evaluation")
async def get_task_evaluation(task_id: str):
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    per_run: list[dict] = []
    for run_id in task.get("runIds") or []:
        runs_evals = [e for e in evaluations.values()
                      if e.get("runId") == run_id]
        runs_evals.sort(key=lambda e: e.get("createdAt") or "", reverse=True)
        latest = runs_evals[0] if runs_evals else None
        per_run.append({
            "runId": run_id,
            "evaluationId": latest.get("id") if latest else None,
            "verdict": latest.get("verdict") if latest else "not_evaluated",
            "counts": latest.get("counts") if latest else None,
            "ruleVersion": latest.get("ruleVersion") if latest else None,
            "createdAt": latest.get("createdAt") if latest else None,
        })
    evaluated = [p for p in per_run if p["verdict"] != "not_evaluated"]
    if not evaluated:
        verdict = "not_evaluated"
    elif any(p["verdict"] == "failed" for p in evaluated):
        verdict = "failed"
    elif any(p["verdict"] == "incomplete" for p in evaluated):
        verdict = "incomplete"
    else:
        verdict = "passed"
    return ok({
        "taskId": task_id,
        "verdict": verdict,
        "runs": per_run,
        "evaluatedRuns": len(evaluated),
        "totalRuns": len(per_run),
    })


# --- users / audit ------------------------------------------------------------

@app.get("/api/v1/users")
async def list_users():
    return ok({"users": list(users.values())})


@app.post("/api/v1/users")
async def create_user(request: Request, body: UserCreate):
    actor = _require_perm(request, "delete")
    if body.role not in USER_ROLES:
        return err(400, f"role: must be one of {', '.join(USER_ROLES)}")
    now = _now()
    rec = {"id": str(uuid.uuid4()),
           "name": (body.name or "").strip() or "Untitled User",
           "role": body.role, "createdAt": now, "updatedAt": now}
    users[rec["id"]] = rec
    _mgmt_persist("users", rec["id"], None)
    _audit(actor, "create", "user", rec["id"], rec["name"])
    return ok(rec)


@app.get("/api/v1/users/{user_id}")
async def get_user(user_id: str):
    rec = users.get(user_id)
    if not rec:
        raise HTTPException(404, f"user {user_id} not found")
    return ok(rec)


@app.put("/api/v1/users/{user_id}")
async def update_user(request: Request, user_id: str, body: UserUpdate):
    actor = _require_perm(request, "delete")
    rec = users.get(user_id)
    if not rec:
        raise HTTPException(404, f"user {user_id} not found")
    if user_id == "admin" and body.role is not None and body.role != "admin":
        return err(400, "the seed admin user cannot be demoted")
    if body.role is not None and body.role not in USER_ROLES:
        return err(400, f"role: must be one of {', '.join(USER_ROLES)}")
    previous = copy.deepcopy(rec)
    if body.name is not None:
        rec["name"] = body.name.strip() or rec["name"]
    if body.role is not None:
        rec["role"] = body.role
    rec["updatedAt"] = _now()
    _mgmt_persist("users", user_id, previous)
    _audit(actor, "update", "user", user_id, rec["name"])
    return ok(rec)


@app.delete("/api/v1/users/{user_id}")
async def delete_user(request: Request, user_id: str):
    actor = _require_perm(request, "delete")
    if user_id == "admin":
        return err(400, "the seed admin user cannot be deleted")
    rec = users.get(user_id)
    if not rec:
        raise HTTPException(404, f"user {user_id} not found")
    del users[user_id]
    management_store.delete("users", user_id)
    _audit(actor, "delete", "user", user_id, rec["name"])
    return ok({"deleted": user_id})


@app.get("/api/v1/audit-logs")
async def list_audit_logs(actor: str | None = Query(None),
                          entityType: str | None = Query(None),
                          limit: int = Query(100, ge=1, le=500)):
    out = sorted(audit_log_entries, key=lambda e: e.get("createdAt") or "",
                 reverse=True)
    if actor is not None:
        out = [e for e in out if e.get("actorId") == actor]
    if entityType is not None:
        out = [e for e in out if e.get("entityType") == entityType]
    return ok({"auditLogs": out[:limit], "total": len(out)})


# ---------------------------------------------------------------------------
# P18 data center — catalog / lineage / archive / export / cleanup
# ---------------------------------------------------------------------------

@app.get("/api/v1/data-center/overview")
async def data_center_overview():
    """数据总览：九类计数与总量（编目现场派生，无单独索引文件）。"""
    entries = build_catalog(_data_center_ctx())
    view = catalog_overview(entries)
    live = manager.run_record
    view["liveRun"] = ({"runId": live.get("runId"), "state": live.get("state")}
                       if live else None)
    return ok(view)


@app.get("/api/v1/data-center/catalog")
async def data_center_catalog(
    category: str | None = Query(None),
    projectId: str | None = Query(None),
    taskId: str | None = Query(None),
    runId: str | None = Query(None),
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """编目查询（分页；范围无数据返回空列表，不 404）。"""
    if category is not None and category not in (
            "Scene", "Vehicle", "Control", "Trajectory", "Sensor",
            "Event", "Log", "Metric", "Report"):
        raise HTTPException(400, f"unknown catalog category: {category}")
    entries = build_catalog(_data_center_ctx())
    filtered = filter_catalog(entries, category=category,
                              project_id=projectId, task_id=taskId,
                              run_id=runId, from_iso=from_, to_iso=to)
    page, total = paginate(filtered, limit, offset)
    return ok({"entries": page, "total": total,
               "limit": limit, "offset": offset})


@app.get("/api/v1/data-center/lineage/{run_id}")
async def data_center_lineage(run_id: str):
    """一 Run 的完整关联链；缺失环节标 missing；Run 未知 → 404。"""
    chain = build_lineage(run_id, _data_center_ctx())
    if chain is None:
        raise HTTPException(404, f"run not found: {run_id}")
    return ok(chain)


@app.get("/api/v1/data-center/archive-policies")
async def list_archive_policies():
    """归档策略列表（创建时间升序）。"""
    out = sorted(archive_policies.values(),
                 key=lambda p: p.get("createdAt") or "")
    return ok({"archivePolicies": out, "total": len(out)})


@app.post("/api/v1/data-center/archive-policies")
async def create_archive_policy(request: Request, body: ArchivePolicyCreate):
    """新建归档策略（写操作；默认保留 90 天，可配置）。"""
    actor = _require_perm(request, "write")
    retention = body.retentionDays if body.retentionDays is not None \
        else DEFAULT_RETENTION_DAYS
    if not isinstance(retention, int) or not 1 <= retention <= 3650:
        raise HTTPException(400, "retentionDays must be an integer 1-3650")
    scope = body.scope if isinstance(body.scope, dict) else {"type": "all"}
    if scope.get("type") not in ("all", "project"):
        raise HTTPException(400, "scope.type must be 'all' or 'project'")
    if scope.get("type") == "project" and not scope.get("projectId"):
        raise HTTPException(400, "scope.projectId is required for type 'project'")
    if scope.get("type") == "project" \
            and scope.get("projectId") not in projects:
        raise HTTPException(404, f"project not found: {scope.get('projectId')}")
    now = _now()
    policy = {"id": str(uuid.uuid4()), "scope": scope,
              "retentionDays": retention,
              "enabled": True if body.enabled is None else bool(body.enabled),
              "createdAt": now, "createdBy": actor.get("id")}
    archive_policies[policy["id"]] = policy
    _dc_persist("archive-policies", archive_policies, policy["id"], None)
    _audit(actor, "data-center.archive-policy.create", "archive-policy",
           policy["id"], f"retentionDays={retention}")
    return ok(policy)


@app.delete("/api/v1/data-center/archive-policies/{policy_id}")
async def delete_archive_policy(request: Request, policy_id: str):
    """删除归档策略（仅 admin；不删已生成的归档清单）。"""
    actor = _require_perm(request, "delete")
    if policy_id not in archive_policies:
        raise HTTPException(404, f"archive policy not found: {policy_id}")
    previous = archive_policies.pop(policy_id)
    try:
        data_center_store.delete("archive-policies", policy_id)
    except OSError as exc:
        archive_policies[policy_id] = previous
        raise HTTPException(500, f"failed to delete archive policy: {exc}")
    _audit(actor, "data-center.archive-policy.delete", "archive-policy",
           policy_id, "")
    return ok({"deleted": policy_id})


@app.get("/api/v1/data-center/archives")
async def list_archives(limit: int = Query(50, ge=1, le=200),
                        offset: int = Query(0, ge=0)):
    """归档清单列表（分页，归档时间倒序）。"""
    out = sorted(archives.values(), key=lambda a: a.get("archivedAt") or "",
                 reverse=True)
    page, total = paginate(out, limit, offset)
    return ok({"archives": page, "total": total,
               "limit": limit, "offset": offset})


@app.post("/api/v1/data-center/archive")
async def archive_run(request: Request, body: dict):
    """归档一终态 Run（写操作；生成清单，不复制帧数据）。

    仅终态 Run 可归档（运行中 → 409）；同一 Run 重复归档 → 400。
    """
    actor = _require_perm(request, "write")
    run_id = body.get("runId") if isinstance(body, dict) else None
    policy_id = body.get("policyId") if isinstance(body, dict) else None
    if not run_id:
        raise HTTPException(400, "runId is required")
    policy = None
    if policy_id:
        policy = archive_policies.get(policy_id)
        if policy is None:
            raise HTTPException(404, f"archive policy not found: {policy_id}")
    if any(a.get("runId") == run_id for a in archives.values()):
        raise HTTPException(400, f"run already archived: {run_id}")
    live, history = _find_terminal_run(run_id)
    replay = None
    try:
        replay = replay_store.load(run_id)
    except (FileNotFoundError, ValueError):
        replay = None
    if live is None and history is None and replay is None:
        raise HTTPException(404, f"run not found: {run_id}")
    state = (live or {}).get("state") or (history or {}).get("runState") \
        or (replay or {}).get("terminalState")
    if state in ("RUNNING", "PAUSED", "CREATED", "VALIDATING",
                 "INITIALIZING", "READY"):
        raise HTTPException(
            409, f"only terminal runs can be archived (state: {state})")
    now = _now()
    manifest = build_archive_record(run_id, policy, _data_center_ctx(), now)
    manifest["id"] = str(uuid.uuid4())
    manifest["createdBy"] = actor.get("id")
    archives[manifest["id"]] = manifest
    _dc_persist("archives", archives, manifest["id"], None)
    _audit(actor, "data-center.archive", "archive", manifest["id"],
           f"runId={run_id}")
    return ok(manifest)


@app.delete("/api/v1/data-center/archives/{archive_id}")
async def delete_archive(request: Request, archive_id: str):
    """删除归档清单（仅 admin；只删清单，不动原始场景/回放/测评记录）。"""
    actor = _require_perm(request, "delete")
    if archive_id not in archives:
        raise HTTPException(404, f"archive not found: {archive_id}")
    previous = archives.pop(archive_id)
    try:
        data_center_store.delete("archives", archive_id)
    except OSError as exc:
        archives[archive_id] = previous
        raise HTTPException(500, f"failed to delete archive: {exc}")
    _audit(actor, "data-center.archive.delete", "archive", archive_id,
           f"runId={previous.get('runId')}")
    return ok({"deleted": archive_id})


@app.get("/api/v1/data-center/exports")
async def list_exports(limit: int = Query(50, ge=1, le=200),
                       offset: int = Query(0, ge=0)):
    """导出作业列表（分页，创建时间倒序；不含载荷）。"""
    out = sorted(export_jobs.values(), key=lambda j: j.get("createdAt") or "",
                 reverse=True)
    page, total = paginate(out, limit, offset)
    return ok({"exports": page, "total": total,
               "limit": limit, "offset": offset})


@app.post("/api/v1/data-center/exports")
async def create_export(request: Request, body: ExportCreate):
    """新建导出作业（写操作；同步生成，失败记 failed 不抛 500）。

    scope：{runId? | taskId? | from?/to?}；format：json/csv/scenario/
    trajectory/metrics/logs/pdf。
    """
    actor = _require_perm(request, "write")
    fmt = body.format
    if fmt not in EXPORT_FORMATS:
        raise HTTPException(
            400, f"unsupported export format: {fmt} "
                 f"(supported: {', '.join(EXPORT_FORMATS)})")
    scope = body.scope if isinstance(body.scope, dict) else {}
    now = _now()
    trace_id = str(uuid.uuid4())
    job = {"id": str(uuid.uuid4()), "scope": scope, "format": fmt,
           "status": "ready", "fileName": None, "mediaType": None,
           "fileSize": 0, "recordCount": 0, "missing": [],
           "reason": None, "traceId": trace_id, "createdAt": now,
           "createdBy": actor.get("id")}
    export_jobs[job["id"]] = job
    try:
        file_name, media_type, content, missing, count = build_export(
            scope, fmt, _data_center_ctx(), trace_id)
        data_center_store.save_payload(job["id"], content)
        job.update({"fileName": file_name, "mediaType": media_type,
                    "fileSize": len(content), "recordCount": count,
                    "missing": missing})
    except Exception as exc:  # noqa: BLE001 - export failure is a job state
        logger.warning("P18 export failed (job %s): %s", job["id"], exc,
                       exc_info=True)
        job.update({"status": "failed", "reason": str(exc)})
        try:
            data_center_store.delete_payload(job["id"])
        except OSError:
            pass
    _dc_persist("export-jobs", export_jobs, job["id"], None)
    _audit(actor, "data-center.export", "export-job", job["id"],
           f"format={fmt} status={job['status']} "
           f"records={job.get('recordCount', 0)}")
    return ok(job)


@app.get("/api/v1/data-center/exports/{job_id}")
async def get_export(job_id: str):
    """取导出作业：ready → 文件流（Content-Disposition + 追踪头）；
    failed → 作业记录（含原因）；不存在 → 404。"""
    job = export_jobs.get(job_id)
    if job is None:
        raise HTTPException(404, f"export job not found: {job_id}")
    if job.get("status") != "ready":
        return ok(job)
    try:
        content = data_center_store.load_payload(job_id)
    except FileNotFoundError:
        raise HTTPException(404, f"export file not found: {job_id}")
    headers = {
        "Content-Disposition":
            f"attachment; filename={job.get('fileName') or 'export.bin'}",
        "X-Trace-Id": job.get("traceId") or "",
        "X-Export-Missing": str(len(job.get("missing") or [])),
    }
    return Response(content=content,
                    media_type=job.get("mediaType") or "application/octet-stream",
                    headers=headers)


@app.delete("/api/v1/data-center/exports/{job_id}")
async def delete_export(request: Request, job_id: str):
    """删除导出作业（仅 admin；记录 + 载荷文件一起删）。"""
    actor = _require_perm(request, "delete")
    if job_id not in export_jobs:
        raise HTTPException(404, f"export job not found: {job_id}")
    previous = export_jobs.pop(job_id)
    try:
        data_center_store.delete("export-jobs", job_id)
        data_center_store.delete_payload(job_id)
    except OSError as exc:
        export_jobs[job_id] = previous
        raise HTTPException(500, f"failed to delete export job: {exc}")
    _audit(actor, "data-center.export.delete", "export-job", job_id,
           f"format={previous.get('format')}")
    return ok({"deleted": job_id})


@app.post("/api/v1/data-center/cleanup")
async def cleanup_data_center(request: Request, body: CleanupRequest):
    """数据中心清理（仅 admin）。

    默认（confirm 不为 true）只返回影响汇总（dryRun）；confirm=true
    才执行。执行时有运行中 Run → 409。只删过期归档清单与过期/失败
    导出作业文件，永不删原始场景/回放/测评记录。
    """
    actor = _require_perm(request, "delete")
    now = _now()
    archive_sizes = {a.get("id"): data_center_store.file_size("archives", a.get("id"))
                     for a in archives.values()}
    impact = cleanup_impact(list(archives.values()),
                            list(export_jobs.values()), now, archive_sizes)
    if not body.confirm:
        return ok({**impact, "dryRun": True, "executed": False})
    if _is_live_running():
        raise HTTPException(
            409, "cannot clean up while a Run is RUNNING or PAUSED")
    deleted_archives = 0
    deleted_jobs = 0
    freed = 0
    for archive_id in impact["archives"]["ids"]:
        rec = archives.pop(archive_id, None)
        if rec is None:
            continue
        size = archive_sizes.get(archive_id) or 0
        try:
            data_center_store.delete("archives", archive_id)
        except OSError as exc:
            logger.warning("P18 cleanup: archive %s not deleted: %s",
                           archive_id, exc)
            archives[archive_id] = rec
            continue
        deleted_archives += 1
        freed += int(size)
    for job_id in impact["exportJobs"]["ids"]:
        rec = export_jobs.pop(job_id, None)
        if rec is None:
            continue
        try:
            data_center_store.delete("export-jobs", job_id)
            data_center_store.delete_payload(job_id)
        except OSError as exc:
            logger.warning("P18 cleanup: export job %s not deleted: %s",
                           job_id, exc)
            export_jobs[job_id] = rec
            continue
        deleted_jobs += 1
        freed += int(rec.get("fileSize") or 0)
    _audit(actor, "data-center.cleanup", "data-center", "cleanup",
           f"deletedArchives={deleted_archives} "
           f"deletedExportJobs={deleted_jobs} freedBytes={freed}")
    return ok({**impact, "dryRun": False, "executed": True,
               "deletedArchives": deleted_archives,
               "deletedExportJobs": deleted_jobs, "freedBytes": freed})


# ---------------------------------------------------------------------------
# Precision (Phase 4) — sensors, dynamics, determinism, BSM, timing
# ---------------------------------------------------------------------------

def _actors_for_sensors(snap: dict) -> tuple[dict, list[dict]]:
    """Build SensorSuite inputs from a run snapshot (ego + NPCs).

    P11: also carries the IMU truth fields (accel / lateralAccel /
    yawRateDeg); the CARLA adapter snapshot does not provide them, so
    they default to 0.0 there.
    """
    ego = snap["ego"]
    yaw = math.radians(ego["yaw"])
    vx, vy = ego["speed"] * math.cos(yaw), ego["speed"] * math.sin(yaw)
    ego_state = {
        "x": ego["x"], "y": ego["y"], "yaw": yaw, "vx": vx, "vy": vy,
        "accel": float(ego.get("accel", 0.0)),
        "lateralAccel": float(ego.get("lateralAccel", 0.0)),
        "yawRateDeg": float(ego.get("yawRateDeg", 0.0)),
    }
    actors = []
    for n in snap["npcs"]:
        nyaw = math.radians(n["yaw"])
        actors.append({
            "id": n["id"], "x": n["x"], "y": n["y"], "yaw": nyaw,
            "length": n["length"], "width": n["width"],
            "vx": n["speed"] * math.cos(nyaw),
            "vy": n["speed"] * math.sin(nyaw),
        })
    return ego_state, actors


def _determinism_check(seed: int, npc_count: int, dynamics_model: str,
                       frames: int, friction: float) -> dict:
    """Run the same config twice headlessly; compare per-frame state hashes."""
    hashes_a, hashes_b = [], []
    for hashes in (hashes_a, hashes_b):
        sim = DemoSimulation(seed=seed, npc_count=npc_count,
                             environment={"friction": friction},
                             dynamics_model=dynamics_model)
        sim.status = "running"
        for _ in range(frames):
            sim.step()
            hashes.append(sim.state_hash())
    mismatches = [i for i, (a, b) in enumerate(zip(hashes_a, hashes_b))
                  if a != b]
    return {
        "seed": seed, "npcCount": npc_count, "dynamicsModel": dynamics_model,
        "frames": frames, "friction": friction,
        "hashA": hashes_a[-1] if hashes_a else None,
        "hashB": hashes_b[-1] if hashes_b else None,
        "match": not mismatches, "mismatchedFrames": mismatches,
    }


@app.get("/api/v1/precision/sensors/config")
async def get_sensor_config():
    return ok({"config": manager.sensor_suite.config})


@app.post("/api/v1/precision/sensors/config")
async def set_sensor_config(body: dict):
    try:
        cfg = validate_sensor_config(body or {})
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    manager.sensor_suite.set_config(cfg)
    return ok({"config": manager.sensor_suite.config})


@app.post("/api/v1/precision/sensors/scan")
async def sensor_scan(body: dict | None = None):
    manager._guard_gateway_execution(manager.run_record, "scan Demo sensors")
    if body and body.get("config"):
        try:
            manager.sensor_suite.set_config(body["config"])
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    async with manager.lock:
        snap = manager.adapter.snapshot()
    ego_state, actors = _actors_for_sensors(snap)
    # P11: pass the run environment so rain/fog scale the optical noise.
    scan = manager.sensor_suite.scan(
        ego_state, actors, snap["simulationTime"], snap["frameId"],
        env=snap.get("environment"))
    return ok(scan)


@app.get("/api/v1/precision/determinism")
async def determinism(seed: int = Query(42), npcCount: int = Query(8),
                      dynamicsModel: str = Query("kinematic"),
                      frames: int = Query(200),
                      friction: float = Query(0.8)):
    if not (1 <= frames <= 2000):
        raise HTTPException(400, "frames must be 1-2000")
    if not (0 <= npcCount <= 16):
        raise HTTPException(400, "npcCount must be 0-16")
    if dynamicsModel not in ("kinematic", "bicycle"):
        raise HTTPException(400, "dynamicsModel must be 'kinematic' or 'bicycle'")
    if not (0.1 <= friction <= 0.9):
        raise HTTPException(400, "friction must be 0.1-0.9")
    return ok(_determinism_check(seed, npcCount, dynamicsModel, frames, friction))


@app.get("/api/v1/precision/bsm")
async def bsm_list(limit: int = Query(1000)):
    if not (1 <= limit <= 50000):
        raise HTTPException(400, "limit must be 1-50000")
    async with manager.lock:
        records = list(manager.adapter.sim.bsm_records)
        vut_ids = list(manager.adapter.sim.bsm_vut_ids)
    return ok({"vehicleIds": vut_ids, "count": len(records),
               "records": records[-limit:]})


@app.get("/api/v1/precision/bsm/export")
async def bsm_export(fmt: str = Query("json", alias="format")):
    async with manager.lock:
        records = list(manager.adapter.sim.bsm_records)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["frameId", "simTime", "vehicleId", "x", "y",
                    "headingDeg", "speed", "accel"])
        for r in records:
            w.writerow([r["frameId"], r["simTime"], r["vehicleId"], r["x"],
                        r["y"], r["headingDeg"], r["speed"], r["accel"]])
        return Response(content=buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition":
                                 "attachment; filename=bsm.csv"})
    if fmt != "json":
        raise HTTPException(400, "format must be 'json' or 'csv'")
    return ok({"vehicleIds": list(manager.adapter.sim.bsm_vut_ids),
               "count": len(records), "records": records})


@app.get("/api/v1/precision/report")
async def precision_report():
    manager._guard_gateway_execution(manager.run_record, "read Demo precision data")
    async with manager.lock:
        snap = manager.adapter.snapshot()
        sim = manager.adapter.sim
        step_stats = sim.step_time_stats()
        latency = sim.latency_stats()
        bsm_count = len(sim.bsm_records)
        bsm_vuts = list(sim.bsm_vut_ids)
        friction = sim.environment["friction"]
        dyn_model = sim.dynamics_model
    ego_state, actors = _actors_for_sensors(snap)
    scan = manager.sensor_suite.scan(
        ego_state, actors, snap["simulationTime"], snap["frameId"])
    cfg = manager.run_config or {}
    det = _determinism_check(
        int(cfg.get("seed", 42)), int(cfg.get("npcCount", 8)),
        str(cfg.get("dynamicsModel", dyn_model)), 100, friction)
    # Proposed thresholds (OUR proposal, not spec values — see A14).
    stats = scan["errorStats"]
    thresholds = {
        "lidarRangeRmseM": 0.15, "radarRangeRmseM": 0.30,
        "radarRadialVelocityRmseMs": 0.60, "cameraBearingRmseDeg": 1.0,
    }

    def _within(key: str, stat_key: str) -> bool | None:
        s = stats.get(stat_key) or {}
        rmse = s.get("rmse")
        if rmse is None:
            return None
        return rmse <= thresholds[key]

    return ok({
        "source": "demo",
        "generatedAt": _now(),
        "runId": snap.get("runId"),
        "frameId": snap["frameId"],
        "simulationTime": snap["simulationTime"],
        "friction": {"value": friction, "min": 0.1, "max": 0.9,
                     "source": "需求书 §2.4（原文数值）"},
        "dynamics": {
            "model": dyn_model,
            "substepMs": 1,
            "mainStepMs": 50,
            "steadyStateYawGainAt10ms": round(
                sim.dynamics.steady_state_yaw_gain(10.0), 4)
            if dyn_model == "bicycle" else None,
            "note": "3-DOF bicycle model (linear tyre + load-transfer "
                    "approx); 14-DOF Pacejka model remains out of scope",
        },
        "sensors": {
            "config": manager.sensor_suite.config,
            "scanFrameId": scan["frameId"],
            "truthCount": len(scan["truth"]),
            "lidarPoints": len(scan["lidar"]["points"]),
            "lidarStatus": scan["lidar"]["status"],
            "radarDetections": len(scan["radar"]["detections"]),
            "cameraDetections": len(scan["camera"]["detections"]),
            "errorStats": stats,
            "thresholdsProposed": thresholds,
            "withinProposedThresholds": {
                "lidarRange": _within("lidarRangeRmseM", "lidarRange"),
                "radarRange": _within("radarRangeRmseM", "radarRange"),
                "radarRadialVelocity": _within("radarRadialVelocityRmseMs",
                                              "radarRadialVelocity"),
                "cameraBearing": _within("cameraBearingRmseDeg",
                                         "cameraBearingDeg"),
            },
        },
        "determinism": det,
        "timing": {
            "stepComputeMs": step_stats,
            "commandLatencyMs": latency,
            "frameRateNote": "需求书 §2.9.1 单场景 ≥60fps 为硬件要求；"
                             "代码侧提供后端单步耗时统计（impliedMaxFps "
                             "为 1000/平均步耗时），浏览器渲染帧率未在此"
                             "测量，需在目标硬件上实测",
            "wsCarriesSimTimeAndFrameId": True,
        },
        "bsm": {
            "vutCount": len(bsm_vuts), "vehicleIds": bsm_vuts,
            "records": bsm_count,
            "note": "BSM 生成与记录（时间戳/坐标/速度精确取自仿真"
                    "状态）；真实云控对接未实现",
        },
    })


# ---------------------------------------------------------------------------
# WebSocket: run state stream
# ---------------------------------------------------------------------------

@app.websocket("/ws/v1/run/{run_id}")
async def ws_run(ws: WebSocket, run_id: str):
    await ws.accept()
    if manager.run_record and manager.run_record.get("executionTarget") == "carla-gateway":
        await ws.send_json({"type": "error", "message": "CARLA gateway execution is not integrated; no execution stream exists"})
        await ws.close(code=4409)
        return
    last_event_seq = 0
    try:
        snap = await manager.snapshot()
        last_event_seq = snap["events"][-1]["seq"] if snap["events"] else 0
        # full event list is capped at 200 in the sim; snapshot only shows
        # the last 20, so track seq from the adapter's full list instead.
        async with manager.lock:
            full = manager.adapter.sim.events
            last_event_seq = full[-1]["seq"] if full else 0
        # P14: every message carries a monotonic `sequence` (§12) from the
        # manager-wide counter, so a reconnecting client can compute
        # exactly which frames it missed. The snapshot/state payload is
        # {"state": snap} per the WsMessage contract in src/api.ts — the
        # previous bare-snapshot payload was silently dropped by the
        # frontend client (it requires payload.state), so the live UI was
        # effectively driven by the 2 Hz REST poll, not the ~10 Hz WS.
        snapshot_seq = manager.next_ws_seq()
        await ws.send_json({
            "type": "snapshot", "runId": snap["runId"] or run_id,
            "frameId": snap["frameId"],
            "simulationTime": snap["simulationTime"],
            "timestamp": _now(), "sequence": snapshot_seq,
            "payload": {"state": snap},
        })
        while True:
            if manager.run_record and manager.run_record.get("executionTarget") == "carla-gateway":
                await ws.send_json({"type": "error", "message": "execution source changed; gateway Run has no execution stream"})
                await ws.close(code=4409)
                return
            try:
                msg = await asyncio.wait_for(ws.receive_json(), timeout=0.1)
            except asyncio.TimeoutError:
                msg = None
            if isinstance(msg, dict):
                mtype = msg.get("type")
                if mtype == "control":
                    async with manager.lock:
                        await manager.adapter.apply_vehicle_control({
                            k: msg.get(k) for k in
                            ("steer", "throttle", "brake", "targetSpeed", "mode", "emergency")
                            if msg.get(k) is not None
                        })
                    await ws.send_json({"type": "ack", "for": "control",
                                        "timestamp": _now(),
                                        "sequence": manager.next_ws_seq()})
                elif mtype == "environment":
                    async with manager.lock:
                        await manager.adapter.set_environment({
                            k: msg.get(k) for k in
                            ("weather", "friction", "timeOfDay", "rain", "fog")
                            if msg.get(k) is not None
                        })
                    await ws.send_json({"type": "ack", "for": "environment",
                                        "timestamp": _now(),
                                        "sequence": manager.next_ws_seq()})
                elif mtype == "ping":
                    await ws.send_json({"type": "pong", "timestamp": _now(),
                                        "sequence": manager.next_ws_seq()})
                elif mtype == "resync":
                    # P14: reconnect resync — the client reports the last
                    # message sequence and event seq it received; the
                    # reply carries the current state + run record, the
                    # exact count of missed frames, and any missed
                    # events. Missed STATE frames are NOT replayed (they
                    # are not stored); the count marks the gap honestly.
                    # missedCount is measured against THIS connection's
                    # snapshot sequence: sequences allocated after the
                    # client's lastSequence and before the snapshot it
                    # just received were sent while it was away.
                    last_seq = msg.get("lastSequence")
                    last_ev = msg.get("lastEventSeq")
                    snap = await manager.snapshot()
                    current = manager.next_ws_seq()
                    missed = None
                    if isinstance(last_seq, int) and 0 < last_seq < snapshot_seq:
                        missed = snapshot_seq - last_seq - 1
                    missed_events: list = []
                    if isinstance(last_ev, int):
                        async with manager.lock:
                            missed_events = manager.adapter.events_since(last_ev)
                    await ws.send_json({
                        "type": "resync", "runId": snap["runId"] or run_id,
                        "frameId": snap["frameId"],
                        "simulationTime": snap["simulationTime"],
                        "timestamp": _now(), "sequence": current,
                        "runRecord": manager.run_record,
                        "payload": {"state": snap},
                        "missedCount": missed,
                        "missedEvents": missed_events,
                    })
            snap = await manager.snapshot()
            await ws.send_json({
                "type": "state", "runId": snap["runId"] or run_id,
                "frameId": snap["frameId"],
                "simulationTime": snap["simulationTime"],
                "timestamp": _now(), "sequence": manager.next_ws_seq(),
                "payload": {"state": snap},
            })
            async with manager.lock:
                new_events = manager.adapter.events_since(last_event_seq)
            for ev in new_events:
                last_event_seq = max(last_event_seq, ev["seq"])
                await ws.send_json({
                    "type": "event", "runId": snap["runId"] or run_id,
                    "frameId": snap["frameId"],
                    "simulationTime": snap["simulationTime"],
                    "timestamp": _now(), "sequence": manager.next_ws_seq(),
                    "payload": ev, "event": ev,
                })
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except Exception:
        try:
            await ws.close()
        except Exception:
            pass
