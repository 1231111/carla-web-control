"""Test-task domain helpers (extracted verbatim from main).

Collaborators owned by main (manager, stores, tables, _now/_mgmt_persist/
rule lookup) are fetched through a provider main injects via bind(), so
rebinding main.<name> (tests do this) stays visible. main re-exports every
name; no behavior change.
"""
from __future__ import annotations

import copy
from functools import lru_cache

from fastapi import HTTPException

from modules.platform.modules.tasks.domain import dynamics_binding
from modules.simulation.api.ports import run_traffic
from modules.platform.modules.tasks.contracts import simulation_snapshot
from modules.simulation.api.ports import capability_registry as _port_simulation_capability_registry
registry_snapshot = _port_simulation_capability_registry.registry_snapshot
from modules.platform.modules.tasks.domain.dynamics_binding import binding_from_config, freeze_binding_resources, is_formal_config
from modules.platform.modules.tasks.domain.execution_preflight import content_hash, execution_target, same_gateway
from modules.platform.modules.tasks.domain.fleet_runs import is_fleet
from modules.simulation.modules.live_engine.api.ports import gateway_execution as _port_live_engine_gateway_execution
GatewayRecoveryBlocked = _port_live_engine_gateway_execution.GatewayRecoveryBlocked
from modules.data_storage.modules.replay.api.ports import carla_run_archive as _port_replay_carla_run_archive
task_replay_summary = _port_replay_carla_run_archive.task_replay_summary
from modules.data_storage.modules.replay.api.ports import replay_store as _port_replay_replay_store
JsonFileReplayStore = _port_replay_replay_store.JsonFileReplayStore
from modules.algorithm_center.api.ports import sensor_rest_contract as _port_algorithm_center_sensor_rest_contract
validate_fault_plan = _port_algorithm_center_sensor_rest_contract.validate_fault_plan

_provider = None


def bind(provider):
    global _provider
    _provider = provider


def _ext(name):
    return _provider(name)


def _now():
    return _provider("_now")()


def _mgmt_persist(kind, record_id, previous):
    return _provider("_mgmt_persist")(kind, record_id, previous)


def _latest_rule():
    return _provider("_latest_rule")()


def _rule_by_version(version):
    return _provider("_rule_by_version")(version)


def _resolve_scenario_version(version_id):
    return _provider("_resolve_scenario_version")(version_id)


def _validate_resource_ids(resource_ids):
    return _provider("_validate_resource_ids")(resource_ids)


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
        result = (_archived_task_result(_ext("replay_store"), run_id, _ext("replay_store").revision(run_id))
                  if isinstance(_ext("replay_store"), JsonFileReplayStore)
                  else task_replay_summary(_ext("replay_store").load(run_id)))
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
        return _ext("fleet_runs").task_states(task)
    out: list[dict] = []
    live = _ext("manager").run_record
    history = {h["runId"]: h for h in _ext("run_history")}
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
    frozen = task.get("frozenInputs")
    if isinstance(frozen,dict) and frozen.get('pendingAuthoringAssets',{}).get('executable') is False:
        binding_status,binding_error='formal-unbound-blocked','engine_blueprint_missing：任务含尚未映射的建模候选'
    if isinstance(frozen, dict) and frozen.get("authoringPlan") is not None:
        try:
            from modules.platform.modules.tasks.domain.authoring_execution import verify_plan
            verify_plan(frozen["authoringPlan"])
            if (content_hash(frozen) != task.get("frozenInputsHash")
                    or frozen.get("task") != simulation_snapshot.task_configuration(task)
                    or frozen["authoringPlan"]["scenarioVersionId"] != task.get("scenarioVersionId")):
                raise ValueError("制作任务冻结摘要不符")
            binding_status = "bound"
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            binding_status, binding_error = "formal-unbound-blocked", str(exc)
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


def _validate_execution_config(cfg: dict | None, *, authoring=False) -> list[str]:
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
        if not authoring:
            binding_from_config(cfg)  # Existing formal native entrances retain their gate.
        elif set(cfg) - {"mode", "executionTarget", "expectedGateway"}:
            raise ValueError("制作任务全部参数由不可变制作原文与逐车动力学引用冻结，禁止附加覆盖")
    except ValueError as exc:
        issues.append(f"executionConfig.dynamicsBinding: {exc}")
    return issues


def _freeze_task_inputs(task, execution_config=None):
    config = task.get("evaluationConfig") or {}
    if "ruleVersion" in config:
        rule = _rule_by_version(config["ruleVersion"])
    elif "ruleId" in config:
        rule = _ext("eval_rules").get(str(config["ruleId"]))
    else:
        rule = _latest_rule()
    result = {"task": simulation_snapshot.task_configuration(task),
            "resources": simulation_snapshot.freeze_resources(
                execution_config if execution_config is not None else task.get("executionConfig") or {}, _ext("resources")),
            "evaluation": simulation_snapshot.freeze_evaluation(config, rule, _ext("metric_latest"))}
    if task.get("scenarioVersionId"):
        scene, version = _resolve_scenario_version(task["scenarioVersionId"])
        from modules.platform.modules.tasks.domain.authoring_execution import is_authoring
        if is_authoring(version.get("snapshot")):
            binding = {"scenarioId": scene["id"], "versionId": version["id"], "snapshot": copy.deepcopy(version["snapshot"]),
                       "snapshotHash": content_hash(version["snapshot"])}
            if (task.get('modelingCandidateBinding') or {}).get('executable') is False:
                if task.get('status')!='draft' or task.get('runIds') or task.get('runSnapshotHashes'):
                    raise ValueError('旧任务不可重写候选建模冻结')
                from modules.platform.modules.resource_library.api.ports import modeling_binding as _port_resource_library_modeling_binding
                freeze_candidates = _port_resource_library_modeling_binding.freeze_candidates
                result['pendingAuthoringAssets']=freeze_candidates(binding,_ext('_actor_asset_registry'))
            else:
                result["authoringPlan"] = _ext("_freeze_authoring_plan")(binding)
    return result


def _task_run_config(cfg):
    """Derive a task Run from one authoritative configuration, never override its selected versions."""
    if cfg.get("taskId") is None:
        return cfg
    task = _ext("test_tasks").get(cfg["taskId"])
    if not task:
        raise HTTPException(404, "test task not found")
    if (task.get('frozenInputs') or {}).get('pendingAuthoringAssets',{}).get('executable') is False:
        raise HTTPException(409,'engine_blueprint_missing：任务含尚未映射的建模候选，只能编辑和核对，禁止创建正式Run')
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
    task = _ext("test_tasks").get(task_id)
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
    task = _ext("test_tasks").get(task_id) if task_id else None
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
                    freeze_binding_resources(binding, _ext("resources"))
            except ValueError as exc:
                issues.append(f"cases[{i}].dynamicsBinding: {exc}")
    return issues


