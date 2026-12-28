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
from modules.algorithm_center.api.router import build_algorithm_router
from modules.algorithm_center.application.catalog import AlgorithmCatalog, CompatibilityRecords
from modules.algorithm_center.infrastructure.json_store import JsonAlgorithmRepository
from .auth_sessions import (PlatformSessionMiddleware, create_auth_router,
                            principal_from_request, resolve_session_token)
from .scene_identity import create_scene_identity_router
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
    RequirementCreate, RequirementUpdate, DefectCreate, DefectUpdate,
    AcceptanceCreate, ScenarioUpdate, TestPlanCreate, TestPlanUpdate,
    TestTaskCreate, TestTaskUpdate, UserCreate, UserUpdate, VehicleControl,
)
from .scene_models import (
    CLOCK_TIME_RE, LIGHTINGS, ROAD_STATES,
    SceneSnapshot, ScenarioVersionRecord, ValidationIssue, _unknown_keys,
    default_snapshot, validate_snapshot,
)
from .native_scene_models import is_native, parse_scene_snapshot, validate_scene_snapshot
from .authoring_access import (is_authored, require_authoring_match, check_authoring_fields,
                               authoring_fields, require_explicit_author)
from .storage import JsonFileScenarioStorage
from .standard_scene_files import create_standard_scene_router
from .actor_assets import ActorAssetRegistry, AssetError, create_actor_asset_router, ASSET_RESOURCE_TYPE
from .actor_asset_files import ActorAssetFileStore
from .actor_asset_bundles import ActorAssetBundleStore
from .authoring_road_material_binding import verify_road_material
from .replay_store import (
    JsonFileReplayStore, replay_summary,
)
from .carla_run_archive import (WAL_MODE, CarlaRunArchive, body_velocity_angle, pending_journals,
                                recover_carla_archives, replay_velocity_angles, task_replay_summary, validate_recorded_frame)
from .carla_raw_sensors import RAW_SENSOR_ERRORS, raw_sensor_coverage
from .management_store import JsonFileManagementStore, ManagementPublicationUnknown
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
from . import business_loop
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
from .sensor_rest_contract import (
    is_sensor_rest, sensor_rest_sensors, validate_fault_plan, validate_sensor_rest_step,
)
from .sensor_fault_evidence import bound_fault_plan, unavailable_fault_coverage

from .simulation import TIMES_OF_DAY, WEATHERS


import sys as _composition_sys
_runtime = _composition_sys.modules[__name__]
from modules.simulation.application import handlers as _simulation_handlers
from modules.platform.modules.scenarios.application import handlers as _scenarios_handlers
from modules.data_storage.modules.replay.application import handlers as _replay_handlers
from modules.platform.modules.system.application import handlers as _system_handlers
from modules.platform.modules.evaluation.application import handlers as _evaluation_handlers
from modules.data_storage.modules.data_center.application import handlers as _data_center_handlers
from modules.platform.modules.resource_library.application import handlers as _resource_library_handlers
from modules.platform.modules.tasks.application import handlers as _tasks_handlers
from modules.platform.modules.projects.application import handlers as _projects_handlers
from modules.platform.modules.resources.application import handlers as _resources_handlers
from modules.simulation.application import engine as _simulation_engine
from modules.simulation.modules.live_engine.application import handlers as _live_engine_handlers
from modules.algorithm_center.application import handlers as _algorithm_center_handlers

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
    access = run_access.authorize(connection, users, record,
        session_resolver=lambda token, client: resolve_session_token(token, users, client=client))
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

app.add_middleware(PlatformSessionMiddleware, users=lambda: users)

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


_now = _simulation_handlers.bind__now(_runtime)


_snapshot_hash = _scenarios_handlers.bind__snapshot_hash(_runtime)






# ---------------------------------------------------------------------------
# In-memory stores (Phase 1-3: no Postgres/Redis yet)
# ---------------------------------------------------------------------------

MAPS = [
    {"id": "Town03", "name": "City Intersection"},
    {"id": "Town01", "name": "Small Town"},
    {"id": "Town05", "name": "Highway Loop"},
]
MAP_IDS = {m["id"] for m in MAPS}


_seed_scenarios = _scenarios_handlers.bind__seed_scenarios(_runtime)


scenarios: dict[str, dict] = _seed_scenarios()
# P05: immutable published versions, per scenario (newest last).
# A version record is never mutated in place (§8: published versions
# cannot be tampered with); PUT edits only the working draft.
scenario_versions: dict[str, list[dict]] = {}


_new_version_record = _scenarios_handlers.bind__new_version_record(_runtime)


_seed_versions = _scenarios_handlers.bind__seed_versions(_runtime)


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


_frame_from_snapshot = _replay_handlers.bind__frame_from_snapshot(_runtime)


_compute_replay_gaps = _replay_handlers.bind__compute_replay_gaps(_runtime)


_persist_scenario = _scenarios_handlers.bind__persist_scenario(_runtime)


_load_persisted_scenarios = _scenarios_handlers.bind__load_persisted_scenarios(_runtime)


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
from .catalog import (
    VEHICLE_MODEL_IDS,
    VEHICLE_MODEL_INFO,
    SENSOR_TYPES,
    SENSOR_CAPABILITY_MAP,
    RESOURCE_TYPES,
    RESOURCE_CONFIG_KEYS,
    DYNAMICS_PARAM_KEYS,
    ALGORITHM_TYPES,
    ALGORITHM_PROTOCOLS,
    ALGORITHM_HEALTHS,
    CONTRACT_FIELD_TYPES,
    PLAN_STATUSES,
    TASK_STORED_STATUSES,
    TASK_DERIVED_STATUSES,
    USER_ROLES,
    RESOURCE_HISTORY_LIMIT,
    AUDIT_MEMORY_LIMIT,
)

projects: dict[str, dict] = {}
resources: dict[str, dict] = {}
test_plans: dict[str, dict] = {}
test_tasks: dict[str, dict] = {}
requirements: dict[str, dict] = {}
defects: dict[str, dict] = {}
acceptances: dict[str, dict] = {}
users: dict[str, dict] = {}
audit_log_entries: list[dict] = []

management_store = JsonFileManagementStore()
algorithm_catalog = AlgorithmCatalog(JsonAlgorithmRepository(legacy_directory=management_store._dir("algorithms")))
# Compatibility view for pre-extraction tests and old in-process consumers.
# The algorithm-center repository remains the only writer and data owner.
algorithms = CompatibilityRecords(algorithm_catalog)
_algorithm_records = algorithms

_MGMT: dict[str, dict[str, dict]] = {
    "projects": projects, "resources": resources,
    "test-plans": test_plans, "test-tasks": test_tasks, "users": users,
    "requirements": requirements, "defects": defects,
    "acceptances": acceptances,
}


_load_management = _system_handlers.bind__load_management(_runtime)


_mgmt_persist = _system_handlers.bind__mgmt_persist(_runtime)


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


_metric_key = _evaluation_handlers.bind__metric_key(_runtime)


_load_evaluation = _evaluation_handlers.bind__load_evaluation(_runtime)


_load_evaluation()


_eval_persist = _evaluation_handlers.bind__eval_persist(_runtime)


_latest_rule = _simulation_handlers.bind__latest_rule(_runtime)


_rule_by_version = _evaluation_handlers.bind__rule_by_version(_runtime)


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


_load_data_center = _data_center_handlers.bind__load_data_center(_runtime)


_load_data_center()


_dc_persist = _data_center_handlers.bind__dc_persist(_runtime)


_replay_file_sizes = _data_center_handlers.bind__replay_file_sizes(_runtime)


_data_center_ctx = _data_center_handlers.bind__data_center_ctx(_runtime)


_is_live_running = _simulation_handlers.bind__is_live_running(_runtime)


# --- actor / permissions / audit ------------------------------------------

_actor_from_request = _system_handlers.bind__actor_from_request(_runtime)


_require_perm = _system_handlers.bind__require_perm(_runtime)


_audit = _system_handlers.bind__audit(_runtime)


run_repository = RunRepository()
fleet_runs = FleetRuns(repository=run_repository)
app.include_router(workstation_router(_require_perm))
app.include_router(fleet_router(fleet_runs, lambda: test_tasks, _require_perm, _audit, ok))
app.include_router(run_catalog_router(run_repository, lambda: replay_store, fleet_runs, lambda: test_tasks,
                                      lambda: evaluations, _actor_from_request, _require_perm, _audit, ok))


# --- code uniqueness -------------------------------------------------------

from . import resource_validation
from .resource_validation import (
    _slug_code,
    _unique_project_code,
    _unique_scenario_code,
    _validate_scenario_assignment,
    _validate_resource_ids,
    _validate_resource_config,
    _resource_capabilities,
    _verify_stored_vehicle,
    _resource_references,
    _check_algorithm_contract,
    _resolve_algorithm_version,
    _resolve_scenario_version,
)
resource_validation.bind(_table_provider=lambda name: globals()[name],
                         _load_management=_load_management,
                         _algorithm_catalog=lambda: algorithm_catalog)
_load_management()


_actor_asset_references = _resource_library_handlers.bind__actor_asset_references(_runtime)


_persist_actor_asset = _resource_library_handlers.bind__persist_actor_asset(_runtime)


_actor_asset_store = ActorAssetFileStore(
    os.environ.get("AW_HIL_ACTOR_ASSET_DIR", str(management_store.base_dir / "actor-asset-files")))
_actor_asset_registry = ActorAssetRegistry(resources, _persist_actor_asset,
                                           _actor_asset_references, _actor_asset_store,
                                           ActorAssetBundleStore(_actor_asset_store.root / 'bundles'))
try:
    _actor_asset_registry.validate_loaded()
except AssetError as exc:
    # Keep invalid records reserved and fail their asset requests closed.
    # An asset catalog fault must not take the existing control platform down.
    logger.error("Actor asset catalog validation failed: %s", exc)


_actor_asset_auth = _resource_library_handlers.bind__actor_asset_auth(_runtime)


app.include_router(create_actor_asset_router(_actor_asset_registry, _actor_asset_auth, _audit,
                                              gateway=gateway_client))
app.include_router(create_scene_identity_router(lambda: users))
app.include_router(create_auth_router(lambda: users))


# ---- 模型工作室（建模草稿 → 资产包 → 校验 → 签核 → 发布 → 场景绑定 → CARLA 导入）
from .model_studio import ModelStudioStore, create_model_studio_router
from pathlib import Path as _ModelStudioPath


_model_studio_auth = _resource_library_handlers.bind__model_studio_auth(_runtime)


_model_studio_store = ModelStudioStore(
    _ModelStudioPath(os.environ.get("AW_HIL_MODEL_STUDIO_DIR", str(management_store.base_dir / "model-studio"))))
app.include_router(create_model_studio_router(_model_studio_store, _model_studio_auth))
from .modeling_binding import create_modeling_binding_router
import sys as _modeling_sys
app.include_router(create_modeling_binding_router(lambda: _modeling_sys.modules[__name__]))
from .actor_content import create_actor_content_router
app.include_router(create_actor_content_router(lambda: _modeling_sys.modules[__name__], gateway=gateway_client))


_validate_scene_assets = _scenarios_handlers.bind__validate_scene_assets(_runtime)


_freeze_authoring_plan = _tasks_handlers.bind__freeze_authoring_plan(_runtime)


_authoring_inputs = _tasks_handlers.bind__authoring_inputs(_runtime)

# --- test-task Run aggregation ----------------------------------------------

from . import task_domain
from .task_domain import (
    RUN_STATES,
    RUN_TRANSITIONS,
    RUN_TERMINAL,
    _norm_run_state,
    _archived_task_result,
    _task_replay_result,
    _task_run_states,
    _task_derived_status,
    _task_view,
    _validate_execution_config,
    _freeze_task_inputs,
    _task_run_config,
    _record_task_start,
    _gateway_error,
    _record_task_failure,
    _sync_task_failure,
    _has_cloud_markers,
    _overlay_execution_config,
    _validate_plan_cases,
)
task_domain.bind(lambda name: globals()[name])
_project_counts = _projects_handlers.bind__project_counts(_runtime)


_gpu_info = _resources_handlers.bind__gpu_info(_runtime)


_node_info = _resources_handlers.bind__node_info(_runtime)


# ---------------------------------------------------------------------------
# Engine manager: adapter + run lifecycle + background sim loop
# ---------------------------------------------------------------------------



_run_illegal = _simulation_handlers.bind__run_illegal(_runtime)


_validate_duration_sec = _simulation_handlers.bind__validate_duration_sec(_runtime)


_loop_wall_ms = _simulation_handlers.bind__loop_wall_ms(_runtime)


_brake_stage = _simulation_handlers.bind__brake_stage(_runtime)


EngineManager = _simulation_engine.bind_EngineManager(_runtime)


manager = EngineManager()


from . import evaluation_execution
from .evaluation_execution import (
    _run_blocks_version_change,
    _find_terminal_run,
    _task_for_run,
    _gather_evaluation_sources,
    _resolve_rule_for_run,
    _report_snapshot,
    _execute_evaluation,
    _auto_evaluate_run,
    _recover_carla_run_archives,
)
evaluation_execution.bind(lambda name: globals()[name])
app.include_router(create_version_router(ok, _require_perm, _run_blocks_version_change, _audit))

@app.get("/health")
async def health():
    revision = os.getenv("AW_HIL_LOCAL_EXAM_REVISION")
    return {"status": "ok", **({"examConfigurationRevision": revision} if revision else {})}


@app.get("/")
async def root():
    return ok({"service": "aw-hil-platform-api", "version": "0.1.0",
               "source": "carla-gateway", "docs": "/docs"})


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

_request_opendrive_operation = _live_engine_handlers.bind__request_opendrive_operation(_runtime)


_current_opendrive_source = _live_engine_handlers.bind__current_opendrive_source(_runtime)


app.include_router(create_standard_scene_router(
    scenario_storage.data_dir / "source-files", ok, _require_perm, _audit, map_request=_request_opendrive_operation,
    current_map_source=_current_opendrive_source))
























# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

_engine_view = _live_engine_handlers.bind__engine_view(_runtime)








_dynamics_report_for_run = _resource_library_handlers.bind__dynamics_report_for_run(_runtime)




















run_detail = _simulation_handlers.bind_run_detail(_runtime)




































# ---------------------------------------------------------------------------
# Replay (P15): archived runs, list / paged frames / delete
# ---------------------------------------------------------------------------











# ---------------------------------------------------------------------------
# Management business (P16, spec §8 / §11)
# ---------------------------------------------------------------------------

_submit_test_task = _tasks_handlers.bind__submit_test_task(_runtime)


# --- projects ---------------------------------------------------------------













# --- resources (library + monitoring) ---------------------------------------

# NOTE: the literal /resources/monitoring route must be registered before
# /resources/{resource_id}, or "monitoring" would match the id parameter.
















# Algorithm registration, version history and contract checks are owned by
# modules/algorithm_center. Keep the public /api/v1 routes as a compatibility
# adapter so existing clients retain their URL and envelope.
app.include_router(build_algorithm_router(
    algorithm_catalog, require_permission=_require_perm, audit=_audit, now=_now,
    ok_response=ok, error_response=err, audit_entity="algorithm"),
    prefix="/api/v1/algorithms", tags=["algorithm-center-compat"])


_algorithm_compat_result = _algorithm_center_handlers.bind__algorithm_compat_result(_runtime)


# In-process compatibility names for existing integration callers. HTTP routes
# above are assembled by algorithm-center's router factory, not these helpers.
list_algorithms = _algorithm_center_handlers.bind_list_algorithms(_runtime)


create_algorithm = _algorithm_center_handlers.bind_create_algorithm(_runtime)


get_algorithm = _algorithm_center_handlers.bind_get_algorithm(_runtime)


update_algorithm = _algorithm_center_handlers.bind_update_algorithm(_runtime)


health_check_algorithm = _algorithm_center_handlers.bind_health_check_algorithm(_runtime)


_normalize_plan_cases_or_err = _tasks_handlers.bind__normalize_plan_cases_or_err(_runtime)



# --- business loop: requirements / defects / acceptance ---------------------



























# --- test plans ---------------------------------------------------------------













# --- test tasks ---------------------------------------------------------------





_create_test_task_record = _tasks_handlers.bind__create_test_task_record(_runtime)


_build_single_test_task_record = _tasks_handlers.bind__build_single_test_task_record(_runtime)














# --- P17 evaluation ---------------------------------------------------------
# Metric definitions are versioned: the stored record id is
# "<metricId>@v<version>" (one file per version, old versions retained);
# the API presents the public metric id + version. Rules are immutable;
# evaluations are append-only (a re-evaluation creates a new record).

_METRIC_RULES = ("eq", "le", "ge", "abs_dev_le")
_METRIC_TYPES = ("count", "number")


_public_metric = _simulation_handlers.bind__public_metric(_runtime)






















_task_evaluation_verdict = _evaluation_handlers.bind__task_evaluation_verdict(_runtime)




# --- users / audit ------------------------------------------------------------













# ---------------------------------------------------------------------------
# P18 data center — catalog / lineage / archive / export / cleanup
# ---------------------------------------------------------------------------
































# ---------------------------------------------------------------------------
# Native CARLA precision endpoints













_native_precision_report = _simulation_handlers.bind__native_precision_report(_runtime)


_observe_gateway_precision = _simulation_handlers.bind__observe_gateway_precision(_runtime)




# ---------------------------------------------------------------------------
# WebSocket: run state stream
# ---------------------------------------------------------------------------


# Assemble top-level features after shared runtime bindings are ready.
from modules.platform.api.router import build_router as _build_platform_router
from modules.simulation.api.router import build_router as _build_simulation_router
app.include_router(_build_platform_router(_runtime))
app.include_router(_build_simulation_router(_runtime))

from modules.data_storage.api.router import build_router as _build_data_storage_router
app.include_router(_build_data_storage_router(_runtime))
from modules.platform.modules.tasks.api.exam import build_exam_router as _build_exam_router
app.include_router(_build_exam_router(_runtime))
from modules.platform.modules.tasks.api.hil import build_hil_router as _build_hil_router
app.include_router(_build_hil_router(_runtime))
