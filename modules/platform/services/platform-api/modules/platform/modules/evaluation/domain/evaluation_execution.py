"""Evaluation source gathering + execution (extracted verbatim from main).

Collaborators owned by main are fetched through a provider main injects via
bind(), so rebinding main.<name> stays visible. main re-exports every name;
no behavior change.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
import os
import uuid

from fastapi import HTTPException

from modules.simulation.modules.live_engine.api.ports import emergency_stop
from modules.simulation.api.ports import run_traffic
from modules.platform.modules.tasks.contracts import simulation_snapshot
from modules.data_storage.modules.replay.api.ports import carla_run_archive as _port_replay_carla_run_archive
recover_carla_archives = _port_replay_carla_run_archive.recover_carla_archives
from modules.platform.modules.tasks.api.ports import dynamics_binding as _port_tasks_dynamics_binding
build_dynamics_report = _port_tasks_dynamics_binding.build_dynamics_report
from modules.platform.modules.evaluation.domain.evaluation import evaluate as _evaluate_engine
from app.models import EvaluateRequest
from modules.simulation.api.ports import sensor_fault_evidence as _port_simulation_sensor_fault_evidence
bound_fault_plan = _port_simulation_sensor_fault_evidence.bound_fault_plan
unavailable_fault_coverage = _port_simulation_sensor_fault_evidence.unavailable_fault_coverage
from modules.platform.modules.tasks.api.ports import task_domain as _port_tasks_task_domain
RUN_TERMINAL = _port_tasks_task_domain.RUN_TERMINAL
from modules.platform.modules.evaluation.domain.script_evaluation import evaluate_scene_script

logger = logging.getLogger("app.evaluation_execution")

_provider = None


def bind(provider):
    global _provider
    _provider = provider


def _ext(name):
    return _provider(name)


def _now():
    return _provider("_now")()


def _audit(*args, **kwargs):
    return _provider("_audit")(*args, **kwargs)


def _eval_persist(*args, **kwargs):
    return _provider("_eval_persist")(*args, **kwargs)


def _latest_rule():
    return _provider("_latest_rule")()


def _rule_by_version(version):
    return _provider("_rule_by_version")(version)


def _node_info():
    return _provider("_node_info")()


def _require_perm(*args, **kwargs):
    return _provider("_require_perm")(*args, **kwargs)


def dynamics_report(*args, **kwargs):
    return _provider("dynamics_report")(*args, **kwargs)


def ok(*args, **kwargs):
    return _provider("ok")(*args, **kwargs)


def _run_blocks_version_change():
    record = _ext("manager").run_record or {}
    return (record.get("state") not in (*RUN_TERMINAL, "CREATED", None)
            or _ext("manager")._creating_run
            or _ext("manager")._gateway_action_busy or record.get("gatewayOutcomeUnknown") is True)




# ---------------------------------------------------------------------------
# P17 evaluation: source gathering + execution (A117)
# ---------------------------------------------------------------------------

def _find_terminal_run(run_id: str) -> tuple[dict | None, dict | None]:
    """Find a Run by execution runId: (live record or None, history or None).

    The live record matches only while it is still the current run; the
    history entry survives after the next run starts (in-memory only —
    a backend restart loses it, the replay archive does not).
    """
    live = _ext("manager").run_record
    live_match = live if (live and live.get("runId") == run_id) else None
    history = next((h for h in _ext("run_history") if h.get("runId") == run_id), None)
    if live_match is None and history is None:
        try:
            archive = _ext("replay_store").load(run_id)
        except (FileNotFoundError, ValueError):
            archive = None
        if isinstance(archive, dict) and (archive.get("recording") or {}).get("source") == "carla-gateway":
            history = {"runId": run_id, "runRecordId": archive["recordId"],
                       "runState": archive["terminalState"], "executionTarget": "carla-gateway"}
    return live_match, history


def _task_for_run(run_id: str) -> dict | None:
    for task in _ext("test_tasks").values():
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
        replay = _ext("replay_store").load(run_id)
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
    from modules.platform.modules.tasks.contracts.simulation_snapshot import verify_snapshot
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


def _frozen_scene_script(snapshot: dict | None) -> dict | None:
    """Return only the script frozen into this Run's execution binding.

    The current scene store is intentionally not consulted during evaluation;
    a re-opened or subsequently edited scene must never change an archived Run.
    """
    if not isinstance(snapshot, dict):
        return None
    components = snapshot.get("components") or {}
    execution = (components.get("execution") or {}).get("value") or {}
    plan = execution.get("authoringPlan")
    document = plan.get("document") if isinstance(plan, dict) else None
    script = document.get("script") if isinstance(document, dict) else None
    return copy.deepcopy(script) if isinstance(script, dict) else None


def _script_run_evidence(run_id: str, replay: dict | None) -> dict:
    """Project the immutable archive without relabelling identity or intents.

    v2 native receipts are top-level and use the confirmed absolute CARLA
    clock. Historical nested step receipts remain visible as unverified
    intents; their relative input clock cannot become native outcome evidence.
    """
    replay = replay if isinstance(replay, dict) else {}
    identity = replay.get("runId", run_id)
    frames = [copy.deepcopy(row) for row in (replay.get("frames") or [])]
    for row in frames:
        if not isinstance(row, dict):
            continue
        native = row.get("recordedFrame")
        if isinstance(native, dict):
            # Public simTime is relative to Run start; v2 evidence uses the
            # retained native absolute clock. Never compare the two directly.
            row["frame"] = native.get("frame")
            row["simulationTime"] = native.get("simulationTime")
    by_frame = {row.get("frame", row.get("frameId")): row for row in frames if isinstance(row, dict)}
    events, coverage = [], []
    for source in replay.get("events") or []:
        if not isinstance(source, dict):
            events.append(source)
            continue
        event = copy.deepcopy(source)
        frame = event.get("frame", event.get("frameId"))
        if frame is not None:
            event["frame"] = frame
        stamp = event.get("simulationTime", event.get("simTime", event.get("time")))
        if frame in by_frame and "recordedFrame" in by_frame[frame] and "simulationTime" not in event:
            event["relativeTimeS"] = stamp
            stamp = by_frame[frame].get("simulationTime")
        elif stamp is None and frame in by_frame:
            stamp = by_frame[frame].get("simulationTime", by_frame[frame].get("simTime"))
        if stamp is not None:
            event["simulationTime"] = stamp
        event.setdefault("runId", identity)
        events.append(event)
    for row in frames:
        if not isinstance(row, dict):
            continue
        frame, stamp = row.get("frame", row.get("frameId")), row.get("simulationTime", row.get("simTime"))
        containers = [container for container in (row, row.get("recordedFrame"), row.get("authoringFrame"))
                      if isinstance(container, dict) and isinstance(container.get("sceneScript"), dict)]
        scripts = [container["sceneScript"] for container in containers]
        if not scripts:
            continue
        scene_script = scripts[0]
        if any(value != scene_script for value in scripts[1:]):
            events.append({"runId": "conflicting-scene-script-envelope", "eventId": "conflict", "frame": frame,
                           "simulationTime": stamp, "kind": "invalid-evidence"})
            continue
        versioned = scene_script.get("schemaVersion") == "aw-hil.scene-script-frame/2"
        if versioned:
            if (scene_script.get("runId") != identity or scene_script.get("frameId") != frame
                    or scene_script.get("simTimeSec") != stamp):
                events.append({"runId": "mismatched-scene-script-envelope", "eventId": "identity", "frame": frame,
                               "simulationTime": stamp, "kind": "invalid-evidence"})
                continue
            coverage.append({"runId": scene_script["runId"], "frameId": frame, "simTimeSec": stamp,
                             **copy.deepcopy(scene_script.get("coverage") or {})})
            receipts = scene_script.get("eventReceipts")
        else:
            receipts = (scene_script.get("step") or {}).get("eventReceipts", scene_script.get("eventReceipts"))
        if not isinstance(receipts, list):
            continue
        for receipt in receipts:
            if not isinstance(receipt, dict):
                events.append(receipt)
                continue
            event = copy.deepcopy(receipt)
            event_id, state = event.get("eventId"), event.get("state", "observed")
            event["sourceEventId"] = event_id
            event["eventId"] = f"scene-script:{event_id}:{event.get('kind', 'intent')}:{state}:{frame}"
            event["runId"] = event.get("runId", identity)
            event["nativeConfirmed"] = versioned
            if versioned:
                event["simulationTime"] = event.pop("simulationTimeS", None)
            else:
                event["kind"] = "scene-script-intent"
                event["inputFrame"] = event.get("frame")
                event["inputSimulationTimeS"] = event.pop("simulationTimeS", None)
                event["frame"], event["simulationTime"] = frame, stamp
            events.append(event)
    return {"runId": run_id, "archiveRunId": identity, "frames": frames, "events": events,
            "observationCoverage": coverage}


async def _execute_evaluation(run_id: str, actor_id: str | None, request: EvaluateRequest | None = None) -> dict:
    """Gather sources, run the engine, persist the evaluation record."""
    sources = await _provider("_gather_evaluation_sources")(run_id)
    task = _task_for_run(run_id)
    snapshot = _provider("_report_snapshot")(sources)
    frozen = snapshot["components"]["evaluation"]["value"] if snapshot else None
    requested = request.ruleVersion if request else None
    if snapshot and not (frozen and frozen.get("rule") and frozen.get("metrics")):
        raise HTTPException(409, "missing frozen evaluation rule or metric definitions")
    rule, required, notes = _provider("_resolve_rule_for_run")(
        run_id, requested, request.required if request else None,
        request.evaluationConfig if request else None, frozen)
    definitions = _ext("metric_latest")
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
    body = _provider("_evaluate_engine")(definitions, dict(rule, required=required), sources)
    script = _frozen_scene_script(snapshot)
    if script is not None:
        script_evaluation = evaluate_scene_script(
            script, _script_run_evidence(run_id, sources.get("replay")))
        body["scriptEvaluation"] = script_evaluation
        if script_evaluation["verdict"] == "failed":
            body["verdict"] = "failed"
        elif script_evaluation["verdict"] in ("blocked", "inconclusive"):
            body["verdict"] = "incomplete"
        notes.append("版本化剧本评价绑定本 Run 的冻结脚本与归档帧/事件证据")
    participant_plan = run_traffic.bound_traffic_plan(snapshot)
    if participant_plan and "trafficCoverage" not in body:
        body["trafficCoverage"] = run_traffic.unavailable_traffic_coverage(participant_plan)
        body["completeness"]["traffic"] = {"status": "missing", "detail": "缺少同场交通回放证据"}
    fault_plan = _provider("bound_fault_plan")(snapshot)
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
                original = await asyncio.to_thread(_ext("replay_store").load, original_id)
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
    if "scriptEvaluation" in body:
        record["scriptEvaluation"] = body["scriptEvaluation"]
    _ext("evaluations")[record["id"]] = record
    _eval_persist("evaluations", _ext("evaluations"), record["id"], None)
    replay = sources.get("replay")
    if snapshot and task and replay and replay.get("simulationSnapshot") and snapshot["mode"] == "single-ai":
        try:
            await asyncio.to_thread(_ext("run_repository").ingest_single, replay, task=task, evaluation=record)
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
    if any(e.get("runId") == run_id for e in _ext("evaluations").values()):
        return
    try:
        # The owning task's evaluationConfig (rule version + required
        # set) applies to the automatic evaluation too (P17).
        await _provider("_execute_evaluation")(run_id, "system")
    except Exception:  # noqa: BLE001 - auto-evaluation must never break a run
        logger.warning("P17: auto-evaluation failed for run %s", run_id,
                       exc_info=True)


async def _recover_carla_run_archives(previous=None):
    """Recover terminal publication and evaluation without contacting CARLA."""
    try:
        await asyncio.to_thread(recover_carla_archives, _ext("replay_store"), previous)
        archives = await asyncio.to_thread(_ext("replay_store").list)
        for archive in archives:
            if (archive.get("recording") or {}).get("source") == "carla-gateway":
                await _auto_evaluate_run(archive)
    except (OSError, ValueError):
        logger.warning("Could not finish CARLA archive recovery", exc_info=True)


# ---------------------------------------------------------------------------
# Health / root
# ---------------------------------------------------------------------------

