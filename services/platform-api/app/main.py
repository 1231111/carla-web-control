"""AW-HIL platform API — FastAPI backend (spec sections 5, 6, 9, 10).

Base prefix /api/v1. Every REST response uses the envelope
{"code": 0, "message": "success", "data": {...}, "traceId": "<uuid>"}.
Errors use the same envelope with code != 0.

The management API binds Runs to the native CARLA gateway. The
gateway owns simulation time, sensors and vehicle control.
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
from contextlib import asynccontextmanager, contextmanager, nullcontext
from datetime import datetime, timezone
from functools import lru_cache
from time import perf_counter, perf_counter_ns
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket
from starlette.requests import HTTPConnection
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from . import checkpoint_timing, run_access, vehicle_physics
from .capability_registry import registry_snapshot
from .fleet_runs import FleetRuns, fleet_router, is_fleet
from . import run_traffic
from .workstation_bridge import workstation_router
from .run_repository import RunRepository
from .run_catalog import run_catalog_router
from .models import (
    AlgorithmCreate, AlgorithmUpdate, ArchivePolicyCreate, CaptureExistingScenarioRequest, CleanupRequest,
    EngineConnect, EvaluateRequest, ExecutionPreflightRequest, ExportCreate, MapLoad, MetricCreate,
    MetricUpdate, ProjectCreate, ProjectUpdate, ResourceCreate,
    ResourceUpdate, RuleCreate, RunCreate, RunStart, ScenarioCreate,
    ScenarioUpdate, TestPlanCreate, TestPlanUpdate,
    TestTaskCreate, TestTaskUpdate, UserCreate, UserUpdate, VehicleControl,
)
from .scene_models import (
    CLOCK_TIME_RE, LIGHTINGS, ROAD_STATES,
    SceneSnapshot, ScenarioVersionRecord, ValidationIssue, _unknown_keys,
    default_snapshot, validate_snapshot,
)
from .native_scene_models import is_native, parse_scene_snapshot, validate_scene_snapshot
from .storage import JsonFileScenarioStorage
from .standard_scene_files import create_standard_scene_router
from .replay_store import (
    JsonFileReplayStore, replay_summary,
)
from .carla_run_archive import (WAL_MODE, CarlaRunArchive, body_velocity_angle, pending_journals,
                                recover_carla_archives, replay_velocity_angles, task_replay_summary, validate_recorded_frame)
from .carla_raw_sensors import RAW_SENSOR_ERRORS, raw_sensor_coverage
from .management_store import JsonFileManagementStore
from . import gateway_recovery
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
from .data_plane import data_plane
from .scenario_fields import SCENARIO_STATUSES, _derive_scenario_code, _migrate_scenario_fields
from .engine_gateway_controller import create_engine_gateway_router
from .carla_versions import create_version_router, local_versions
from .engine_gateway import gateway_client
from .engine_gateway import EngineGatewayError, GatewayOutcomeUnknown, continuous_advance_batch, continuous_step_connection
from .gateway_execution import (ALGORITHM_LOOP_MAX_STEPS, LEGACY_ALGORITHM_LOOP_MAX_STEPS,
    GatewayExecutionAdapter, GatewayRecoveryBlocked, algorithm_loop_limit, enabled as gateway_execution_enabled)
from .execution_preflight import (
    algorithm_binding, algorithm_configuration, content_hash, execution_target, preflight as execution_preflight, same_gateway,
)
from . import simulation_snapshot, emergency_stop
from .dynamics_binding import (binding_from_config, build_dynamics_report,
                               freeze_binding_resources, is_formal_config)
from .dynamics_contract import capability_matrix, target_carla_version
from .dynamics_contract import validate_profile as validate_dynamics_profile
from .braking_plugin_contract import algorithm_response, validate_braking_registration
from .algorithm_process_contract import (
    is_algorithm_process, trial_run as algorithm_process_trial,
    validate_algorithm_process_registration,
)
from .sensor_rest_contract import (
    is_sensor_rest, sensor_rest_sensors, validate_fault_plan, validate_sensor_rest_registration, validate_sensor_rest_step,
)
from .sensor_fault_evidence import bound_fault_plan, unavailable_fault_coverage

from .simulation import TIMES_OF_DAY, WEATHERS

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app):
    manager.restore_gateway_checkpoint()
    # Snapshot previous journals before accepting a new Run. Recovery must
    # never treat this process's active, unsealed WAL as a crashed recorder.
    previous = await asyncio.to_thread(pending_journals, replay_store)
    recovery = asyncio.create_task(_recover_carla_run_archives(previous))
    try:
        yield
    finally:
        try:
            await manager.shutdown_wal()
        finally:
            await recovery


async def _run_authority(connection: HTTPConnection):
    record = manager.run_record
    access = run_access.authorize(connection, users, record)
    if access is None:
        yield
        return
    actor, path, write, safety = access
    connection.state.run_actor = actor
    ref = run_access.principal.set(actor["id"])
    correlation = str(uuid.uuid4())
    request_ref = run_access.request_id.set(correlation)
    try:
        if write:
            target = connection.path_params.get("run_id") or connection.path_params.get("task_id")
            if not target and path.startswith("/api/v1/engine/run/"):
                target = (record or {}).get("id")
            try:
                _audit(actor, path, "run-request", target or correlation,
                       correlation, required=True)
            except OSError:
                logger.error("run_audit_unavailable request=%s actor=%s action=%s", correlation, actor["id"], path)
                if not safety or not record:
                    raise HTTPException(503, "run_audit_unavailable: 审计写入失败，禁止新增驾驶操作") from None
                record["auditIncomplete"] = True
        yield
    finally:
        run_access.request_id.reset(request_ref)
        run_access.principal.reset(ref)
        if write:
            current = record or {}
            created = manager.run_record or {}
            if created.get("creationRequestId") == correlation:
                current = created
            elif path == "/api/v1/engine/run":
                current = {}
            state = current.get("gatewayExecution") or {}
            logging.getLogger("uvicorn.error").info(
                        "run_request request=%s actor=%s action=%s task=%s record=%s run=%s state=%s fence=%s command=%s",
                        correlation, actor["id"], path, current.get("taskId"), current.get("id"),
                        current.get("runId"), current.get("state"), (state.get("lease") or {}).get("fence"),
                        (state.get("lastReceipt") or {}).get("commandId"))


app = FastAPI(title="AW-HIL Platform API", version="0.1.0", lifespan=lifespan,
              dependencies=[Depends(_run_authority)])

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






# ---------------------------------------------------------------------------
# In-memory stores (Phase 1-3: no Postgres/Redis yet)
# ---------------------------------------------------------------------------

MAPS = [
    {"id": "Town03", "name": "City Intersection"},
    {"id": "Town01", "name": "Small Town"},
    {"id": "Town05", "name": "Highway Loop"},
]
MAP_IDS = {m["id"] for m in MAPS}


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
    "carla-vehicle", "nissan-patrol",
)
VEHICLE_MODEL_INFO: dict[str, dict] = {
    "nissan-patrol": {"label": "Nissan Patrol（自车 SUV）", "role": "ego",
                      "engine": "carla", "lengthM": None, "widthM": None, "realModel": True},
    "ferrari-488": {"label": "Ferrari 488（自车）", "role": "ego",
                    "engine": None, "lengthM": 4.62, "widthM": 2.3,
                    "realModel": True, "note": "仅用于场景编辑预览"},
    "tesla-model3": {"label": "Tesla Model 3（自车）", "role": "ego",
                     "engine": "carla", "lengthM": 4.69, "widthM": 1.85,
                     "realModel": True},
    "sedan": {"label": "轿车", "role": "traffic", "engine": None,
              "lengthM": 4.62, "widthM": 1.86, "realModel": True, "note": "仅用于场景编辑预览"},
    "suv": {"label": "SUV", "role": "traffic", "engine": None,
            "lengthM": 4.75, "widthM": 1.9, "realModel": True, "note": "仅用于场景编辑预览"},
    "van": {"label": "厢式货车", "role": "traffic", "engine": None,
            "lengthM": 5.1, "widthM": 2.0, "realModel": True, "note": "仅用于场景编辑预览"},
    "bus": {"label": "公交车", "role": "traffic", "engine": None,
            "lengthM": 9.2, "widthM": 2.5, "realModel": False,
            "note": "仅用于场景编辑预览，使用程序化模型"},
    "carla-vehicle": {"label": "CARLA 车辆库", "role": "traffic",
                      "engine": "carla", "lengthM": None, "widthM": None,
                      "realModel": True, "note": "尺寸由 CARLA 蓝图决定"},
}
SENSOR_TYPES = ("camera", "lidar", "radar", "gnss", "imu", "ultrasonic")
SENSOR_CAPABILITY_MAP: dict[str, dict] = {
    "camera": {"carla": "supported", "note": "原生 RGB 相机"},
    "lidar": {"carla": "supported", "note": "原生 LiDAR 点云"},
    "radar": {"carla": "supported", "note": "原生毫米波雷达"},
    "gnss": {"carla": "supported", "note": "原生 GNSS 遥测"},
    "imu": {"carla": "supported", "note": "原生 IMU 遥测"},
    "ultrasonic": {"carla": "partial", "note": "原生几何射线近距检测"},
}
RESOURCE_TYPES = ("vehicle", "sensor", "environment")
RESOURCE_CONFIG_KEYS: dict[str, set[str]] = {
    "vehicle": {"model", "role", "dynamics", "notes", "physicsProfile", "nativePhysics"},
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
ALGORITHM_PROTOCOLS = ("http", "grpc", "ros2", "mcp", "process", "none")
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
                    if kind == "resources" and rec.get("type") == "vehicle":
                        try:
                            _verify_stored_vehicle(rec)
                        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                            logger.warning("Skipping resource with invalid vehicle evidence: %s", rec["id"])
                            continue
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
    authenticated = getattr(request.state, "run_actor", None)
    if authenticated is not None:
        return authenticated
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
           detail: str = "", *, required=False) -> None:
    """Run admission requires evidence before any new control action."""
    entry = {"id": str(uuid.uuid4()), "actorId": actor.get("id"),
             "actorName": actor.get("name"), "action": action,
             "entityType": entity_type, "entityId": entity_id,
             "detail": detail, "createdAt": _now()}
    try:
        management_store.save("audit-logs", entry)
    except OSError as exc:
        if required:
            raise
        logger.warning("P16 audit: could not persist entry: %s", exc)
    audit_log_entries.append(entry)
    if len(audit_log_entries) > AUDIT_MEMORY_LIMIT:
        del audit_log_entries[:len(audit_log_entries) - AUDIT_MEMORY_LIMIT]


run_repository = RunRepository()
fleet_runs = FleetRuns(repository=run_repository)
app.include_router(workstation_router(_require_perm))
app.include_router(fleet_router(fleet_runs, lambda: test_tasks, _require_perm, _audit, ok))
app.include_router(run_catalog_router(run_repository, lambda: replay_store, fleet_runs, lambda: test_tasks,
                                      lambda: evaluations, _actor_from_request, _require_perm, _audit, ok))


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
        elif (role is not None and isinstance(model, str) and model in VEHICLE_MODEL_INFO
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
                    elif type(val) not in (int, float) or not -2**53 < val < 2**53 or not math.isfinite(val):
                        issues.append(f"config.dynamics.{key}: finite number required")
        if "nativePhysics" in config:
            try:
                simulation_snapshot.validate_native_mass(config)
            except ValueError as exc:
                issues.append(f"config.nativePhysics: {exc}")
        if "physicsProfile" in config:
            try:
                vehicle_physics.validate_profile(config)
            except (ValueError, OverflowError) as exc:
                issues.append(f"config.physicsProfile: {exc}")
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
        if "nativePhysics" in config:
            profile = config["nativePhysics"]
            target = target_carla_version(profile)
            matrix = {row["key"]: row["versions"] for row in capability_matrix()["parameters"]}
            params = {"massKg": profile["massKg"]} if "massKg" in profile else profile.get("params") or {}
            keys = [key for key in params if key != "wheels"] + [
                f"wheels.{field}" for wheel in params.get("wheels", [])
                for field in wheel if field != "position"]
            caps["nativePhysics"] = {"blueprintId": profile["blueprintId"],
                "schemaVersion": profile["schemaVersion"], "targetCarlaVersion": target,
                "parameterStatuses": {key: (matrix[key][target]["status"] if target else "legacy-undeclared")
                                      for key in sorted(set(keys))},
                "sha256": content_hash(config), "applied": False, "calibrationStatus": "not-verified"}
        if "physicsProfile" in config:
            profile = config["physicsProfile"]
            caps["physicsProfile"] = {"sourceKind": profile["source"]["kind"],
                "blueprintId": profile["source"]["blueprintId"], "sha256": profile["sha256"],
                "applied": False, "calibrationStatus": "not-verified"}
        return caps
    if res_type == "sensor":
        row = SENSOR_CAPABILITY_MAP.get(config.get("sensorType"), {})
        return {"sensorType": config.get("sensorType"), "carla": row.get("carla"),
                "note": row.get("note")}
    return {"weather": config.get("weather"), "supportsFriction": False,
            "note": "CARLA 网关尚未应用全局附着系数"}


def _verify_stored_vehicle(rec):
    config = rec.get("config") or {}
    history = rec.get("history") or []
    if ("nativePhysics" in config or "nativePhysics" in (rec.get("capabilities") or {})
            or any("nativePhysics" in item.get("config", {}) for item in history)):
        # Stored legacy profiles load even if a later matrix would reject
        # re-saving them; binding/freezing enforces the matrix instead.
        latest = validate_dynamics_profile(config, enforce_capability=False)
        if type(rec["version"]) is not int or rec["version"] < 1 or len(history) != min(rec["version"] - 1, RESOURCE_HISTORY_LIMIT):
            raise ValueError("invalid native mass history")
        for offset, item in enumerate(history, 1):
            old = validate_dynamics_profile(item["config"], enforce_capability=False)
            if (type(item["version"]) is not int or item["version"] != rec["version"] - offset
                    or old["blueprintId"] != latest["blueprintId"]):
                raise ValueError("invalid native mass version or blueprint history")
        rec["capabilities"] = _resource_capabilities("vehicle", config)
    if ("physicsProfile" in config or "physicsProfile" in (rec.get("capabilities") or {})
            or any("physicsProfile" in item.get("config", {}) for item in history)):
        if (type(rec.get("version")) is not int or rec["version"] < 1 or
                len(history) != min(RESOURCE_HISTORY_LIMIT, rec["version"] - 1)):
            raise ValueError("invalid vehicle profile version or truncated history")
        if _validate_resource_config("vehicle", config):
            raise ValueError("invalid vehicle evidence")
        latest = config["physicsProfile"]
        seen_legacy = False
        for i, item in enumerate(history, start=1):
            if type(item["version"]) is not int or item["version"] != rec["version"] - i:
                raise ValueError("invalid vehicle history ordering")
            if "physicsProfile" in item["config"]:
                old = vehicle_physics.validate_profile(item["config"])
                if seen_legacy or any(latest["source"][key] != old["source"][key] for key in ("kind", "blueprintId")):
                    raise ValueError("mixed profile history")
            else:
                seen_legacy = True
        rec["capabilities"] = _resource_capabilities("vehicle", config)


_load_management()


def _resource_references(resource_id: str) -> list[dict]:
    """Who references this resource (scenarios / plans / tasks)."""
    refs: list[dict] = []
    for sc in scenarios.values():
        if resource_id in (sc.get("resourceIds") or []):
            refs.append({"type": "scenario", "id": sc["id"],
                         "name": sc.get("name")})
    def bound(cfg):
        cfg = cfg or {}
        binding = cfg.get("dynamicsBinding") or {}
        if isinstance(binding, dict) and binding.get("id") == resource_id:
            return True
        if isinstance(binding, dict) and any(
                row.get("resourceId") == resource_id
                for row in binding.get("vehicles") or [] if isinstance(row, dict)):
            return True
        return any(ref.get("id") == resource_id
                   for ref in cfg.get("resourceVersions") or [] if isinstance(ref, dict))
    for plan in test_plans.values():
        for i, case in enumerate(plan.get("cases") or []):
            if (resource_id in (case.get("resourceIds") or []) or bound(case)
                    or bound(case.get("executionConfig"))):
                refs.append({"type": "test-plan", "id": plan["id"],
                             "name": plan.get("name"), "case": i})
    for task in test_tasks.values():
        cfg = task.get("executionConfig") or {}
        if (resource_id in (cfg.get("resourceIds") or []) or bound(cfg)
                or any(r.get("id") == resource_id for r in (cfg.get("resourceVersions") or []) if isinstance(r, dict))):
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
    try:
        validate_algorithm_process_registration(algorithm)
        if is_algorithm_process(algorithm):
            trial = algorithm_process_trial(algorithm)
            checks.append({"name": "algorithm_process.trial_run", "passed": True,
                           "detail": f"trial {trial['frames']} frames ok, package {trial['package']} {trial['packageVersion']}"})
    except ValueError as exc:
        checks.append({"name": "algorithm_process.trial_run", "passed": False, "detail": str(exc)})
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


@lru_cache(maxsize=256)
def _archived_task_result(store, run_id, revision):
    # Cache summaries only. Revalidate the replay after atomic replacement or modification.
    return task_replay_summary(store.load(run_id))


def _task_replay_result(task, run_id):
    try:
        result = (_archived_task_result(replay_store, run_id, replay_store.revision(run_id))
                  if isinstance(replay_store, JsonFileReplayStore)
                  else task_replay_summary(replay_store.load(run_id)))
        expected = (task.get("runSnapshotHashes") or {}).get(run_id)
        if (result["taskId"] != task["id"] or result["runId"] != run_id
                or result["taskHash"] != content_hash(simulation_snapshot.task_configuration(task))
                or expected is not None and expected != result["simulationSnapshotHash"]):
            return None
        return {key: value for key, value in result.items() if key not in {"taskId", "taskHash"}}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _task_run_states(task: dict) -> list[dict]:
    """Per-Run state for a task, from the live record + run history.

    A runId found nowhere is "unknown" with dataStatus incomplete —
    missing data is never treated as a pass (spec §9).
    """
    if is_fleet(task):
        return fleet_runs.task_states(task)
    out: list[dict] = []
    live = manager.run_record
    history = {h["runId"]: h for h in run_history}
    for run_id in task.get("runIds") or []:
        if live and run_id in (live.get("runId"), live.get("pendingRunId")):
            state = live["state"]
            if "simulationSnapshot" in live:
                if live.get("taskId") != task["id"]:
                    out.append({"runId": run_id, "state": "unknown", "dataStatus": "incomplete"})
                    continue
                if state in RUN_TERMINAL:
                    out.append(_task_replay_result(task, run_id) or {
                        "runId": run_id, "state": state, "dataStatus": "incomplete"})
                    continue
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
            out.append(_task_replay_result(task, run_id) or {"runId": run_id, "state": "unknown",
                        "dataStatus": "incomplete"})
    return out


def _task_derived_status(task: dict, runs=None) -> str:
    """Effective task status, derived from its Runs (P16 proposal).

    Stored status only records the last explicit action (draft /
    cancelled); anything submitted derives from the Runs so a finished
    Run shows up without a manual refresh. Never "passed" — evaluation
    is P17; outcome "completed" only means every Run finished.
    """
    stored = task.get("status") or "draft"
    if stored in ("draft", "cancelled", "failed"):
        return stored
    if runs is None:
        runs = _task_run_states(task)
    if not runs:
        return "submitted" if stored == "submitted" else stored
    if is_fleet(task) and runs[0]["state"] == "CREATED":
        return "submitted"
    states = [r["state"] for r in runs]
    if any(s == "RUNNING" for s in states):
        return "running"
    if any(s == "PAUSED" for s in states):
        return "paused"
    if any(s == "FAILED" for s in states):
        return "failed"
    if any(s == "unknown" for s in states) or any(r["dataStatus"] != "complete" for r in runs):
        return "incomplete"
    if all(s == "COMPLETED" for s in states):
        return "completed"
    if any(s == "STOPPED" for s in states):
        return "cancelled"
    return stored


def _task_view(task: dict) -> dict:
    """Task + live aggregation (runs, outcome, summary)."""
    runs = _task_run_states(task)
    status = _task_derived_status(task, runs)
    try:
        scenario_id = _resolve_scenario_version(task.get("scenarioVersionId"))[0]["id"]
    except HTTPException:
        scenario_id = None
    outcome = {"completed": "completed", "failed": "failed",
               "running": "running", "paused": "running",
               "cancelled": "cancelled"}.get(status, "incomplete")
    declared_target = (task.get("executionConfig") or {}).get("executionTarget")
    try:
        dynamics_binding = binding_from_config(task.get("executionConfig") or {}, required=False)
        binding_error = None
    except ValueError as exc:
        dynamics_binding, binding_error = None, str(exc)
    formal = is_formal_config(task.get("executionConfig") or {})
    binding_status = ("bound" if dynamics_binding else
                      "formal-unbound-blocked" if formal else "legacy-unbound")
    # The version bodies are available through explicit preflight and replay detail.
    summary = {k: v for k, v in task.items() if k != "frozenInputs"}
    return {**summary, "scenarioId": scenario_id, "status": status, "storedStatus": task.get("status"),
            "dynamicsBinding": dynamics_binding, "dynamicsBindingStatus": binding_status,
            **({"dynamicsBindingError": binding_error} if binding_error else {}),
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
    if "mode" in cfg and not any(m["id"] == cfg["mode"] for m in registry_snapshot()["modes"]):
        issues.append("executionConfig.mode: unknown simulation mode")
    if "trafficPlan" in cfg:
        if (cfg.get("mode") != "single-ai" or cfg.get("executionTarget") != "carla-gateway"
                or cfg.get("resourceIds") or "faults" in cfg
                or any(k in cfg for k in ("participants", "seed", "npcCount"))):
            issues.append("executionConfig.trafficPlan: 需绑定原生任务，不可混用旧参与者、故障或未版本化资源；"
                          "动力学档案须用 dynamicsBinding 绑定")
        try:
            run_traffic.validate_plan(cfg["trafficPlan"])
        except ValueError as exc:
            issues.append(f"executionConfig.trafficPlan: {exc}")
    if "faults" in cfg:
        if cfg.get("mode") != "single-ai" or cfg.get("executionTarget") != "carla-gateway":
            issues.append("executionConfig.faults: 仅允许 CARLA 单车 AI 任务")
        try:
            validate_fault_plan(cfg["faults"])
        except ValueError as exc:
            issues.append(f"executionConfig.faults: {exc}")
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
    try:
        binding_from_config(cfg)  # formal configs must bind dynamics profiles
    except ValueError as exc:
        issues.append(f"executionConfig.dynamicsBinding: {exc}")
    return issues


def _freeze_task_inputs(task, execution_config=None):
    config = task.get("evaluationConfig") or {}
    if "ruleVersion" in config:
        rule = _rule_by_version(config["ruleVersion"])
    elif "ruleId" in config:
        rule = eval_rules.get(str(config["ruleId"]))
    else:
        rule = _latest_rule()
    return {"task": simulation_snapshot.task_configuration(task),
            "resources": simulation_snapshot.freeze_resources(
                execution_config if execution_config is not None else task.get("executionConfig") or {}, resources),
            "evaluation": simulation_snapshot.freeze_evaluation(config, rule, metric_latest)}


def _task_run_config(cfg):
    """Derive a task Run from one authoritative configuration, never override its selected versions."""
    if cfg.get("taskId") is None:
        return cfg
    task = test_tasks.get(cfg["taskId"])
    if not task:
        raise HTTPException(404, "test task not found")
    requested = copy.deepcopy(task.get("executionConfig") or {})
    try:
        scene, version = _resolve_scenario_version(task["scenarioVersionId"])
        requested.update(scenarioId=scene["id"], versionId=version["id"])
    except HTTPException:
        requested.update(scenarioId="missing-task-scenario", versionId=task["scenarioVersionId"])
    requested.update(algorithmVersionId=task.get("algorithmVersionId"), taskId=task["id"])
    for key in ("executionTarget", "scenarioId", "versionId", "algorithmVersionId", "mode",
                "dynamicsBinding", "resourceVersions", *simulation_snapshot.RUN_DEFAULTS):
        if cfg.get(key) is not None and cfg[key] != requested.get(key, simulation_snapshot.RUN_DEFAULTS.get(key)):
            raise HTTPException(409, f"{key} differs from the saved task")
    if cfg.get("expectedGateway") is not None:
        if requested.get("expectedGateway") is not None and not same_gateway(requested["expectedGateway"], cfg["expectedGateway"]):
            raise HTTPException(409, "gateway differs from the saved task")
        requested["expectedGateway"] = cfg["expectedGateway"]
    requested["expectedSimulationSnapshotHash"] = cfg.get("expectedSimulationSnapshotHash")
    return requested


def _record_task_start(record):
    """Called once a start is confirmed, including reconciliation of an unknown command."""
    task_id = record.get("taskId")
    if task_id is None:
        return
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(409, "originating task unavailable")
    if record["runId"] in task.get("runIds", []):
        return
    previous = copy.deepcopy(task)
    task.setdefault("runIds", []).append(record["runId"])
    task.setdefault("runSnapshotHashes", {})[record["runId"]] = record["executionBinding"]["simulationSnapshotHash"]
    task.update(status="submitted", updatedAt=_now())
    _mgmt_persist("test-tasks", task_id, previous)


def _gateway_error(record, exc):
    state = record.get("gatewayExecution") or {}
    pending = state.get("pending") or {}
    request = pending.get("request") or pending.get("command") or {}
    lease = state.get("lease") or {}
    last = state.get("lastReceipt") or {}
    detail = {"code": exc.reason, "reason": str(exc),
              "requestId": getattr(exc, "request_id", None) or request.get("requestId")
              or request.get("commandId") or state.get("reconcileRenewId") or last.get("commandId"),
              "fence": lease.get("fence"), "nextAction": "只读对账，仍无法核验请人工检查原网关，禁止重发"
              if pending else "核对原持有者并安全停止、释放，禁止继续驾驶"}
    if state.get("preparationFailure"):
        detail["preparation"] = state["preparationFailure"]
    if isinstance(exc, GatewayRecoveryBlocked):
        detail["nextAction"] = "保留控制锁，人工核对原世界、车辆与原生恢复记录，禁止重发或释放"
    record["gatewayError"] = detail
    return f"{exc}（请求 {detail['requestId']}，代次 {detail['fence']}）。{detail['nextAction']}"


def _record_task_failure(record, action, reason, *, restored=False):
    """Terminal failure bookkeeping: failure report + task link.

    A pre-start failure still belongs to the task: the reserved pending
    Run ID is linked so the task derives failed instead of staying draft.
    """
    state = record.get("gatewayExecution") or {}
    report = {"schemaVersion": "aw-hil.failure-report/1", "action": action,
              "reason": str(reason), "state": record.get("state"),
              "runRecordId": record.get("id"),
              "runId": record.get("runId") or record.get("pendingRunId"),
              "taskId": record.get("taskId"), "at": _now(),
              "recoveryRequired": bool(state.get("pending") or state.get("recoveryStop")
                                       or (state.get("lease") or {}).get("phase") not in (None, "LEASED", "STOPPED")),
              "leaseReleased": state.get("released") is True,
              "productionAccepted": False}
    if restored:
        report.update(recoveryStatus="restored", recoveryRequired=False)
    if record.get("gatewayError"):
        report["gatewayError"] = copy.deepcopy(record["gatewayError"])
    record["failureReport"] = report
    _sync_task_failure(record)
    return report


def _sync_task_failure(record):
    report = record["failureReport"]
    task_id = record.get("taskId")
    task = test_tasks.get(task_id) if task_id else None
    if task is not None:
        previous = copy.deepcopy(task)
        run_id = report["runId"]
        if run_id and run_id not in task.get("runIds", []):
            task.setdefault("runIds", []).append(run_id)
        reports = task.setdefault("failureReports", [])
        reports[:] = [r for r in reports if r.get("runRecordId") != report["runRecordId"]]
        reports.append(copy.deepcopy(report))
        task.update(status="failed", updatedAt=_now())
        _mgmt_persist("test-tasks", task_id, previous)


def _has_cloud_markers(cfg) -> bool:
    cfg = cfg or {}
    return cfg.get("mode") == "multi-vut" or "cloudControl" in cfg or "bsm" in cfg


def _overlay_execution_config(cfg, overlay):
    """Overlay one executionConfig layer on another (plan inheritance).

    dynamicsBinding and the vehicle entry of resourceVersions are two
    spellings of one declaration: a higher-precedence layer declaring
    either replaces the lower layer's vehicle binding instead of
    conflicting with it, while non-vehicle resourceVersions survive.
    """
    overlay = copy.deepcopy(overlay or {})
    if "resourceVersions" in overlay and "dynamicsBinding" not in overlay:
        refs = overlay["resourceVersions"]
        if isinstance(refs, list) and any(
                isinstance(ref, dict) and ref.get("type") == "vehicle" for ref in refs):
            cfg.pop("dynamicsBinding", None)
    if "dynamicsBinding" in overlay and "resourceVersions" not in overlay:
        refs = cfg.get("resourceVersions")
        if isinstance(refs, list):
            kept = [ref for ref in refs
                    if not (isinstance(ref, dict) and ref.get("type") == "vehicle")]
            if kept:
                cfg["resourceVersions"] = kept
            else:
                cfg.pop("resourceVersions", None)
    cfg.update(overlay)
    return cfg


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
        # A plan is a draft: cases may stay unbound here, but a declared
        # binding must be well-formed and reference existing profiles.
        # Generation enforces the binding for formal tasks.
        case_cfg = case.get("executionConfig") or {}
        if not isinstance(case_cfg, dict):
            issues.append(f"cases[{i}].executionConfig: must be an object")
            continue
        if _has_cloud_markers(case_cfg):
            issues.append(f"cases[{i}]: 计划用例不支持四车云控任务，请在云控入口逐车绑定动力学档案创建")
        merged = _overlay_execution_config(
            dict(case_cfg),
            {key: case[key] for key in ("dynamicsBinding", "resourceVersions") if key in case})
        if "dynamicsBinding" in merged or "resourceVersions" in merged:
            try:
                binding = binding_from_config(merged, required=False)
                if binding is not None:
                    freeze_binding_resources(binding, resources)
            except ValueError as exc:
                issues.append(f"cases[{i}].dynamicsBinding: {exc}")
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
    "COMPLETED": (),
    "STOPPING": ("STOPPED", "COMPLETED", "FAILED"),
    "STOPPED": (),
    "FAILED": (),  # recovery updates the physical stop receipt, never the business terminal
}
# Terminal states: the Run record is kept, a new Run must be created to
# run again. Physical stop and lease release do not reopen a terminal Run.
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


def _loop_wall_ms(elapsed_ns: int, *, budget_steps: int | None = None) -> float:
    """Keep three decimals without rounding a §73 deadline miss into a pass."""
    rounded = round(elapsed_ns / 1_000_000, 3)
    if budget_steps:
        limit_ms = budget_steps * 50
        if elapsed_ns > limit_ms * 1_000_000 and rounded == limit_ms:
            return limit_ms + .001
    return rounded


@contextmanager
def _brake_stage(result, key):
    """Measured subsets of platform confirmation, never an additional checkpoint."""
    row = result.get("brakeTimingMs")
    if row is None:
        yield
        return
    start = perf_counter_ns()
    try:
        yield
    finally:
        row[key] = _loop_wall_ms(perf_counter_ns() - start)


class EngineManager:
    def __init__(self):
        self.status = "idle"          # idle | running | paused | stopped
        self.run_id: Optional[str] = None
        self.run_config: dict = {}
        self.started_at: Optional[str] = None
        self.lock = asyncio.Lock()
        # P13: the current Run record (state machine + immutable binding).
        self.run_record: Optional[dict] = None
        self._creating_run = False
        self._gateway_executor = None
        self._gateway_archive = None
        self._gateway_action_busy = False
        self._gateway_loop_task = None
        self._lease_keepalive_task = None
        self._gateway_loop_requested_action = None

    async def snapshot(self) -> dict:
        record = self.run_record or {}
        execution = record.get("gatewayExecution") or {}
        confirmed = execution.get("clock")
        phase = execution.get("confirmedPhase") or record.get("state")
        unknown = record.get("gatewayOutcomeUnknown") is True
        if unknown:
            reason = f"Last confirmed phase is {phase}. Reconcile the gateway receipt before continuing."
        elif confirmed:
            reason = f"Frame and time are from the gateway's last confirmed {phase} receipt."
        else:
            reason = "No native Run frame has been confirmed."
        return {"runId": record.get("runId"), "source": "carla-gateway",
                "status": "unknown" if unknown else record["state"].lower() if confirmed else "unavailable",
                "frameId": confirmed.get("frame") if confirmed else None,
                "simulationTime": confirmed.get("simulationTime") if confirmed else None, "ego": None,
                "npcs": [], "events": [], "collisions": None, "nearMisses": None,
                "executionReady": False, "reason": reason}

    @staticmethod
    def _guard_gateway_execution(record, action):
        if record and record.get("executionTarget") == "carla-gateway":
            raise HTTPException(409, f"executionTarget carla-gateway cannot {action}: use an enabled explicit gateway lifecycle action; no fallback is allowed")

    async def execution_preflight(self, cfg, *, bound=None):
        if bound is None:
            cfg = _task_run_config(cfg)
        report = await execution_preflight(cfg, resolve_scene=self._resolve_binding,
            resolve_algorithm=lambda reference: _resolve_algorithm_version(reference)[0],
            gateway=gateway_client, bound=bound, transport_enabled=gateway_execution_enabled())
        binding = report["binding"]
        try:
            if bound is not None:
                simulation_snapshot.verify_run(self.run_record, enforce_dynamics_binding=True)
            else:
                task = test_tasks.get(cfg.get("taskId"))
                if task and ("frozenInputs" in task or "frozenInputsHash" in task):
                    inputs = task["frozenInputs"]
                    if (content_hash(inputs) != task["frozenInputsHash"]
                            or inputs["task"] != simulation_snapshot.task_configuration(task)):
                        raise ValueError("saved task configuration hash mismatch")
                    for key in ("scene", "algorithm"):
                        if inputs[key + "Hash"] != (binding.get(key) or {}).get("snapshotHash"):
                            raise ValueError(f"{key}: task version unavailable or its content changed")
                else:
                    inputs = _freeze_task_inputs(task or {}, cfg if task is None else None)
                snapshot = simulation_snapshot.build_snapshot(
                    binding, cfg, task, inputs["resources"], inputs["evaluation"])
                binding["simulationSnapshot"] = snapshot
                simulation_snapshot.check_execution(snapshot, binding)
            check = {"passed": True, "detail": "配置版本及摘要一致，尚未应用到引擎"}
        except (ValueError, KeyError, TypeError) as exc:
            check = {"passed": False, "detail": str(exc)}
        report["checks"].append({"name": "simulation_snapshot", **check})
        return report

    def restore_gateway_checkpoint(self):
        if self.run_record is None:
            self.run_record = gateway_recovery.load(replay_store)

    def _gateway_adapter(self):
        if self._gateway_executor is None:
            self._gateway_executor = GatewayExecutionAdapter(gateway_client,
                checkpoint=lambda record: gateway_recovery.checkpoint(replay_store, record))
        return self._gateway_executor

    async def _gateway_confirmed(self, record, result):
        # The gateway has already committed the command. A disconnected
        # caller must not drop a confirmed frame or free admission while the
        # corresponding checkpoint is being written.
        committed = asyncio.create_task(self._apply_gateway_confirmation(record, result))
        try:
            confirmed = await asyncio.shield(committed)
            if result.get("action") not in ("advance", "step"):
                with _brake_stage(result, "checkpointMs"):
                    gateway_recovery.checkpoint(replay_store, record)
            return confirmed
        except asyncio.CancelledError:
            await committed
            raise

    async def _apply_gateway_confirmation(self, record, result):
        action = result.get("action")
        state = record["gatewayExecution"]
        if action == "release":
            state["released"] = True
            if record.get("failureReport"):
                record["failureReport"]["leaseReleased"] = True
                _sync_task_failure(record)
        # A recovered receipt updates the physical phase only. Never restart
        # a driving loop or restore authority after an interrupted session.
        if not action or (state.get("recoveryOnly") and action != "stop"):
            return record
        receipt = result.get("receipt") or {}
        evidence = receipt.get("result") or {}
        if action == "initialize" and emergency_stop.plan(record.get("simulationSnapshot")):
            record["emergencyStopPreparation"] = copy.deepcopy(evidence.get("emergencyStopPreparation"))
        if action in {"step", "advance"}:
            source = (((record.get("executionBinding") or {}).get("gateway") or {}).get("source") or {})
            record["bodyVelocityAngle"] = body_velocity_angle(
                evidence.get("recordedFrame"), evidence, source.get("egoId"))
            if evidence.get("collisionStopRequired") is True:
                record["collisionStopRequired"] = True
            algorithm = ((record.get("executionBinding") or {}).get("algorithm") or {}).get("snapshot")
            sensor_rest = is_sensor_rest(algorithm)
            archive = self._gateway_archive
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
                    fault = ((record.get("simulationSnapshot") or {}).get("components") or {}).get("faults") or {}
                    bound_hash = record["gatewayExecution"].get("sensorFaultHash")
                    archived_plan = archive.header.get("sensorFaultPlan") if archive is not None else None
                    if (archived_plan != fault.get("value") or bound_hash != (
                            fault["sha256"] if fault.get("value") is not None else None)):
                        raise ValueError("sensor fault plan differs from confirmed start")
                    decision = validate_sensor_rest_step(step, measurement, sensors,
                        first_frame=previous is None, input_clock=previous_clock, fault_plan=fault.get("value"),
                        input_step=previous_clock["frame"] - archive.header["start"]["frame"] if fault.get("value") else None)
                except (ValueError, TypeError, KeyError):
                    logger.warning("Invalid sensor REST step evidence for run %s", record.get("runId"), exc_info=True)
                if decision is None:
                    record["lastSensorAlgorithmDecision"] = {"state": "invalid-evidence", "inputFrame": None,
                        "outputFrame": clock, "reason": "sensor REST evidence missing or inconsistent; stop the Run"}
                else:
                    record["lastSensorAlgorithmDecision"] = {key: decision[key] for key in ("state", "reason", "requestId", "fault") if key in decision}
                    record["lastSensorAlgorithmDecision"].update(inputFrame=step["observation"]["frame"], outputFrame=clock)
                record["gatewayExecution"]["algorithmRuntimeConnected"] = bool(decision and decision["state"] == "applied")
            continuous = result.get("continuousSensorLoop") is True
            wal = archive.wal if archive is not None else None
            before_checkpoints = archive.frames_written if archive is not None else 0
            if archive is not None:
                try:
                    checkpoint_timing.mark("dispatchAndValidation")
                    with _brake_stage(result, "archiveMs"):
                        await asyncio.to_thread(archive.append, receipt,
                            include_algorithm_step=not sensor_rest or decision is not None)
                    if wal is not None and not continuous:
                        await asyncio.to_thread(wal.drain)
                    checkpoint_timing.mark("resume")
                except (OSError, ValueError, KeyError, TypeError):
                    record["replayNote"] = "CARLA evidence capture incomplete; see replay gaps"
                    logger.warning("CARLA evidence checkpoint failed for run %s", record.get("runId"),
                                   exc_info=True)
            if wal is not None:
                self._wal_progress(record, archive)
            if emergency_stop.selected(algorithm):
                try:
                    with _brake_stage(result, "decisionMs"):
                        if archive is None or archive.frames_written != before_checkpoints + 1:
                            raise ValueError("未确认本步归档")
                        point = emergency_stop.decision(evidence["algorithmStep"], evidence["recordedFrame"])
                        record["brakeProgress"] = copy.deepcopy(point)
                except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
                    record["brakeProgress"] = {"phase": "safe-stop", "reason": "制动试验控制回读或归档未确认"}
            if (continuous or wal is not None) and (archive is None or archive.frames_written != before_checkpoints + 1
                    or wal is not None and record["algorithmLoop"]["wal"]["failed"]):
                loop = record["algorithmLoop"]
                loop["checkpointFailures"] += 1
                reason = ("CARLA WAL write or background sync failed" if wal is not None else
                          "confirmed CARLA advance is missing its durable replay checkpoint")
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
            self._start_lease_keepalive(record)
        elif action == "start":
            self._stop_lease_keepalive()
            self.run_id = record["pendingRunId"]
            record["runId"] = self.run_id
            if evidence.get("rawSensorArchiveError") in RAW_SENSOR_ERRORS:
                record["rawSensorArchiveError"] = evidence["rawSensorArchiveError"]
            try:
                preparation = record["gatewayExecution"].get("trafficPreparation")
                if preparation is not None:
                    evidence = {**evidence, "trafficPreparation": copy.deepcopy(preparation)}
                self._gateway_archive = CarlaRunArchive(replay_store, record, evidence)
                if "simulationSnapshot" in record:
                    await asyncio.to_thread(self._gateway_archive.prepare_snapshot)
            except (TypeError, ValueError, KeyError, OSError):
                self._gateway_archive = None
                record["replayNote"] = "CARLA recording could not be bound to the confirmed start"
                if "simulationSnapshot" in record:
                    record["snapshotArchiveError"] = "运行快照归档失败，禁止继续推进，请停止并核对运行记录"
                logger.warning("CARLA archive setup failed for run %s", self.run_id, exc_info=True)
            self.started_at = _now()
            self.status = "running"
            self._transition(record, "RUNNING", "provider confirmed explicit external-step start; no automatic algorithm loop")
            try:
                _record_task_start(record)
            except HTTPException:
                # The external start already happened. Preserve the real state, lease and stop path.
                record["taskLinkError"] = "已确认启动，任务关联持久化失败，请停止并核对运行记录"
                logger.exception("Could not persist task for confirmed Run %s", self.run_id)
        elif action == "pause":
            self.status = "paused"; self._transition(record, "PAUSED", "provider confirmed pause")
            archive = self._gateway_archive
            if archive is not None and archive.wal is not None:
                try:
                    await asyncio.to_thread(archive.wal.drain)
                except (OSError, ValueError):
                    self._wal_failure(record, "CARLA WAL sync failed at pause")
                    self._gateway_loop_requested_action = "stop"
                finally:
                    self._wal_progress(record, archive)
        elif action == "resume":
            self.status = "running"; self._transition(record, "RUNNING", "provider confirmed resume")
        elif action == "stop":
            self._stop_lease_keepalive()
            if record.get("failureReport"):
                record["failureReport"]["recoveryStatus"] = "restored"
                record["failureReport"]["recoveryRequired"] = False
                _sync_task_failure(record)
            checkpoint_timing.mark_stop("gatewayStop")
            record["gatewayExecution"]["algorithmRuntimeConnected"] = False
            if record["state"] in ("STOPPED", "COMPLETED") or result.get("idempotent"):
                return record  # idempotent recovery retry already confirmed
            termination = emergency_stop.termination(record, self._gateway_loop_requested_action == "stop")
            if record["state"] not in ("STOPPING", "FAILED"):
                self._transition(record, "STOPPING", "provider confirmed stop requested")
            self.status = "stopped"
            # Physical STOPPED is the gateway lease phase. A brake trial cannot
            # commit its business outcome before verification of the sealed replay.
            if not termination and record["state"] != "FAILED":
                if record.get("failureReport") or record["gatewayExecution"].get("recoveryOnly"):
                    self._transition(record, "FAILED", "受限安全恢复已确认，原运行失败")
                    if not record.get("failureReport"):
                        _record_task_failure(record, "stop", record["stateReason"], restored=True)
                else:
                    self._transition(record, "STOPPED", "provider confirmed stop")
            archive, self._gateway_archive = self._gateway_archive, None
            replay = None
            if archive is not None:
                try:
                    with _brake_stage(result, "archiveFinishMs"):
                        replay = await asyncio.to_thread(archive.finish, (termination or {}).get("reason") or "provider confirmed stop", _now(),
                            **({"brake_termination": termination} if termination else {}),
                            raw_sensor_archive=evidence.get("rawSensorArchive"),
                            raw_sensor_archive_error=evidence.get("rawSensorArchiveError") or record.get("rawSensorArchiveError"),
                            collision_evidence=evidence.get("collisionEvidence"),
                            dynamics_receipts=(record.get("gatewayExecution") or {}).get("dynamicsReceipts"),
                            **({"traffic_cleanup": evidence["trafficCleanup"]} if "trafficCleanup" in evidence else {}))
                except (OSError, ValueError, KeyError, TypeError):
                    record["replayNote"] = "CARLA replay publication failed; durable checkpoints retained"
                    if archive.wal is not None:
                        record["replayNote"] = "CARLA WAL or publication failed; pending evidence requires reconciliation"
                        self._wal_failure(record, "CARLA WAL sync, verification or publication failed")
                        self._wal_progress(record, archive)
                    logger.warning("CARLA replay publication failed for run %s", record.get("runId"),
                                   exc_info=True)
                else:
                    checkpoint_timing.mark_stop("archiveResume")
                    if archive.wal is not None:
                        self._wal_progress(record, archive, published=replay is not None)
                    if replay is not None:
                        if termination and record["state"] != "FAILED":
                            outcome = replay["terminalState"]
                            reason = termination["reason"] or ("制动工况已完成" if outcome == "COMPLETED"
                                else emergency_stop.report(replay)["reason"])
                            self._transition(record, outcome, reason)
                            if outcome == "FAILED":
                                _record_task_failure(record, "brake-test", reason, restored=True)
                        recording = replay["recording"]
                        if "trafficCoverage" in recording:
                            record["trafficCoverage"] = copy.deepcopy(recording["trafficCoverage"])
                        if "simulationSnapshot" in replay:
                            try:
                                with _brake_stage(result, "indexMs"):
                                    await asyncio.to_thread(run_repository.ingest_single, replay, task=_task_for_run(replay["runId"]))
                            except (KeyError, TypeError, ValueError, OSError):
                                record["repositoryError"] = "统一证据索引写入失败，源归档保留，须按 Run 核验回填"
                                logger.exception("Run index publication failed for %s", self.run_id)
                        if "sensorFaultCoverage" in recording:
                            record["sensorFaultCoverage"] = copy.deepcopy(recording["sensorFaultCoverage"])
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
                        with _brake_stage(result, "evaluationMs"):
                            await _auto_evaluate_run(record)
                        checkpoint_timing.mark_stop("autoEvaluate")
                    elif record.get("replayNote") is None:
                        record["replayNote"] = "No native step evidence was received for this Run"
            if termination and replay is None and record["state"] != "FAILED":
                reason = record.get("replayNote") or termination.get("reason") or "制动工况缺少可核验的归档"
                self._transition(record, "FAILED", reason)
                _record_task_failure(record, "brake-test", reason, restored=True)
            loop = record.get("algorithmLoop") or {}
            if loop.get("checkpointFailures"):
                record["replayNote"] = "CARLA replay evidence incomplete after a confirmed advance; check replay gaps and coverage"
            # An acknowledged stop cannot be retried. Retain it even when
            # final publication fails, but never certify the batch as timely.
            if loop.get("state") == "running" and loop.get("completedSteps") and not loop.get("lastError"):
                if archive is None or replay is None:
                    loop["lastError"] = "confirmed stop without a published CARLA replay"
                else:
                    try:
                        await asyncio.to_thread(archive.verify_sensor_loop_replay, replay)
                        checkpoint_timing.mark_stop("verifyReplay")
                    except (KeyError, TypeError, ValueError):
                        loop["lastError"] = "incomplete CARLA replay evidence after confirmed stop"
                        logger.warning("Incomplete sensor loop replay for Run %s", record.get("runId"), exc_info=True)
        record["executionReady"] = False
        record["gatewayOutcomeUnknown"] = False
        return record

    @staticmethod
    def _wal_progress(record, archive, *, published=False):
        loop = record.get("algorithmLoop")
        if loop and loop.get("archiveMode") == WAL_MODE:
            loop["wal"] = {**archive.wal.stats(), "published": published}

    @staticmethod
    def _wal_failure(record, reason):
        loop = record.get("algorithmLoop")
        if not loop:
            # Cancellation can leave a bound WAL before a batch is created.
            record["replayNote"] = reason
            return
        if not loop["checkpointFailures"]:
            loop["checkpointFailures"] = 1
        loop["lastError"] = f"{loop['lastError']}; {reason}" if loop["lastError"] else reason

    def _start_lease_keepalive(self, record):
        self._stop_lease_keepalive()
        async def loop():
            while record.get("state") == "READY" and self.run_record is record:
                await asyncio.sleep(10)
                if record.get("state") != "READY" or self._gateway_action_busy:
                    continue
                self._gateway_action_busy = True
                try:
                    await self._gateway_adapter().keepalive(record)
                except EngineGatewayError as exc:
                    reason = _gateway_error(record, exc)
                    record["gatewayOutcomeUnknown"] = bool(record["gatewayExecution"]["pending"])
                    record["gatewayExecution"]["recoveryOnly"] = True
                    self._transition(record, "FAILED", reason)
                    _record_task_failure(record, "keepalive", reason)
                    gateway_recovery.checkpoint(replay_store, record)
                    return
                finally:
                    self._gateway_action_busy = False
        self._lease_keepalive_task = asyncio.create_task(loop(), name="carla-lease-keepalive")

    def _stop_lease_keepalive(self):
        task, self._lease_keepalive_task = self._lease_keepalive_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def shutdown_wal(self):
        # The loop is a background task, outside the ASGI request drain.
        # Give its in-flight control receipt and stop marker a single owner.
        loop = (self.run_record or {}).get("algorithmLoop") or {}
        if loop.get("archiveMode") == WAL_MODE:
            try:
                await self._request_gateway_loop_action("stop")
            except HTTPException:
                logger.warning("WAL shutdown could not confirm stop; no automatic retry", exc_info=True)
        archive = self._gateway_archive
        if archive is not None and archive.wal is not None:
            await asyncio.to_thread(archive.wal.close)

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
            "advance": {"RUNNING"}, "stop": {"READY", "RUNNING", "PAUSED", "STOPPING", "FAILED", "STOPPED", "COMPLETED"}}
        if action not in allowed or record["state"] not in allowed[action]:
            raise _run_illegal(record, action, ", ".join(sorted(allowed.get(action, set()))))
        if record.get("gatewayOutcomeUnknown"):
            raise HTTPException(409, _gateway_error(record, GatewayOutcomeUnknown()))
        if action == "stop" and (record.get("gatewayExecution") or {}).get("confirmedPhase") == "STOPPED":
            return record
        if action in {"initialize", "start"}:
            try:
                simulation_snapshot.verify_run(record, enforce_dynamics_binding=True)
            except ValueError as exc:
                raise HTTPException(409, f"simulation_snapshot: {exc}") from exc
        if record.get("taskLinkError") and action in {"step", "advance", "resume"}:
            raise HTTPException(409, record["taskLinkError"])
        if record.get("snapshotArchiveError") and action in {"step", "advance", "resume"}:
            raise HTTPException(409, record["snapshotArchiveError"])
        if record.get("collisionStopRequired") and action in {"step", "advance", "resume"}:
            raise HTTPException(409, "native_collision_stop_required")
        algorithm = ((record.get("executionBinding") or {}).get("algorithm") or {}).get("snapshot")
        sensor_rest = is_sensor_rest(algorithm)
        if emergency_stop.selected(algorithm):
            if action == "start" and getattr(self, "_trial_admission", None) is not asyncio.current_task():
                raise HTTPException(409, "请从紧急制动工况入口确认启动")
            if action in {"pause", "resume", "step", "advance"} and (
                    action != "advance" or self._active_gateway_loop() is not asyncio.current_task() or payload):
                raise HTTPException(409, "制动工况仅允许专用控制器推进或提前停止")
        archive = self._gateway_archive
        if action in {"step", "advance", "resume"} and archive is not None and archive.setup_failed:
            raise HTTPException(409, "CARLA WAL setup failed; stop required")
        if action in {"step", "advance", "resume"} and archive is not None and archive.wal is not None:
            loop = record.get("algorithmLoop")
            if not loop or loop.get("checkpointFailures") or archive.wal.stats()["failed"]:
                if loop:
                    self._wal_failure(record, "CARLA WAL failure requires a confirmed stop")
                    self._wal_progress(record, archive)
                raise HTTPException(409, "CARLA WAL failure requires a confirmed stop")
        if action in {"step", "advance"} and archive is not None and archive.wal is not None:
            try:
                archive.check_advance()
            except (ValueError, OSError) as exc:
                self._wal_failure(record, "CARLA WAL unavailable or queue full")
                self._wal_progress(record, archive)
                raise HTTPException(409, "CARLA WAL unavailable or queue full; stop required") from exc
        if sensor_rest and action in {"step", "advance"}:
            if payload not in (None, {}):
                raise HTTPException(409, "bound sensor REST algorithm owns this Run's control input")
            state = (record.get("lastSensorAlgorithmDecision") or {}).get("state")
            if state in {"safe-stop", "invalid-evidence"}:
                raise HTTPException(409, "sensor REST Run requires stop after safety or evidence failure")
            state = (record.get("algorithmLoop") or {}).get("state")
            if state in {"failed", "unknown", "reconciled-stop-required", "cancelled"}:
                raise HTTPException(409, "sensor REST Run requires stop after a failed or interrupted loop")
        if self._creating_run:
            raise HTTPException(409, "Run creation/start admission is in flight")
        try:
            if action == "initialize" and record["state"] == "CREATED":
                report = await self.execution_preflight({"executionTarget": "carla-gateway"}, bound=record["executionBinding"])
                hard = {"simulation_snapshot", "scene_binding", "algorithm_binding", "algorithm_contract", "gateway_available",
                        "gateway_connected", "gateway_identity", "gateway_clock", "gateway_run_lifecycle"}
                if sensor_rest:
                    hard.add("gateway_algorithm_sensors")
                checks = {row["name"]: row["passed"] for row in report["checks"]}
                if not all(checks.get(key) is True for key in hard):
                    raise HTTPException(409, "gateway initialization preflight gates failed")
                if emergency_stop.selected(algorithm):
                    status = await gateway_client.execute_request("GET", "/api/engine/execution/status")
                    caps = status.get("providerCapabilities") or {}
                    if (caps.get("emergencyStop60") is not True or caps.get("collisionEvidence") is not True
                            or algorithm_loop_limit(status) < emergency_stop.PARAMS["maxSteps"]):
                        raise HTTPException(409, "当前网关无法执行专用制动工况或缺少碰撞取证能力")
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
            if action == "stop":
                checkpoint_timing.begin_stop()
            brake = record.get("brakeLoop")
            trial = (action in ("advance", "stop") and brake and brake.get("state") == "running"
                     and self._active_gateway_loop() is asyncio.current_task())
            if not continuous and not trial:
                return await self._gateway_confirmed(record, await adapter.perform(record, action, payload))
            started = perf_counter()
            # A bound brake advance reuses the stream, never the sensor loop's
            # lease shortcut or WAL semantics. Stop runs outside the batch.
            with (continuous_step_connection(binding=record["gatewayExecution"]["lease"]["binding"])
                  if action == "advance" else nullcontext()):
                result = await adapter.perform(record, action, payload, continuous=continuous)
            received = perf_counter()
            receipt = result.get("receipt") or {}
            frame = (receipt.get("result") or {}).get("frame")
            if continuous:
                result["continuousSensorLoop"] = True
            if trial:
                result["brakeTimingMs"] = {"frame": frame, "commandId": receipt.get("commandId")}
            if action == "advance":
                checkpoint_timing.begin_frame(frame)
            try:
                await self._gateway_confirmed(record, result)
            finally:
                if action == "advance":
                    checkpoint_timing.end_frame()
            finished = perf_counter()
            timing = {**result.get("adapterTimingMs", {}),
                "platformConfirmationMs": round((finished - received) * 1000, 3),
                "totalMs": round((finished - started) * 1000, 3)}
            if trial:
                timing.update(result["brakeTimingMs"])
                if action == "stop":
                    brake["stopTimingsMs"] = timing
                else:
                    brake["stageTimingsMs"].append(timing)
                return record
            provider = result["receipt"]["result"].get("providerTimingMs")
            if (isinstance(provider, dict) and 0 < len(provider) <= 12
                    and all(type(key) is str and len(key) <= 40 and type(value) in (int, float)
                            and 0 <= value < 2**53 and math.isfinite(value) for key, value in provider.items())):
                # Preserve FastAPI's private-key filtering on the numeric timing
                # series, including when the live detail route encodes it directly.
                timing["provider"] = {k: v for k, v in provider.items() if not k.startswith("_sa")}
            record["algorithmLoop"]["stageTimingsMs"].append(timing)
            return record
        except GatewayOutcomeUnknown as exc:
            record["gatewayOutcomeUnknown"] = True
            record["stateReason"] = _gateway_error(record, exc)
            gateway_recovery.checkpoint(replay_store, record)
            raise HTTPException(409, record["stateReason"]) from None
        except EngineGatewayError as exc:
            reason = _gateway_error(record, exc)
            self._apply_collision_rejection(record)
            if record.get("gatewayExecution", {}).get("pending"):
                record["gatewayOutcomeUnknown"] = True
            else:
                if action in ("initialize", "start", "stop") and record["state"] in ("INITIALIZING", "READY", "RUNNING", "PAUSED"):
                    self._stop_lease_keepalive()
                    self._transition(record, "FAILED", str(exc))
                    _record_task_failure(record, action, exc)
                elif record["state"] == "FAILED" and record.get("failureReport"):
                    record["failureReport"]["recoveryError"] = record["gatewayError"]
                    _sync_task_failure(record)
            if exc.reason != "checkpoint_failed" and record.get("gatewayExecution"):
                gateway_recovery.checkpoint(replay_store, record)
            raise HTTPException(409, reason) from None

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
            state = record["gatewayExecution"]
            if state.get("recoveryOnly") and record["state"] not in RUN_TERMINAL:
                self._stop_lease_keepalive()
                reason = "执行已中断，对账后仅允许原持有者停止和释放"
                self._transition(record, "FAILED", reason)
                _record_task_failure(record, "reconcile", reason)
            loop = record.get("algorithmLoop")
            if result.get("action") == "advance" and loop and loop["state"] == "unknown":
                result["continuousSensorLoop"] = True
            record["gatewayOutcomeUnknown"] = False
            return await self._gateway_confirmed(record, result)
        except EngineGatewayError as exc:
            reason = _gateway_error(record, exc)
            state = record["gatewayExecution"]
            if isinstance(exc, GatewayRecoveryBlocked):
                # The business attempt has failed, but ownership and the original
                # write intent remain quarantined until independently verified.
                self._stop_lease_keepalive()
                state["recoveryOnly"] = True
                record["gatewayOutcomeUnknown"] = True
                if record["state"] not in RUN_TERMINAL:
                    self._transition(record, "FAILED", reason)
                    _record_task_failure(record, "reconcile", reason)
                elif record.get("failureReport"):
                    record["failureReport"].update(recoveryRequired=True, leaseReleased=False,
                        recoveryError=copy.deepcopy(record["gatewayError"]))
                    _sync_task_failure(record)
                gateway_recovery.checkpoint(replay_store, record)
            elif not state.get("pending") and not state.get("recoveryOnly"):
                self._apply_collision_rejection(record)
                record["gatewayOutcomeUnknown"] = False
                if record["state"] == "INITIALIZING":
                    self._transition(record, "FAILED", "gateway reconciliation confirmed rejection: " + str(exc))
                    _record_task_failure(record, "reconcile", reason)
            raise HTTPException(409, reason) from None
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
        if record.get("gatewayOutcomeUnknown"):
            raise HTTPException(409, "gateway_outcome_unknown: 原写入尚未核清，禁止释放，请先只读对账")
        if not leased and record.get("gatewayExecution", {}).get("released"):
            return record
        if record["state"] != "STOPPED" and leased.get("phase") not in ("LEASED", "STOPPED"):
            raise _run_illegal(record, "release world lease", "STOPPED or a confirmed uninitialized lease")
        try:
            result = await self._gateway_adapter().release(record)
            record["gatewayOutcomeUnknown"] = False
            return await self._gateway_confirmed(record, result)
        except GatewayOutcomeUnknown as exc:
            record["gatewayOutcomeUnknown"] = True
            raise HTTPException(409, _gateway_error(record, exc)) from None
        except EngineGatewayError as exc:
            raise HTTPException(409, _gateway_error(record, exc)) from None

    async def start_emergency_stop(self, record_id):
        record = self.run_record
        if record and record["id"] == record_id and record["state"] == "FAILED":
            # READY keepalive can observe expiry first. Retain its precise
            # rejection even when the subsequent start arrives after failure.
            failure = record.get("failureReport") or {}
            if (failure.get("gatewayError") or {}).get("code") == "lease_expired":
                raise HTTPException(409, failure["gatewayError"]["reason"])
        if not record or record["id"] != record_id or record["state"] != "READY":
            raise HTTPException(409, "需要已初始化并确认的当前工况")
        algorithm = record["executionBinding"]["algorithm"]["snapshot"]
        if (not emergency_stop.selected(algorithm) or not record.get("emergencyStopPreparation")
                or getattr(self, "_trial_admission", None) is not None):
            raise HTTPException(409, "未确认制动试验起点或已有启动请求")
        self._check_gateway_loop_start(record)
        self._trial_admission = asyncio.current_task()
        try:
            await self.gateway_action("start", record_id=record_id)
            self._check_gateway_loop_start(record)
            if self._gateway_archive is None or self._gateway_archive.truncated:
                raise HTTPException(409, "制动工况缺少完整的归档通道")
            limit = emergency_stop.PARAMS["maxSteps"]
            self._gateway_action_busy = True
            try:
                await self._gateway_adapter().admit_algorithm_loop(record, limit)
            finally:
                self._gateway_action_busy = False
            return self._start_gateway_loop(record, limit, "brakeLoop", "内置制动诊断控制器")
        except Exception as exc:
            if (self.run_record is record and not record.get("gatewayOutcomeUnknown")
                    and record["state"] == "RUNNING" and not self._active_gateway_loop()):
                await self.gateway_action("stop", record_id=record_id)
            if isinstance(exc, EngineGatewayError):
                raise HTTPException(409, str(exc)) from exc
            raise
        finally:
            self._trial_admission = None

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

    async def start_algorithm_loop(self, record_id, max_steps, archive_mode="strict"):
        if archive_mode not in ("strict", WAL_MODE):
            raise HTTPException(400, "archiveMode must be strict or realtime-wal")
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
        if (record.get("algorithmLoop") or {}).get("checkpointFailures"):
            raise HTTPException(409, "failed archive requires a confirmed stop")
        self._check_gateway_loop_start(record)
        self._gateway_action_busy = True
        try:
            record["algorithmLoopMaxSteps"] = await self._gateway_adapter().admit_algorithm_loop(record, max_steps)
            archive = self._gateway_archive
            if archive_mode == WAL_MODE and archive.mode is None:
                # Do not release admission on a cancelled HTTP request until
                # its exclusive file and worker are bound to the same Run.
                setup = asyncio.create_task(asyncio.to_thread(archive.bind_mode, archive_mode))
                try:
                    await asyncio.shield(setup)
                except asyncio.CancelledError:
                    await setup
                    # No batch was dispatched. Disable manual advances until a
                    # new explicit admission or a confirmed stop.
                    raise
            else:
                archive.bind_mode(archive_mode)
        except EngineGatewayError as exc:
            # Admission is read-only; a status failure did not send a command.
            raise HTTPException(409, str(exc)) from None
        except (OSError, ValueError, RuntimeError) as exc:
            logger.warning("CARLA recording mode admission failed for %s", record_id, exc_info=True)
            raise HTTPException(409, "recording mode locked or unavailable for this Run") from exc
        finally:
            self._gateway_action_busy = False
        return self._start_gateway_loop(record, max_steps, "algorithmLoop",
                                        "CARLA native sensor REST / version-bound control", archive_mode=archive_mode)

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
        if record.get("taskLinkError") or record.get("snapshotArchiveError"):
            raise HTTPException(409, "Run evidence binding failed; stop required")
        if self._active_gateway_loop() is not None:
            raise HTTPException(409, "one gateway loop is already active; nothing was queued")
        if local_versions.switching():
            raise HTTPException(409, "CARLA version switch in progress")
        if record.get("gatewayOutcomeUnknown") or self._gateway_action_busy:
            raise HTTPException(409, "a gateway result is unknown or an action is in flight")
        if not gateway_execution_enabled():
            self._guard_gateway_execution(record, "run a gateway loop")

    def _start_gateway_loop(self, record, max_steps, loop_name, source, *, archive_mode="strict"):
        self._check_gateway_loop_start(record)
        admitted_ns = perf_counter_ns() if loop_name == "algorithmLoop" else None
        loop = {"state": "running", "completedSteps": 0, "maxSteps": max_steps,
            "startedAt": _now(), "finishedAt": None, "totalWallMs": 0.0, "stepWallMs": [],
            "lastError": None, "source": source}
        if loop_name == "algorithmLoop":
            loop.update(stepP95Ms=None, simulationDurationSec=0., stageTimingsMs=[], checkpointFailures=0)
            loop["archiveMode"] = archive_mode
            if loop["archiveMode"] == WAL_MODE:
                loop.update(walStepWallMs=[], wal={**self._gateway_archive.wal.stats(), "published": False})
        elif loop_name == "brakeLoop":
            loop.update(timingSchemaVersion="1.0", stageTimingsMs=[], stopTimingsMs=None)
        record[loop_name] = loop
        self._gateway_loop_requested_action = None
        self._gateway_loop_task = asyncio.create_task(
            self._run_gateway_loop(record, loop_name, admitted_ns), name=f"carla-{loop_name}")
        return record

    async def _run_gateway_loop(self, record, loop_name, admitted_ns):
        loop = record[loop_name]
        external = loop_name == "algorithmLoop"
        initial_time = record["gatewayExecution"]["clock"]["simulationTime"]
        timed = external or loop_name == "brakeLoop"
        profile = checkpoint_timing.begin_batch() if timed else None
        began_ns = admitted_ns if admitted_ns is not None else perf_counter_ns()
        anchor_ns = began_ns
        action = "advance"
        before_frame = None
        try:
            # End stream ownership before pause, stop or read-only reconciliation.
            with continuous_advance_batch(record["gatewayExecution"]["lease"]["binding"]) if timed else nullcontext():
                for _ in range(loop["maxSteps"]):
                    if self.run_record is not record:
                        raise HTTPException(409, "Run ownership changed while the gateway loop was active")
                    if self._gateway_loop_requested_action:
                        break
                    # External steps span consecutive confirmations, including
                    # dispatch and bookkeeping. PID still times each action alone.
                    if not external:
                        anchor_ns = perf_counter_ns()
                    before_frame = record["gatewayExecution"]["clock"]["frame"]
                    await self.gateway_action("advance", {}, record_id=record["id"], continuous=external)
                    anchor_ns = self._record_gateway_loop_step(loop, record, anchor_ns, initial_time, external=external)
                    if loop_name == "brakeLoop":
                        point = record.get("brakeProgress") or {}
                        if point.get("phase") == "safe-stop" or not point or record.get("collisionStopRequired"):
                            loop["lastError"] = point.get("reason") or "制动工况保护停止"
                        elif point.get("phase") == "stopped":
                            break
                        elif loop["completedSteps"] >= loop["maxSteps"]:
                            loop["lastError"] = "达到步数上限，未确认停车"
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
                except (HTTPException, EngineGatewayError) as reconciliation_error:
                    loop["lastError"] += f"；对账未完成，请人工核对原网关。{reconciliation_error}"
                if not record.get("gatewayOutcomeUnknown"):
                    loop["state"] = {"STOPPED": "stopped", "PAUSED": "paused"}.get(record["state"], "reconciled-stop-required")
                    if (external and action == "advance" and before_frame is not None
                            and record["gatewayExecution"]["clock"]["frame"] == before_frame + 1):
                        self._record_gateway_loop_step(loop, record, anchor_ns, initial_time, external=True)
        finally:
            archive = self._gateway_archive
            if external and archive is not None and archive.wal is not None and loop["state"] != "paused":
                # An unknown receipt may still be reconciled into this WAL.
                # Keep its owner alive, but flush the known prefix now.
                try:
                    await asyncio.to_thread(archive.wal.drain)
                except (OSError, ValueError):
                    self._wal_failure(record, "CARLA WAL flush failed after interrupted batch")
                self._wal_progress(record, archive)
            loop["totalWallMs"] = _loop_wall_ms(perf_counter_ns() - began_ns,
                budget_steps=loop["completedSteps"] if timed else None)
            loop["finishedAt"] = _now()
            self._gateway_loop_requested_action = None
            checkpoint_timing.finish_batch(profile, record.get("runId"))

    @staticmethod
    def _record_gateway_loop_step(loop, record, anchor_ns, initial_time, *, external):
        confirmed_ns = perf_counter_ns()
        loop["completedSteps"] += 1
        intervals = loop["walStepWallMs"] if loop.get("archiveMode") == WAL_MODE else loop["stepWallMs"]
        timed = external or "timingSchemaVersion" in loop
        intervals.append(_loop_wall_ms(confirmed_ns - anchor_ns, budget_steps=1 if timed else None))
        if external:
            elapsed = sorted(intervals)
            loop["stepP95Ms"] = elapsed[math.ceil(len(elapsed) * .95) - 1]
            loop["simulationDurationSec"] = round(record["gatewayExecution"]["clock"]["simulationTime"] - initial_time, 9)
        return confirmed_ns

    async def _request_gateway_loop_action(self, action):
        task = self._active_gateway_loop()
        if task is None or task is asyncio.current_task():
            return False
        record = self.run_record
        if action == "stop" or self._gateway_loop_requested_action != "stop":
            self._gateway_loop_requested_action = action
        await asyncio.shield(task)
        states = {"STOPPED", "PAUSED"} if action == "pause" else {"STOPPED", "COMPLETED"}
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
            "ownerId": run_access.principal.get(),
            "creationRequestId": run_access.request_id.get(),
            "state": "CREATED", "stateReason": "run created",
            "scenarioId": binding["scenarioId"],
            "scenarioName": binding["scenarioName"],
            "versionId": binding["versionId"],
            "version": binding["version"],
            "snapshotId": binding["snapshotId"],
            "snapshotHash": binding["snapshotHash"],
            "engine": "carla-gateway",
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





    async def create_run(self, cfg: dict) -> dict:
        if local_versions.switching():
            raise HTTPException(409, "CARLA version switch in progress")
        if self._creating_run or self._gateway_action_busy:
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
        cfg = _task_run_config(cfg)
        try:
            target = execution_target(cfg.get("executionTarget"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if target != "carla-gateway":
            raise HTTPException(400, "executionTarget must be carla-gateway")
        if (self.run_record and self.run_record.get("executionTarget") == "carla-gateway"
                and (self.run_record.get("gatewayOutcomeUnknown") or self.run_record.get("gatewayExecution", {}).get("lease") is not None)):
            raise HTTPException(409, "the existing gateway lease/outcome must be reconciled and released before another Run")
        if self.run_record and self.run_record["state"] not in (*RUN_TERMINAL, "CREATED"):
            raise _run_illegal(
                self.run_record, "create a new run",
                "stop the current run first (STOPPED/COMPLETED/FAILED)")
        report = await self.execution_preflight(cfg)
        snapshot = report["binding"].pop("simulationSnapshot", None)
        expected = cfg.get("expectedSimulationSnapshotHash")
        if "mode" in cfg and expected is None:
            raise HTTPException(409, "expectedSimulationSnapshotHash is required for this task; run preflight first")
        if expected is not None and expected != (snapshot or {}).get("sha256"):
            raise HTTPException(409, "simulation snapshot changed since preflight")
        gate = next(row for row in report["checks"] if row["name"] == "simulation_snapshot")
        if not snapshot or ((cfg.get("mode") or simulation_snapshot.dynamics_required(snapshot))
                            and not gate["passed"]):
            raise HTTPException(409, f"simulation_snapshot: {gate['detail']}")
        binding = report["binding"]["scene"] or {
            "scenarioId": cfg.get("scenarioId"), "scenarioName": None,
            "versionId": cfg.get("versionId"), "version": None,
            "snapshotId": None, "snapshotHash": None, "snapshot": None}
        algorithm = report["binding"].get("algorithm") or {}
        run_cfg = {**snapshot["components"]["execution"]["value"]["requested"],
                   "dynamicsModel": "carla", "participants": None,
                   "executionTarget": target, "algorithmVersionId": algorithm.get("reference", cfg.get("algorithmVersionId"))}
        record = self._new_run_record(binding, run_cfg)
        report["binding"]["simulationSnapshotHash"] = snapshot["sha256"]
        record.update(executionBinding=copy.deepcopy(report["binding"]), executionReady=False,
                      simulationSnapshot=snapshot, taskId=cfg.get("taskId"))
        self.run_record = record
        self.run_id = None
        self.status = "idle"
        return self._apply_gateway_precheck(record, report)

    async def start_run(self, cfg: dict) -> dict:
        record = self.run_record
        if not record:
            raise HTTPException(409, "Create and initialize a CARLA gateway Run before starting.")
        for key in ("executionTarget", "algorithmVersionId", "scenarioId", "versionId"):
            if cfg.get(key) is not None and cfg[key] != record.get(key):
                raise HTTPException(409, f"{key} differs from the current Run binding")
        if cfg.get("dynamicsBinding") is not None or cfg.get("resourceVersions"):
            snapshot = record.get("simulationSnapshot") or {}
            try:
                declared = binding_from_config(cfg, required=False)
                bound = simulation_snapshot.dynamics_binding(snapshot) if snapshot else None
            except ValueError as exc:
                raise HTTPException(409, f"动力学绑定无效：{exc}") from None
            if declared != bound:
                raise HTTPException(409, "动力学绑定与已创建 Run 的冻结绑定不一致，禁止临时替换档案")
        return await self.gateway_action("start")

    async def stop_run(self) -> dict:
        if await self._request_gateway_loop_action("stop"):
            return self.run_record
        return await self.gateway_action("stop")

    async def pause_run(self) -> dict:
        if (self.run_record or {}).get("brakeLoop"):
            raise HTTPException(409, "连续制动测试仅支持提前停止")
        if await self._request_gateway_loop_action("pause"):
            return self.run_record
        return await self.gateway_action("pause")

    async def resume_run(self) -> dict:
        return await self.gateway_action("resume")

    async def step_once(self) -> dict:
        return await self.gateway_action("step")

    async def restart_run(self) -> dict:
        raise HTTPException(409, "Release the terminal Run and create a new CARLA gateway Run.")

    async def retry_run(self, run_id: str) -> dict:
        record = self.run_record
        if not record or record["id"] != run_id:
            raise HTTPException(404, f"run {run_id} not found")
        if record["state"] != "FAILED":
            raise _run_illegal(record, "retry a run", "FAILED")
        prior = record.get("gatewayExecution") or {}
        if (self._creating_run or self._gateway_action_busy or self._active_gateway_loop()
                or local_versions.switching() or record.get("gatewayOutcomeUnknown")
                or prior.get("pending") or prior.get("lease")):
            raise HTTPException(409, "必须先完成原运行对账与释放，禁止并发重试")
        self._creating_run = True
        try:
            report = await self.execution_preflight({"executionTarget": "carla-gateway"},
                                                   bound=record["executionBinding"])
            # Retry references the same immutable inputs, never the terminal
            # record's ID, pending writes, receipts or execution authority.
            fresh = self._new_run_record(record, record)
            for key in ("executionBinding", "simulationSnapshot", "taskId", "boundEnvironment",
                        "boundParticipants", "boundDynamicsParams", "participants"):
                fresh[key] = copy.deepcopy(record.get(key))
            self.run_record = self._apply_gateway_precheck(fresh, report)
            self.run_id, self.status = None, "idle"
            return self.run_record
        finally:
            self._creating_run = False


manager = EngineManager()


def _run_blocks_version_change():
    record = manager.run_record or {}
    return (record.get("state") not in (*RUN_TERMINAL, "CREATED", None)
            or manager._creating_run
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
                          body_eval_config: dict | None, frozen: dict | None = None) -> tuple[dict, list, list]:
    """Resolve (rule, required metric ids, config notes) for an evaluation.

    Precedence: explicit body ruleVersion > the owning task's
    evaluationConfig.ruleVersion > the latest rule. The task config's
    required list overrides the rule's required set (unknown ids are
    dropped and noted, never invented). An unknown rule version in an
    explicit request is a 400.
    """
    notes: list[str] = []
    task = _task_for_run(run_id)
    task_config = (frozen.get("config") if frozen else (task or {}).get("evaluationConfig")) or {}
    rule_version = body_rule_version or task_config.get("ruleVersion")
    if frozen and (body_rule_version is None or body_rule_version == frozen["rule"]["version"]):
        rule = frozen["rule"]
    elif rule_version is not None:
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


def _report_snapshot(sources: dict) -> dict | None:
    """Use only the Run's own evidence. Legacy records cannot acquire today's capabilities."""
    from .simulation_snapshot import verify_snapshot
    live, replay = sources.get("liveRecord") or {}, sources.get("replay") or {}
    verified = None
    for record, binding in ((live, live.get("executionBinding")), (replay, replay.get("recording"))):
        expected = (binding or {}).get("simulationSnapshotHash")
        if "simulationSnapshot" not in record and expected is None:
            continue
        try:
            current = verify_snapshot(record.get("simulationSnapshot"))
            if expected != current["sha256"] or (verified and current != verified):
                raise ValueError("inconsistent Run and replay evidence")
            verified = current
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(409, "invalid Run simulation snapshot or evidence binding") from exc
    return verified


async def _execute_evaluation(run_id: str, actor_id: str | None, request: EvaluateRequest | None = None) -> dict:
    """Gather sources, run the engine, persist the evaluation record."""
    sources = await _gather_evaluation_sources(run_id)
    task = _task_for_run(run_id)
    snapshot = _report_snapshot(sources)
    frozen = snapshot["components"]["evaluation"]["value"] if snapshot else None
    requested = request.ruleVersion if request else None
    if snapshot and not (frozen and frozen.get("rule") and frozen.get("metrics")):
        raise HTTPException(409, "missing frozen evaluation rule or metric definitions")
    rule, required, notes = _resolve_rule_for_run(
        run_id, requested, request.required if request else None,
        request.evaluationConfig if request else None, frozen)
    definitions = metric_latest
    evidence = None
    if frozen:
        same_rule = rule == frozen["rule"]
        if same_rule:
            definitions = frozen["metrics"]
        else:
            notes.append("显式重评采用另选规则及其当前指标版本，原 Run 证据保持不变")
        if any(key not in definitions for key in rule["metrics"]):
            raise HTTPException(409, "incomplete metric definitions for selected rule")
        override = request and (request.required is not None or (request.evaluationConfig or {}).get("required") is not None)
        evidence = {"simulationSnapshotHash": snapshot["sha256"],
                    "registry": copy.deepcopy(snapshot["capabilityRegistry"]),
                    "ruleSource": "frozen" if same_rule and not override else "explicit"}
    body = _evaluate_engine(definitions, dict(rule, required=required), sources)
    participant_plan = run_traffic.bound_traffic_plan(snapshot)
    if participant_plan and "trafficCoverage" not in body:
        body["trafficCoverage"] = run_traffic.unavailable_traffic_coverage(participant_plan)
        body["completeness"]["traffic"] = {"status": "missing", "detail": "缺少同场交通回放证据"}
    fault_plan = bound_fault_plan(snapshot)
    if fault_plan and "sensorFaultCoverage" not in body:
        body["sensorFaultCoverage"] = unavailable_fault_coverage(fault_plan)
        body["completeness"]["sensorFault"] = {"status": "missing", "detail": "缺少故障注入回放证据"}
    trial = emergency_stop.plan(snapshot)
    trial_report = None
    if trial:
        trial_report = await asyncio.to_thread(emergency_stop.report, sources.get("replay"))
        original_id = trial["baselineRunId"]
        if original_id:
            try:
                original = await asyncio.to_thread(replay_store.load, original_id)
                if (original["runId"] != original_id or original_id == run_id or
                        original["simulationSnapshot"]["components"]["task"]["value"]["projectId"] != task["projectId"]):
                    raise ValueError("基准任务不匹配")
                baseline = await asyncio.to_thread(emergency_stop.report, original)
                trial_report["comparison"] = emergency_stop.compare(trial_report, baseline)
            except (ValueError, TypeError, KeyError, OSError):
                trial_report["comparison"] = {"comparable": False, "baselineRunId": original_id,
                                              "reason": "缺少有效的同项目基准 Run"}
        notes.append("内置制动诊断工况，未提供独立实车参考，不能据此认定量产精度或外部 AI 通过。")
    dynamics = ((sources.get("replay") or {}).get("recording") or {}).get("dynamicsReceipts")
    if dynamics and dynamics["stop"]["driftDetected"]:
        notes.append("车辆动力学参数漂移，动力学证据不可用于标定或验收")
        body["verdict"] = "failed"
    if trial_report:
        trial_report["generalAssessment"] = emergency_stop.general_assessment(body)
    dynamics_report = None
    if snapshot:
        binding = simulation_snapshot.dynamics_binding(snapshot)
        rows = [{**row, "vehicleKey": row.get("vehicleKey", "ego")}
                for row in snapshot["components"]["resources"]["value"]] if binding else []
        dynamics_report = build_dynamics_report(
            binding, rows, {"ego": dynamics} if dynamics else {})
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
        "required": list(required),
        "capabilityEvidence": evidence,
        **({"emergencyStop": trial_report} if trial_report else {}),
        **({"dynamicsReceipts": copy.deepcopy(dynamics)} if dynamics else {}),
        **({"dynamicsReport": dynamics_report} if dynamics_report else {}),
        **({"bodyVelocityAngle": body["bodyVelocityAngle"]} if "bodyVelocityAngle" in body else {}),
        **({"trafficCoverage": body["trafficCoverage"]} if "trafficCoverage" in body else {}),
        **({"sensorFaultCoverage": body["sensorFaultCoverage"]} if "sensorFaultCoverage" in body else {}),
        "createdAt": now,
        "createdBy": actor_id or "system",
    }
    evaluations[record["id"]] = record
    _eval_persist("evaluations", evaluations, record["id"], None)
    replay = sources.get("replay")
    if snapshot and task and replay and replay.get("simulationSnapshot") and snapshot["mode"] == "single-ai":
        try:
            await asyncio.to_thread(run_repository.ingest_single, replay, task=task, evaluation=record)
        except (KeyError, TypeError, ValueError, OSError):
            logger.exception("Metric indexing failed for Run %s, retain original evaluation for backfill", run_id)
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
        await _execute_evaluation(run_id, "system")
    except Exception:  # noqa: BLE001 - auto-evaluation must never break a run
        logger.warning("P17: auto-evaluation failed for run %s", run_id,
                       exc_info=True)


async def _recover_carla_run_archives(previous=None):
    """Recover terminal publication and evaluation without contacting CARLA."""
    try:
        await asyncio.to_thread(recover_carla_archives, replay_store, previous)
        archives = await asyncio.to_thread(replay_store.list)
        for archive in archives:
            if (archive.get("recording") or {}).get("source") == "carla-gateway":
                await _auto_evaluate_run(archive)
    except (OSError, ValueError):
        logger.warning("Could not finish CARLA archive recovery", exc_info=True)


# ---------------------------------------------------------------------------
# Health / root
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/")
async def root():
    return ok({"service": "aw-hil-platform-api", "version": "0.1.0",
               "source": "carla-gateway", "docs": "/docs"})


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
        map_id = (body.map or {}).get("mapId") or "Town03"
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
        "map": inner.get("map") or {"mapId": "Town03"},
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

async def _engine_view():
    try:
        session = (await gateway_client.observe())["session"]
    except EngineGatewayError as exc:
        return False, {}, exc.reason
    return session["connected"], session["capabilities"], None


@app.get("/api/v1/engine/status")
async def engine_status(request: Request = None):
    record = manager.run_record
    connected, capabilities, reason = await _engine_view()
    if request is not None and not getattr(request.state, "run_actor", None):
        # The launcher's idle check must never confer access to a Run, including
        # one that starts during the gateway observation.
        if (record is not manager.run_record or manager._creating_run or manager._gateway_action_busy
                or manager._active_gateway_loop() or record is not None and not run_access.released_terminal(record)):
            raise HTTPException(409, "run_probe_busy: 管理端运行状态有变，禁止自动恢复车辆")
        record = {"state": record["state"]} if record else None
    execution = (record or {}).get("gatewayExecution") or {}
    return ok({"connected": connected, "adapter": "carla-gateway", "engine": "CARLAGateway",
               "status": record["state"].lower() if record else "idle", "capabilities": capabilities,
               "run": await manager.snapshot() if execution.get("clock") else None,
               "runRecord": record, "mapId": None, "source": "carla-gateway", "reason": reason})


@app.get("/api/v1/capability-registry")
async def capability_registry(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return ok(registry_snapshot())


@app.get("/api/v1/dynamics/capability-matrix")
async def dynamics_capability_matrix(response: Response):
    """CARLA 1.0 / 0.9.16 parameter capability matrix (single source of truth)."""
    response.headers["Cache-Control"] = "no-store"
    return ok(capability_matrix())


def _dynamics_report_for_run(run_id: str) -> dict | None:
    """Multi-parameter dynamics report from the Run's own frozen evidence."""
    task = _task_for_run(run_id)
    if is_fleet(task):
        try:
            record = fleet_runs.load(task, run_id)
        except HTTPException:
            return None
        report = record.get("report") or {}
        if report.get("dynamicsReport"):
            return report["dynamicsReport"]
        snap = record["simulationSnapshot"]
        return build_dynamics_report(snap.get("dynamicsBinding"),
                                     snap.get("dynamicsResources"), {})
    try:
        replay = replay_store.load(run_id)
    except (FileNotFoundError, ValueError):
        replay = None
    if replay and replay.get("simulationSnapshot"):
        snap = replay["simulationSnapshot"]
        binding = simulation_snapshot.dynamics_binding(snap)
        rows = snap["components"]["resources"]["value"]
        rows = [{**row, "vehicleKey": row.get("vehicleKey", "ego")} for row in rows] if binding else []
        receipts = (replay.get("recording") or {}).get("dynamicsReceipts") or {}
        return build_dynamics_report(binding, rows, {"ego": receipts} if receipts else {})
    evaluation = next((e for e in evaluations.values() if e.get("runId") == run_id), None)
    if evaluation and evaluation.get("dynamicsReport"):
        return evaluation["dynamicsReport"]
    return None


@app.get("/api/v1/dynamics/report/{run_id}")
async def dynamics_report(run_id: str):
    report = _dynamics_report_for_run(run_id)
    if report is None:
        raise HTTPException(404, f"Run {run_id} 无动力学报告证据")
    return ok({"runId": run_id, "dynamicsReport": report})


@app.get("/api/v1/engine/capabilities")
async def engine_capabilities():
    connected, capabilities, reason = await _engine_view()
    return ok({"adapter": "carla-gateway", "connected": connected, "capabilities": capabilities,
               "transportEnabled": gateway_execution_enabled(), "reason": reason})


@app.post("/api/v1/engine/connect")
async def engine_connect(body: EngineConnect):
    """Observe the configured gateway. The platform never opens a native CARLA client."""
    if body.adapter not in ("carla-gateway", "carla"):
        raise HTTPException(410, "This adapter has been retired. Use carla-gateway.")
    if body.host is not None or body.port is not None or body.mapId is not None:
        raise HTTPException(400, "Host, port and map are managed by the CARLA gateway.")
    connected, capabilities, reason = await _engine_view()
    return ok({"connected": connected, "adapter": "carla-gateway", "engine": "CARLAGateway",
               "capabilities": capabilities, "reason": reason})


@app.post("/api/v1/engine/disconnect")
async def engine_disconnect():
    raise HTTPException(410, "Engine connection is managed by the CARLA gateway.")


@app.get("/api/v1/engine/maps")
async def list_maps():
    return ok({"maps": MAPS})


@app.post("/api/v1/engine/maps/load")
async def load_map(body: MapLoad):
    raise HTTPException(410, "Map loading is managed by the CARLA gateway.")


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
    actor = _require_perm(request, "write")
    task = test_tasks.get(body.taskId)
    if is_fleet(task):
        if set(await request.json()) != {"taskId", "expectedSimulationSnapshotHash"}:
            raise HTTPException(409, "不得临时覆盖四车任务参数")
        if (projects.get(task["projectId"]) or {}).get("status") in (None, "archived"):
            raise HTTPException(409, "项目不可用")
        result = await fleet_runs.create(task, body.expectedSimulationSnapshotHash, _mgmt_persist)
        _audit(actor, "bind", "fleet-run", result["id"], body.taskId)
        return ok(result)
    record = await manager.create_run(body.model_dump(exclude_unset=body.taskId is not None))
    return ok(record)


async def run_detail(run_id: str):
    """P13: Run detail with binding, state history and precheck result."""
    task = _task_for_run(run_id)
    if is_fleet(task):
        return ok(fleet_runs.view(await fleet_runs.refresh(task, run_id)))
    record = manager.run_record
    if not record or record["id"] != run_id:
        raise HTTPException(404, f"run {run_id} not found")
    archive = manager._gateway_archive
    if archive is not None and archive.wal is not None:
        manager._wal_progress(record, archive)
    return ok(record)


@app.get("/api/v1/engine/run/{run_id}", name="run_detail")
async def run_detail_http(run_id: str):
    """P13: Run detail with binding, state history and precheck result."""
    envelope = await run_detail(run_id)
    record = envelope["data"]
    loop_name = "brakeLoop" if record.get("brakeLoop") else "algorithmLoop"
    loop = record.get(loop_name)
    if not loop or not loop.get("stageTimingsMs"):
        return envelope
    # Polling shares the loop that resumes the durable checkpoint worker.
    # Only the server-built, validated timing series are JSON-ready. Leave
    # all binding, scenario, receipt and user fields to FastAPI's encoder.
    series = {key: loop[key] for key in ("stepWallMs", "stageTimingsMs", "walStepWallMs") if key in loop}
    stripped = {**loop, **{key: [] for key in series}}
    encoded = jsonable_encoder({**envelope, "data": {**record, loop_name: stripped}})
    encoded["data"][loop_name].update(series)
    return JSONResponse(encoded)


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


@app.post("/api/v1/engine/run/{run_id}/emergency-stop")
async def run_emergency_stop(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    if body:
        raise HTTPException(400, "工况只使用已冻结的控制策略")
    return ok(await asyncio.shield(manager.start_emergency_stop(run_id)))


@app.post("/api/v1/engine/run/{run_id}/abort-stop-test")
async def abort_stop_test(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    record = manager.run_record
    if body or not record or record["id"] != run_id or not emergency_stop.plan(record.get("simulationSnapshot")):
        raise HTTPException(409, "制动试验已变化，请重新核对")
    if await manager._request_gateway_loop_action("stop"):
        return ok(record)
    return ok(await manager.gateway_action("stop", record_id=run_id))


@app.post("/api/v1/engine/run/{run_id}/baseline-loop")
async def run_gateway_baseline_loop(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    if set(body) != {"maxSteps"}:
        raise HTTPException(400, "baseline loop body requires exactly maxSteps")
    return ok(await manager.start_baseline_loop(run_id, body["maxSteps"]))


@app.post("/api/v1/engine/run/{run_id}/algorithm-loop")
async def run_gateway_algorithm_loop(request: Request, run_id: str, body: dict):
    _require_perm(request, "write")
    if set(body) not in ({"maxSteps"}, {"maxSteps", "archiveMode"}):
        raise HTTPException(400, "algorithm loop requires maxSteps and optional archiveMode")
    return ok(await manager.start_algorithm_loop(run_id, body["maxSteps"], body.get("archiveMode", "strict")))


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
    raise HTTPException(410, "Participant scripts are managed by the CARLA gateway.")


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
        "dynamicsModel": body.dynamicsModel or "carla",
        "mode": body.mode, "dynamicsBinding": body.dynamicsBinding,
        "resourceVersions": body.resourceVersions,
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
    summary = replay_summary(record)
    if "simulationSnapshot" in record:
        summary["simulationSnapshot"] = record["simulationSnapshot"]
    if not total and fromFrame == 0 and (record.get("recording") or {}).get("source") == "carla-gateway":
        return ok({**summary, "events": record.get("events") or [], "gaps": record.get("gaps") or [],
                   "frames": [], "bodyVelocityAngles": [], "fromFrame": 0, "toFrame": -1, "totalFrames": 0})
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
    page = frames[fromFrame:end + 1]
    if (record.get("recording") or {}).get("source") == "carla-gateway":
        summary["bodyVelocityAngles"] = replay_velocity_angles(record, page)
    return ok({**summary,
               "sampleRateHz": record.get("sampleRateHz"),
               "events": record.get("events") or [],
               "gaps": record.get("gaps") or [],
               "frames": page,
               "fromFrame": fromFrame, "toFrame": end, "totalFrames": total})


@app.delete("/api/v1/replays/{run_id}")
async def delete_replay(run_id: str):
    """删除一条回放归档（只删记录文件，不动场景与 Run 记录）。"""
    try:
        data_plane.require_local_writer("replay delete")
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
    if not replay_store.delete(run_id):
        raise HTTPException(404, f"replay record not found: {run_id}")
    return ok({"deleted": run_id})


@app.put("/api/v1/engine/environment")
async def set_environment(request: Request):
    raise HTTPException(410, "Environment controls are managed by the CARLA gateway.")


@app.put("/api/v1/engine/vehicle/control")
async def set_vehicle_control(body: VehicleControl):
    raise HTTPException(410, "Vehicle controls are managed by the CARLA gateway.")


# ---------------------------------------------------------------------------
# Management business (P16, spec §8 / §11)
# ---------------------------------------------------------------------------

async def _submit_test_task(task: dict) -> dict:
    """Bind the task before allowing the existing explicit gateway Run flow."""
    if is_fleet(task):
        raise HTTPException(409, "请从算法与云控显式操作四车 Run，禁止隐式重发")
    record = manager.run_record
    if not record or record.get("taskId") != task["id"] or record["state"] != "READY":
        if "mode" in (task.get("executionConfig") or {}):
            raise HTTPException(409, "请先在仿真工作台预检并显式初始化本任务的 Run")
        record = await manager.create_run({"taskId": task["id"]})
    if record["state"] != "READY":
        checks = record.get("precheck") or {}
        failed = [check["name"] for check in checks.get("checks", []) if not check["passed"]]
        detail = "; ".join(failed) or record["state"]
        raise HTTPException(400, f"CARLA Run requires explicit initialization ({detail}).")
    record = await manager.start_run({"versionId": task["scenarioVersionId"],
                                      "algorithmVersionId": task.get("algorithmVersionId")})
    if record.get("taskLinkError") or record.get("snapshotArchiveError"):
        raise HTTPException(409, record.get("taskLinkError") or record["snapshotArchiveError"])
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
    connected, _, reason = await _engine_view()
    derived = [_task_derived_status(t) for t in test_tasks.values()]
    return ok({
        "node": _node_info(),
        "engine": {"adapter": "carla-gateway", "status": manager.status,
                   "connected": connected, "reason": reason,
                   "runState": manager.run_record["state"]
                   if manager.run_record else None},
        "queue": {"submittedTestTasks": sum(1 for s in derived if s == "submitted"),
                  "runningTestTasks": sum(1 for s in derived
                                          if s in ("running", "paused")),
                  "totalTestTasks": len(test_tasks),
                  "legacyTasks": 0},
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
    if inner.get("name") is not None and not isinstance(inner["name"], str):
        return err(400, "invalid import: name must be a string")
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
    if body.config is not None:
        issues = _validate_resource_config(rec["type"], body.config)
        if issues:
            return err(400, "; ".join(issues))
        if rec["type"] == "vehicle":
            try:
                if "nativePhysics" in rec["config"] or "nativePhysics" in body.config:
                    if rec["version"] != body.expectedVersion:
                        raise ValueError("expectedVersion must match the current native mass revision")
                    if (rec["config"].get("nativePhysics", {}).get("blueprintId") !=
                            body.config.get("nativePhysics", {}).get("blueprintId")):
                        raise ValueError("create a separate resource to change the native mass blueprint or model type")
                vehicle_physics.check_profile_update(rec["config"], body.config, rec["version"], body.expectedVersion)
            except ValueError as exc:
                return err(409, str(exc), status=409)
    previous = copy.deepcopy(rec)
    if body.name is not None:
        rec["name"] = body.name.strip() or rec["name"]
    if body.config is not None:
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
        validate_algorithm_process_registration(registration)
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
        validate_algorithm_process_registration(candidate)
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


@app.post("/api/v1/test-plans/{plan_id}/generate-tasks")
async def generate_tasks_from_plan(request: Request, plan_id: str, body: dict):
    """Generate one task per plan case, inheriting the dynamics binding.

    Inheritance order: generation-request executionConfig (template) <
    case executionConfig < case-level dynamicsBinding/resourceVersions.
    Formal generated tasks without an inherited binding are rejected
    before any task is created; a later failure rolls back created tasks.
    """
    actor = _require_perm(request, "write")
    plan = test_plans.get(plan_id)
    if not plan:
        raise HTTPException(404, f"test plan {plan_id} not found")
    if plan.get("status") == "archived":
        return err(400, "测试计划已归档，不能生成任务")
    if set(body) - {"algorithmVersionId", "executionConfig", "evaluationConfig", "namePrefix"}:
        return err(400, "生成参数只支持 algorithmVersionId、executionConfig、evaluationConfig、namePrefix")
    cases = plan.get("cases") or []
    if not cases:
        return err(400, "测试计划没有用例，不能生成任务")
    template = body.get("executionConfig") or {}
    if not isinstance(template, dict):
        return err(400, "executionConfig: must be an object")
    bodies = []
    for i, case in enumerate(cases):
        if not isinstance(case, dict) or not isinstance(case.get("executionConfig") or {}, dict):
            return err(400, f"cases[{i}].executionConfig: must be an object")
        cfg = _overlay_execution_config(copy.deepcopy(template), case.get("executionConfig") or {})
        _overlay_execution_config(
            cfg, {key: case[key] for key in ("dynamicsBinding", "resourceVersions") if key in case})
        if _has_cloud_markers(cfg):
            return err(400, f"cases[{i}]: 计划生成暂不支持四车云控任务，请在云控入口逐车绑定动力学档案创建")
        try:
            binding = binding_from_config(cfg)
            if binding is not None:
                freeze_binding_resources(binding, resources)
        except ValueError as exc:
            return err(400, f"cases[{i}].dynamicsBinding: {exc}")
        name = case.get("name") or f"{plan.get('name') or '测试计划'}-用例{i + 1}"
        if body.get("namePrefix"):
            name = f"{body['namePrefix']}{name}"
        bodies.append(TestTaskCreate(
            projectId=plan["projectId"], name=name,
            scenarioVersionId=case.get("scenarioVersionId"),
            algorithmVersionId=case.get("algorithmVersionId") or body.get("algorithmVersionId"),
            testPlanId=plan_id, executionConfig=cfg,
            evaluationConfig=case.get("evaluationConfig") or body.get("evaluationConfig")))
    created = []
    for i, task_body in enumerate(bodies):
        result = await _create_test_task_record(actor, task_body)
        if isinstance(result, JSONResponse):
            for rec in created:  # roll back: generation is all-or-nothing
                test_tasks.pop(rec["id"], None)
                management_store.delete("test-tasks", rec["id"])
            detail = json.loads(result.body)["message"]
            return err(400, f"cases[{i}]: {detail}")
        created.append(result)
    _audit(actor, "generate", "test-plan", plan_id, f"{len(created)} task(s)")
    return ok({"testPlanId": plan_id, "count": len(created),
               "tasks": [_task_view(rec) for rec in created]})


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
    result = await _create_test_task_record(actor, body)
    return result if isinstance(result, JSONResponse) else ok(_task_view(result))


async def _create_test_task_record(actor, body: TestTaskCreate):
    """Create one task (single or fleet); returns the record or an err response."""
    if not body.projectId or body.projectId not in projects:
        return err(400, f"projectId: project {body.projectId} not found")
    if projects[body.projectId].get("status") == "archived":
        return err(400, "projectId: project is archived")
    if not body.scenarioVersionId:
        return err(400, "scenarioVersionId: required")
    cfg = body.executionConfig or {}
    if _has_cloud_markers(cfg):
        if cfg.get("mode") != "multi-vut" or "cloudControl" not in cfg or "bsm" not in cfg:
            return err(400, "四车云控任务须同时声明 mode=multi-vut、cloudControl 与 bsm，"
                            "并按 V1-V4 逐车绑定动力学档案；请在云控入口创建")
        if body.algorithmVersionId or body.testPlanId or body.evaluationConfig:
            return err(400, "四车任务使用固定协同策略和核验规则，不可混用单车算法或计划")
        try:
            binding = binding_from_config(cfg)
            blueprints = dict(zip(("V1", "V2", "V3", "V4"),
                                  (cfg.get("cloudControl") or {}).get("blueprints") or []))
            dynamics = {"binding": binding,
                        "resources": freeze_binding_resources(binding, resources, blueprints)}
        except ValueError as exc:
            return err(400, f"executionConfig.dynamicsBinding: {exc}")
        # Store the expanded per-vehicle form (uniform is expanded at freeze).
        cfg = {**copy.deepcopy(cfg), "dynamicsBinding": binding}
        now = _now()
        rec = {"id": str(uuid.uuid4()), "name": (body.name or "").strip() or "四车协同调度",
               "projectId": body.projectId, "scenarioVersionId": body.scenarioVersionId,
               "algorithmVersionId": None, "testPlanId": None, "executionConfig": cfg,
               "evaluationConfig": {"id": "aw-hil.fleet-evaluation/1"},
               "status": "draft", "runIds": [], "createdAt": now, "updatedAt": now}
        rec["frozenInputs"] = {"fleetSnapshot": await fleet_runs.freeze(rec, dynamics)}
        rec["frozenInputsHash"] = content_hash(rec["frozenInputs"])
        if projects.get(body.projectId, {}).get("status") in (None, "archived"):
            return err(409, "项目状态已变化", status=409)
        test_tasks[rec["id"]] = rec
        _mgmt_persist("test-tasks", rec["id"], None)
        _audit(actor, "create", "test-task", rec["id"], rec["name"])
        return rec
    result = _build_single_test_task_record(body)
    if isinstance(result, JSONResponse):
        return result
    test_tasks[result["id"]] = result
    _mgmt_persist("test-tasks", result["id"], None)
    _audit(actor, "create", "test-task", result["id"], result["name"])
    return result


def _build_single_test_task_record(body, existing=None):
    """Validate + freeze one single-vehicle task record (create or draft edit).

    Shared by POST and PUT so an edited draft is held to exactly the create
    contract: formal configs must bind dynamics profiles (Chinese error),
    scenario/algorithm/plan/dynamics versions must still resolve, and the
    frozen inputs are rebuilt from the new configuration. ``existing``
    preserves id/createdAt/runIds for an edit; nothing is stored here.
    """
    if not body.projectId or body.projectId not in projects:
        return err(400, f"projectId: project {body.projectId} not found")
    if projects[body.projectId].get("status") == "archived":
        return err(400, "projectId: project is archived")
    if not body.scenarioVersionId:
        return err(400, "scenarioVersionId: required")
    try:
        _, scene_version = _resolve_scenario_version(body.scenarioVersionId)
    except HTTPException:
        return err(400, f"scenarioVersionId: version {body.scenarioVersionId} not found")
    algorithm, algorithm_ref, algorithm_hash = None, body.algorithmVersionId or None, None
    if body.algorithmVersionId:
        try:
            algorithm, version = _resolve_algorithm_version(body.algorithmVersionId)
            algorithm_ref = f"{algorithm['id']}@v{version}"
            algorithm_hash = algorithm_binding(algorithm)["snapshotHash"]
        except HTTPException as exc:
            return err(400, f"algorithmVersionId: {exc.detail}")
        except (ValueError, TypeError) as exc:
            return err(400, f"algorithmVersionId: {exc}")
    if body.testPlanId and body.testPlanId not in test_plans:
        return err(400, f"testPlanId: test plan {body.testPlanId} not found")
    exec_cfg = copy.deepcopy(body.executionConfig or {})
    issues = _validate_execution_config(exec_cfg)
    try:
        emergency_stop.validate_task(exec_cfg, algorithm if algorithm_ref else None, scene_version.get("snapshot") or {})
        if "brakeTest" in exec_cfg:
            original = exec_cfg["brakeTest"]["baselineRunId"]
            if original:
                base_task = _task_for_run(original)
                if (not base_task or base_task["projectId"] != body.projectId
                        or not (base_task.get("executionConfig") or {}).get("brakeTest")
                        or not _task_replay_result(base_task, original)):
                    raise ValueError("复测需要同项目已归档的基准制动 Run")
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        issues.append(str(exc))
    if issues:
        return err(400, "; ".join(issues))
    if "trafficPlan" in exec_cfg:
        scene = scene_version.get("snapshot") or {}
        if (not algorithm_ref or not is_native(scene) or not scene["map"].get("opendriveSha256")):
            return err(400, "executionConfig.trafficPlan: 需原生场景、地图摘要及算法版本")
    if "faults" in exec_cfg:
        if not algorithm_ref or not is_sensor_rest(algorithm):
            return err(400, "executionConfig.faults: 需要绑定原生传感器 REST 算法")
        try:
            validate_fault_plan(exec_cfg["faults"], algorithm["params"]["sensors"])
        except (ValueError, KeyError, TypeError) as exc:
            return err(400, f"executionConfig.faults: {exc}")
    if body.evaluationConfig is not None and not isinstance(body.evaluationConfig, dict):
        return err(400, "evaluationConfig: must be an object")
    # Canonicalize the binding into the stored config (legacy
    # resourceVersions-only declarations gain the unified shape).
    binding = binding_from_config(exec_cfg, required=False)
    if binding is not None:
        exec_cfg["dynamicsBinding"] = binding
    now = _now()
    rec = copy.deepcopy(existing) if existing else {}
    rec.update({"id": existing["id"] if existing else str(uuid.uuid4()),
                "projectId": body.projectId,
                "name": (body.name or "").strip() or "Untitled Test Task",
                "scenarioVersionId": body.scenarioVersionId,
                "algorithmVersionId": algorithm_ref,
                "testPlanId": body.testPlanId or None,
                "executionConfig": exec_cfg,
                "evaluationConfig": copy.deepcopy(body.evaluationConfig or {}),
                "status": "draft",
                "runIds": list(existing.get("runIds") or []) if existing else [],
                "createdAt": existing.get("createdAt") or now if existing else now,
                "updatedAt": now})
    if existing and not rec["runIds"]:
        rec.pop("runSnapshotHashes", None)
    try:
        rec["frozenInputs"] = _freeze_task_inputs(rec)
        rec["frozenInputs"].update(sceneHash=content_hash(scene_version["snapshot"]), algorithmHash=algorithm_hash)
        rec["frozenInputsHash"] = content_hash(rec["frozenInputs"])
    except (ValueError, TypeError, KeyError) as exc:
        return err(400, f"任务配置无效：{exc}")
    return rec


@app.put("/api/v1/test-tasks/{task_id}")
async def update_test_task(request: Request, task_id: str, body: TestTaskUpdate):
    """Edit a draft task (full replacement, same shape as create).

    Only a draft that has never run may change: once submitted, the frozen
    binding is history. Formal configs must (re)bind dynamics profiles —
    this is also how a historical formal-unbound draft is repaired.
    Four-VUT cloud tasks are not edited here; recreate them in the cloud
    entrance so V1-V4 bindings and the fleet snapshot stay consistent.
    """
    actor = _require_perm(request, "write")
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"测试任务不存在：{task_id}")
    if body.expectedUpdatedAt is not None and body.expectedUpdatedAt != task.get("updatedAt"):
        return err(409, "任务已被其他操作更新（版本冲突），请刷新后核对再编辑", status=409)
    status = _task_derived_status(task)
    if (task.get("status") != "draft" or status != "draft"
            or task.get("runIds") or task.get("runSnapshotHashes")):
        return err(409, f"仅草稿且未运行的任务可编辑；已提交/运行/已产生 Run 的任务"
                        f"绑定已冻结，请另建任务（当前状态：{status}）", status=409)
    if (is_fleet(task) or _has_cloud_markers(task.get("executionConfig"))
            or _has_cloud_markers(body.executionConfig)):
        return err(409, "四车云控任务不在任务页编辑：逐车动力学绑定与冻结快照须一致，"
                        "请在云控入口重新创建任务", status=409)
    result = _build_single_test_task_record(body, existing=task)
    if isinstance(result, JSONResponse):
        return result
    previous = copy.deepcopy(task)
    test_tasks[task_id] = result
    _mgmt_persist("test-tasks", task_id, previous)
    _audit(actor, "update", "test-task", task_id, result["name"])
    return ok(_task_view(result))


@app.get("/api/v1/test-tasks/{task_id}")
async def get_test_task(task_id: str):
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    return ok(_task_view(task))


@app.get("/api/v1/test-tasks/{task_id}/preflight")
async def test_task_execution_preflight(task_id: str):
    if is_fleet(test_tasks.get(task_id)):
        return ok(await fleet_runs.preflight(test_tasks[task_id]))
    return ok(await manager.execution_preflight({"taskId": task_id}))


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
    record = await _submit_test_task(task)
    _audit(actor, "submit", "test-task", task_id,
           f"run {record.get('runId')}")
    return ok(_task_view(task))


@app.post("/api/v1/test-tasks/{task_id}/cancel")
async def cancel_test_task(request: Request, task_id: str):
    actor = _require_perm(request, "write")
    task = test_tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"test task {task_id} not found")
    if is_fleet(task):
        raise HTTPException(409, "请在云控页停止四车 Run 并核对恢复回执")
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
    record = await _submit_test_task(task)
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
    record = await _execute_evaluation(run_id, actor.get("id"), body)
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


def _task_evaluation_verdict(per_run: list[dict]) -> str:
    """Summarize a task from every bound Run, never only evaluated ones.

    A task may pass only when it has Runs and every Run passed. Any
    failed Run fails the task. A Run that is unevaluated or has
    insufficient evidence (``incomplete``) keeps the task incomplete;
    when nothing has been evaluated yet the task stays
    ``not_evaluated``.
    """
    if not per_run:
        return "not_evaluated"
    verdicts = [p["verdict"] for p in per_run]
    if any(v == "failed" for v in verdicts):
        return "failed"
    if all(v == "not_evaluated" for v in verdicts):
        return "not_evaluated"
    if any(v in ("not_evaluated", "incomplete") for v in verdicts):
        return "incomplete"
    return "passed"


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
            **({"brakeStatus": latest["emergencyStop"]["status"]}
               if latest and (latest.get("emergencyStop") or {}).get("runId") == run_id else {}),
            "verdict": latest.get("verdict") if latest else "not_evaluated",
            "counts": latest.get("counts") if latest else None,
            "ruleVersion": latest.get("ruleVersion") if latest else None,
            "createdAt": latest.get("createdAt") if latest else None,
        })
    evaluated = [p for p in per_run if p["verdict"] != "not_evaluated"]
    verdict = _task_evaluation_verdict(per_run)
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

@app.get("/api/v1/data-center/data-plane")
async def data_center_data_plane():
    """阶段4：C1/L1 数据面只读聚合状态；未配置/分区时降级，不影响管理面。"""
    return ok({"services": await asyncio.to_thread(data_plane.status),
               "productionAccepted": False})


@app.get("/api/v1/data-center/data-plane/runs/{run_id}/raw-manifest")
async def data_center_data_plane_manifest(run_id: str):
    """阶段4：已封存原始清单只读查询（replay→archive→ingest）；无任一层持有 → 404。"""
    try:
        result = await asyncio.to_thread(data_plane.run_manifest, run_id)
    except ValueError:
        raise HTTPException(400, f"invalid run id: {run_id}")
    if result is None:
        raise HTTPException(404, f"sealed manifest not found: {run_id}")
    if result["source"] is None:
        raise HTTPException(503, "data plane unavailable")
    return ok(result)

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
    try:
        data_plane.require_local_writer("archive create")
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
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
    try:
        data_plane.require_local_writer("archive delete")
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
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
    try:
        data_plane.require_local_writer("data-center cleanup")
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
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
# Native CARLA precision endpoints

@app.get("/api/v1/precision/sensors/config")
async def get_sensor_config():
    raise HTTPException(410, "synthetic Demo sensor configuration was removed; use the native CARLA sensor profile")


@app.post("/api/v1/precision/sensors/config")
async def set_sensor_config(body: dict):
    raise HTTPException(410, "synthetic Demo sensor configuration was removed; use the native CARLA sensor profile")


@app.post("/api/v1/precision/sensors/scan")
async def sensor_scan(body: dict | None = None):
    raise HTTPException(410, "synthetic Demo sensor scans were removed; use native sensor frames or a Run archive")


@app.get("/api/v1/precision/determinism")
async def determinism():
    raise HTTPException(410, "synthetic Demo determinism runs were removed; use a native CARLA Run")


@app.get("/api/v1/precision/bsm")
async def bsm_list(limit: int = Query(1000)):
    raise HTTPException(410, "synthetic Demo BSM records were removed; use native Run telemetry")


@app.get("/api/v1/precision/bsm/export")
async def bsm_export(fmt: str = Query("json", alias="format")):
    raise HTTPException(410, "synthetic Demo BSM records were removed; use native Run telemetry")


def _native_precision_report(source, *, observation, clock=None, run_id=None, archive_coverage=None):
    clock = clock or {}
    return ok({
        "source": source,
        "status": "incomplete",
        "measurementStatus": "not_measured",
        "generatedAt": _now(),
        "runId": run_id,
        "frameId": clock.get("frame"),
        "simulationTime": clock.get("simulationTime"),
        "observation": observation,
        "sensors": {
            "archiveCoverage": archive_coverage,
            "errorStats": None,
            "thresholdsProposed": None,
            "withinProposedThresholds": None,
        },
        "timing": None,
        "limitations": ["Calibrated CARLA sensor RMSE requires same-frame measurements and calibrated reference geometry."],
    })


async def _observe_gateway_precision():
    try:
        session = (await gateway_client.observe())["session"]
    except EngineGatewayError as exc:
        return _native_precision_report("carla-gateway", observation={
            "status": "unavailable", "reason": exc.reason,
        })
    clock = session["clock"]
    fresh = all(clock[key] is not None for key in ("frame", "simulationTime", "ageMs")) and clock["ageMs"] <= 1500
    status = "unavailable" if not session["connected"] else "live" if fresh else "stale"
    return _native_precision_report("carla-gateway", clock=clock if status == "live" else None,
        observation={"status": status, "scope": "live_session", "gatewayId": session["gatewayId"],
                     "source": session["source"], "clock": clock, "sensors": session["sensors"]})


@app.get("/api/v1/precision/report")
async def precision_report(source: Literal["carla-gateway"] | None = None):
    async with manager.lock:
        record = manager.run_record or {}
        if record.get("executionTarget") == "carla-gateway":
            execution = record.get("gatewayExecution") or {}
            clock = execution.get("clock")
            status = "unknown" if record.get("gatewayOutcomeUnknown") is True else "confirmed" if clock else "unavailable"
            return _native_precision_report("carla-gateway", run_id=record.get("runId"),
                observation={"status": status, "scope": "run_receipt", "clock": clock},
                clock=clock if status == "confirmed" else None, archive_coverage=raw_sensor_coverage(record))
    return await _observe_gateway_precision()


# ---------------------------------------------------------------------------
# WebSocket: run state stream
# ---------------------------------------------------------------------------

@app.websocket("/ws/v1/run/{run_id}")
async def ws_run(ws: WebSocket, run_id: str):
    await ws.accept()
    await ws.send_json({"type": "error", "message": "Read native Run state through the CARLA execution API."})
    await ws.close(code=4409)
