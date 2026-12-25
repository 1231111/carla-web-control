"""Independent validation of the four-VUT wire contract and immutable Run evidence."""
from copy import deepcopy
import math
import re

from modules.platform.modules.tasks.domain.dynamics_binding import UNBOUND_MESSAGE, binding_from_config, build_dynamics_report, validate_frozen_binding
from modules.platform.modules.tasks.domain.execution_preflight import content_hash
from modules.simulation.api.ports import run_traffic

CLOUD = "aw-hil.cloud-control/1"
POLICY = "aw-hil.cooperative/1"
VUTS = ("V1", "V2", "V3", "V4")
VEHICLES = ("vehicle.tesla.model3", "vehicle.nissan.patrol")
EVALUATION = "aw-hil.fleet-evaluation/1"
RECOVERY_FRAMES = 3


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value, low=-2**53, high=2**53):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def measured_speed(row):
    return (all(number(row[k]) for k in ("vx", "vy", "speedMps"))
            and abs(math.hypot(row["vx"], row["vy"]) - row["speedMps"]) <= 1e-6)


def validate_config(cfg):
    require(type(cfg) is dict and set(cfg) - {"trafficPlan", "dynamicsBinding"} == {"mode", "executionTarget", "cloudControl", "bsm"}
            and cfg["mode"] == "multi-vut" and cfg["executionTarget"] == "carla-gateway", "需要独立四车任务配置")
    if "trafficPlan" in cfg:
        run_traffic.validate_plan(cfg["trafficPlan"])
    cloud, plan = cfg["cloudControl"], cfg["bsm"]
    require(type(cloud) is dict and set(cloud) == {"cloudVersion", "policyVersion", "blueprints", "steps"}
            and cloud["cloudVersion"] == CLOUD and cloud["policyVersion"] == POLICY
            and type(cloud["steps"]) is int and 12 <= cloud["steps"] <= 240
            and type(cloud["blueprints"]) is list and len(cloud["blueprints"]) == 4
            and all(v in VEHICLES for v in cloud["blueprints"]), "四车车型、云控或策略版本、步数无效")
    if plan is None:
        return
    require(type(plan) is dict and set(plan) == {"kind", "step", "value", "vutId"}
            and plan["vutId"] in VUTS and type(plan["step"]) is int
            and 3 <= plan["step"] <= cloud["steps"] - RECOVERY_FRAMES, "BSM 注入计划必须绑定车辆并保留前后观测窗口")
    kind, value = plan["kind"], plan["value"]
    require(kind in ("position", "positionY") and number(value, -1e6, 1e6)
            or kind == "speed" and number(value, -1000, 1000)
            or kind == "timestamp" and type(value) is int and 0 <= value < 2**53
            or kind == "delay" and type(value) is int and 1 <= value <= 60000
            or kind in ("conflict", "duplicate", "drop", "disconnect", "reorder") and number(value, 0, 0),
            "不支持的 BSM 工况或越界值")


def validate_source(source):
    road = source["map"]
    require(source["ready"] is True and source["mode"] == "isolated"
            and source["cloudVersion"] == CLOUD and source["policyVersion"] == POLICY
            and type(road) is dict and set(road) == {"nativeName", "opendriveSha256"}
            and type(road["nativeName"]) is str and road["nativeName"].strip()
            and re.fullmatch("[a-f0-9]{64}", road["opendriveSha256"])
            and source["scenarioVersionId"] == "fleet-map-" + content_hash(road)
            and re.fullmatch("[0-9]{1,20}", source["worldId"]) and int(source["worldId"]) < 2**64
            and re.fullmatch("[a-f0-9-]{36}", source["gatewayId"]), "隔离世界、地图摘要或云控身份无效")


def snapshot(task, source, registry, dynamics=None):
    """Freeze a fleet task. New snapshots must carry per-vehicle dynamics.

    ``dynamics`` is {"binding": normalized, "resources": frozen rows}
    resolved by the caller from the resource catalogue; when omitted it is
    recovered from the task's already-frozen snapshot (preflight re-check),
    never re-resolved from today's catalogue.
    """
    validate_config(task["executionConfig"])
    validate_source(source)
    require(source["scenarioVersionId"] == task["scenarioVersionId"], "原生地图已改变")
    if dynamics is None:
        frozen = (task.get("frozenInputs") or {}).get("fleetSnapshot") or {}
        if frozen.get("dynamicsBinding"):
            dynamics = {"binding": frozen["dynamicsBinding"], "resources": frozen["dynamicsResources"]}
    require(dynamics and dynamics.get("binding") and dynamics.get("resources"), UNBOUND_MESSAGE)
    binding = binding_from_config(task["executionConfig"])
    require(binding == dynamics["binding"], "四车动力学绑定与任务配置不一致")
    blueprints = dict(zip(VUTS, task["executionConfig"]["cloudControl"]["blueprints"]))
    validate_frozen_binding(binding, dynamics["resources"], blueprints)
    data = {"schemaVersion": "aw-hil.fleet-snapshot/1", "mode": "multi-vut", "taskId": task["id"],
            "projectId": task["projectId"], "scenarioVersionId": task["scenarioVersionId"],
            "worldId": source["worldId"], "gatewayId": source["gatewayId"], "map": source["map"],
            "executionConfig": task["executionConfig"], "evaluation": {"id": EVALUATION},
            "dynamicsBinding": binding, "dynamicsResources": deepcopy(dynamics["resources"]),
            "dynamicsApplication": {"status": "bound-not-applied",
                                    "note": "初始化时逐车应用并回读，停止时逐车恢复；未应用前不宣称生效"},
            "capabilityRegistry": registry, "productionAccepted": False}
    if "trafficPlan" in task["executionConfig"]:
        data["trafficPlanHash"] = content_hash(task["executionConfig"]["trafficPlan"])
    return deepcopy({**data, "sha256": content_hash(data)})


def verify_snapshot(snap, task):
    require(snap["sha256"] == content_hash({k: v for k, v in snap.items() if k != "sha256"})
            and snap == task["frozenInputs"]["fleetSnapshot"] and task["frozenInputsHash"] == content_hash(task["frozenInputs"])
            and snap["taskId"] == task["id"] and snap["projectId"] == task["projectId"]
            and snap["scenarioVersionId"] == task["scenarioVersionId"] and snap["mode"] == "multi-vut"
            and snap["productionAccepted"] is False and snap["evaluation"] == {"id": EVALUATION}
            and content_hash(snap["executionConfig"]) == content_hash(task["executionConfig"]),
            "四车任务冻结快照已变化")
    validate_config(snap["executionConfig"])
    if snap.get("dynamicsBinding") is not None:
        # Historical snapshots without a binding stay readable; new formal
        # creation/preflight gates reject them (see FleetRuns).
        blueprints = dict(zip(VUTS, snap["executionConfig"]["cloudControl"]["blueprints"]))
        validate_frozen_binding(snap["dynamicsBinding"], snap.get("dynamicsResources"), blueprints)
        require(binding_from_config(snap["executionConfig"]) == snap["dynamicsBinding"],
                "四车动力学绑定与冻结配置不一致")
    traffic = snap["executionConfig"].get("trafficPlan")
    require(snap.get("trafficPlanHash") == (content_hash(traffic) if traffic else None), "参与者摘要不一致")


def _check_injection(plan, event, inputs, previous):
    require(type(event) is dict and set(event) == set(plan) | {"before", "after"}
            and all(event[k] == v for k, v in plan.items()), "注入回执不匹配")
    vut, kind, value = plan["vutId"], plan["kind"], plan["value"]
    expected = dict(inputs[vut])
    if kind in ("position", "positionY", "speed", "timestamp"):
        expected[{"position": "x", "positionY": "y", "speed": "speedMps", "timestamp": "timestampMs"}[kind]] = value
    elif kind == "delay":
        expected["timestampMs"] -= value
    elif kind == "duplicate":
        expected = previous[vut]
    elif kind == "reorder":
        expected["seq"] -= 2
    elif kind == "conflict":
        other = next(inputs[k] for k in VUTS if k != vut)
        expected.update(x=other["x"], y=other["y"])
    else:
        expected = None
    require(event["before"] == inputs[vut] and event["after"] == expected, "BSM 注入前后字段与计划不一致")
    return expected != inputs[vut]


def _motion_alerts(vut, obs, old):
    """Independent replay of aw-hil.cooperative/1 thresholds, with the last trusted input."""
    alerts = set()
    if not 0 <= obs["speedMps"] <= 80:
        alerts.add(vut + ".speed_range")
    if old:
        dt = (obs["timestampMs"] - old["timestampMs"]) / 1000
        if abs(obs["speedMps"] - old["speedMps"]) > .8 + 16 * dt:
            alerts.add(vut + ".speed_jump")
        distance = math.hypot(obs["x"] - old["x"], obs["y"] - old["y"])
        if distance > .6 + old["speedMps"] * dt + 8 * dt**2:
            alerts.add(vut + ".position_jump")
    return alerts


def _injection_detected(plan, event, inputs, trusted, alerts):
    """Only credit new, causally matching alerts, never a safety marker or another VUT."""
    v, kind = plan["vutId"], plan["kind"]
    before, after = inputs[v], event["after"]
    if kind in ("position", "positionY", "speed"):
        old = trusted.get(v)
        added = _motion_alerts(v, after, old) - _motion_alerts(v, before, old)
        return bool(added.intersection(alerts))
    if kind == "conflict":
        peer = next(k for k in VUTS if k != v)
        other = inputs[peer]
        conflict = ".".join(sorted((v, peer))) + ".conflict"
        return (conflict in alerts
                and math.hypot(before["x"] - other["x"], before["y"] - other["y"]) >= 3)
    if kind in ("timestamp", "delay"):
        issue = "delay" if after["timestampMs"] < before["timestampMs"] else "timestamp_jump"
    elif kind in ("drop", "disconnect"):
        issue = "packet_loss"
    else:
        issue = kind  # duplicate / reorder
    return f"{v}.{issue}" in alerts


def _verify_cleanup_checks(cleanup, actors):
    checks = cleanup.get("cleanupChecks")
    require(cleanup.get("cleanupErrors") == [] and type(checks) is list and 2 <= len(checks) <= 8
            and type(cleanup.get("frame")) is int and cleanup["frame"] >= 0
            and type(cleanup.get("cleanupFrame")) is int, "缺少连续清理确认或清理出现异常")
    for index, check in enumerate(checks, 1):
        require(type(check) is dict and type(check.get("frame")) is int
                and check["frame"] == cleanup["frame"] + index
                and all(type(check.get(key)) is list and all(type(i) is int and i > 0 for i in check[key])
                        for key in ("inSnapshot", "inRegistry", "liveActors", "vehicles"))
                and set(check["inRegistry"]).issubset(actors.values()), "清理检查帧或车辆身份不一致")
    # CARLA may still return a dead proxy by actor ID after two empty world snapshots.
    require(cleanup["cleanupFrame"] == checks[-1]["frame"]
            and all(not c["inSnapshot"] and not c["liveActors"] and not c["vehicles"] for c in checks[-2:]),
            "清理未连续两帧确认车辆移除")


def fleet_traffic_coverage(snap, receipt):
    plan = snap["executionConfig"].get("trafficPlan")
    prep = receipt.get("preparation") or {}
    end = receipt.get("cleanup") or {}
    frames = receipt["frames"]
    if not plan:
        require("trafficPreparation" not in prep and "trafficCleanup" not in end
                and all("trafficFrame" not in f for f in frames), "计划外交通参与者")
        return None
    require(snap["trafficPlanHash"] == content_hash(plan), "参与者配置漂移")
    if not prep:
        require(not frames and receipt["state"] == "FAILED", "缺少参与者生成证据")
        return run_traffic.unavailable_traffic_coverage(plan)
    initial = prep["trafficPreparation"]
    run_traffic.validate_preparation(plan, initial, prep["frame"])
    require(not {r["actorId"] for r in prep["vehicles"]}.intersection(
        r["actorId"] for r in initial["actors"]), "参与者与受控车辆冲突")
    for n, row in enumerate(frames, 1):
        run_traffic.validate_frame(plan, initial, row["trafficFrame"], n, row["frame"])
    if receipt["state"] == "FAILED" and not receipt["restored"]:
        return run_traffic.unavailable_traffic_coverage(plan)
    # An unacknowledged cloud step may still have advanced the physics clock.
    pending = end.get("failedStep") or {}
    extra = int(receipt["state"] == "FAILED" and pending.get("frame") == prep["frame"] + len(frames) + 1)
    return run_traffic.build_coverage(plan, initial, [r["trafficFrame"] for r in frames], end["trafficCleanup"],
        expected_frames=len(frames) + extra, partial=bool(receipt["reason"]))


def _dynamics_report(snap, receipt, frames):
    """Validate per-vehicle apply/restore receipts against the frozen binding."""
    binding, rows = snap.get("dynamicsBinding"), snap.get("dynamicsResources")
    if not binding:
        return build_dynamics_report(None, None, None), False
    from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
    validate_receipt = _port_simulation_dynamics_evidence.validate_receipt
    prep = receipt.get("preparation") or {}
    cleanup = receipt.get("cleanup") or {}
    applied = {row.get("vehicleKey"): row for row in prep.get("dynamicsReceipts") or []
               if type(row) is dict}
    restored_rows = {row.get("vehicleKey"): row for row in cleanup.get("dynamicsReceipts") or []
                     if type(row) is dict}
    receipts = {}
    for row in rows:
        key = row["vehicleKey"]
        resource = {k: row[k] for k in ("kind", "id", "version", "sha256", "value")}
        initialize = applied.get(key)
        stop = restored_rows.get(key)
        if initialize is not None:
            body = {k: v for k, v in initialize.items() if k != "vehicleKey"}
            validate_receipt(resource, body["beforeMassKg"], body, "applied")
            require(body["preparationFrames"][-1]["frame"] <= prep["frame"],
                    "四车动力学应用帧晚于准备完成帧")
            initialize = body
        if stop is not None:
            require(initialize is not None, "四车动力学恢复回执缺少应用回执")
            body = {k: v for k, v in stop.items() if k != "vehicleKey"}
            validate_receipt(resource, initialize["beforeMassKg"], body, "restored",
                             applied=initialize)
            stop = body
        receipts[key] = {"initialize": initialize, "stop": stop}
    if frames:
        require(all(receipts[v]["initialize"] for v in VUTS),
                "四车 Run 缺少逐车动力学应用回读，禁止宣称档案已生效")
        if receipt["restored"]:
            require(all(receipts[v]["stop"] for v in VUTS),
                    "四车 Run 缺少逐车动力学恢复回读")
    report = build_dynamics_report(binding, rows, receipts)
    return report, report["status"] in ("applied-and-restored", "legacy-mass-only")


def evaluate(run_id, snap, receipt):
    """Recompute coverage on import and each sealed replay. Completeness is not a calibration verdict."""
    cfg = snap["executionConfig"]
    plan, cloud = cfg["bsm"], cfg["cloudControl"]
    frames, restored = receipt["frames"], receipt["restored"]
    require(receipt["runId"] == run_id and receipt["snapshotHash"] == snap["sha256"]
            and receipt["state"] in ("STOPPED", "FAILED") and type(restored) is bool
            and type(frames) is list and len(frames) == receipt["completedSteps"] <= cloud["steps"]
            and receipt["framesSha256"] == content_hash(frames)
            and receipt["bindingSha256"] == content_hash({"runId": run_id, "simulationSnapshot": snap}),
            "运行、快照或归档摘要不一致")
    traffic = fleet_traffic_coverage(snap, receipt)
    prep = receipt["preparation"] or {}
    actors = {}
    if frames:
        require(len(prep["vehicles"]) == 4 and prep["productionAccepted"] is False,
                "缺少四辆车的创建回执")
        for v, model in zip(VUTS, cloud["blueprints"]):
            rows = [r for r in prep["vehicles"] if r["vutId"] == v]
            require(len(rows) == 1 and rows[0]["blueprint"] == model and type(rows[0]["actorId"]) is int
                    and rows[0]["actorId"] > 0 and measured_speed(rows[0]), "车辆蓝图或原生编号不一致")
            actors[v] = rows[0]["actorId"]
        require(len(set(actors.values())) == 4, "原生车辆重复绑定")
        if restored:
            cleanup = receipt["cleanup"]
            _verify_cleanup_checks(cleanup, actors)
            require(cleanup["restored"] is True and cleanup["brakeConfirmed"] is True
                    and sorted(cleanup["destroyedActorIds"]) == sorted(actors.values())
                    and len(cleanup["vehicles"]) == 4
                    and {r["vutId"]: r["actorId"] for r in cleanup["vehicles"]} == actors
                    and all(number(r["speedMps"], 0, .1) and r["speedMps"] < .1
                            and r["control"] == {"brake": 1, "throttle": 0, "steer": 0}
                            for r in cleanup["vehicles"]), "恢复回读缺失")
    previous, last_frame, last_time, alerts = {}, None, None, 0
    trusted, normal_tail = {}, 0
    changed, detected = False, False
    errors = {v: [] for v in VUTS}
    distance = dict.fromkeys(VUTS, 0.)
    last_vehicles = {v["vutId"]: v for v in prep.get("vehicles", [])}
    if frames:
        last_frame, last_time = prep["frame"], prep["simulationTime"]
    for n, row in enumerate(frames, 1):
        current = row["inputFrame"]
        require(type(current) is int and current >= 0 and type(row["frame"]) is int
                and type(row["step"]) is int and row["step"] == n and row["frame"] == current + 1
                and number(row["simulationTime"], 0) and (last_frame is None or last_frame == current
                and abs(row["simulationTime"] - last_time - .05) <= 1e-6), "仿真帧不连续")
        last_frame, last_time = row["frame"], row["simulationTime"]
        require(len(row["vehicles"]) == 4 and type(row["alerts"]) is list
                and all(type(a) is str and 0 < len(a) <= 512 for a in row["alerts"])
                and row["status"] == ("degraded" if row["alerts"] else "normal"), "缺少四车或降级回执")
        injecting = plan is not None and n == plan["step"]
        markers = [alert for alert in row["alerts"] if "isolated_" in alert]
        expected = [f"{plan['vutId']}.isolated_{plan['kind']}"] if injecting else []
        require(markers == expected, "注入告警与计划车辆、类型或时刻不一致")
        alerts += len(row["alerts"])
        inputs = {}
        for vehicle in row["vehicles"]:
            v, cmd, ctl, bsm = vehicle["vutId"], vehicle["command"], vehicle["control"], vehicle["bsm"]
            require(v in actors and v not in inputs and vehicle["actorId"] == actors[v] and vehicle["acknowledged"] is True
                    and measured_speed(vehicle)
                    and cmd["vutId"] == bsm["vutId"] == v and cmd["frame"] == current == bsm["frame"]
                    and cmd["id"] == cmd["commandId"] == f"{run_id}.{current}.{v}"
                    and bsm["seq"] == n and type(bsm["timestampMs"]) is int
                    and abs(bsm["timestampMs"] - (last_time - .05) * 1000) <= 1.1
                    and all(number(bsm[k]) for k in ("x", "y", "speedMps", "yawDeg"))
                    and cmd["action"] in ("stop", "proceed", "yield", "follow")
                    and number(cmd["targetSpeedMps"], 0, 6) and number(cmd["followingDistanceM"], 6, 30)
                    and number(cmd["routeOffsetM"], -.5, .5) and number(vehicle["speedMps"], 0)
                    and number(ctl["throttle"], 0, 1) and number(ctl["brake"], 0, 1) and number(ctl["steer"], -1, 1)
                    and not (ctl["throttle"] and ctl["brake"]) and number(vehicle["x"]) and number(vehicle["y"]),
                    "BSM、指令、确认或车辆身份不一致")
            if row["alerts"]:
                require(cmd["action"] == "stop" and cmd["targetSpeedMps"] == 0 and cmd["routeOffsetM"] == 0
                        and ctl["brake"] == 1 and ctl["throttle"] == 0 and ctl["steer"] == 0, "未确认降级制动")
            error = vehicle["speedMps"] - cmd["targetSpeedMps"]
            require(vehicle["ack"] == {"vutId": v, "frame": current, "commandId": cmd["commandId"],
                                       "speedMps": vehicle["speedMps"], "applied": True}
                    and vehicle["ack"]["applied"] is True
                    and all(abs(bsm[k] - last_vehicles[v][k]) <= 1e-6 for k in ("x", "y", "yawDeg", "speedMps"))
                    and all(number(vehicle["requestedControl"][k]) and abs(vehicle["requestedControl"][k] - ctl[k]) <= 1e-4
                            for k in ("steer", "throttle", "brake")), "原生输入、下发和执行回读不一致")
            require(number(vehicle["speedErrorMps"]) and abs(vehicle["speedErrorMps"] - error) <= 1e-6,
                    "速度误差无法从回读复算")
            errors[v].append(error)
            distance[v] += math.hypot(vehicle["x"] - bsm["x"], vehicle["y"] - bsm["y"])
            inputs[v] = bsm
        if injecting:
            changed = _check_injection(plan, row["injection"], inputs, previous)
            detected = changed and _injection_detected(plan, row["injection"], inputs, trusted, row["alerts"])
        else:
            require(row["injection"] is None, "计划外注入")
            if plan and n > plan["step"]:
                normal_tail = normal_tail + 1 if row["status"] == "normal" else 0
            elif plan:
                for v, obs in inputs.items():
                    if not _motion_alerts(v, obs, trusted.get(v)) and all(
                            math.hypot(obs["x"] - peer["x"], obs["y"] - peer["y"]) >= 3
                            for key, peer in inputs.items() if key != v):
                        trusted[v] = obs
        previous = inputs
        last_vehicles = {v["vutId"]: v for v in row["vehicles"]}
    dynamics_report, dynamics_complete = _dynamics_report(snap, receipt, frames)
    complete = (restored and receipt["state"] == "STOPPED" and not receipt["reason"]
                and (traffic is None or traffic["status"] == "verified")
                and len(frames) == cloud["steps"] and (plan is None or changed)
                and dynamics_complete)
    return {"steps": len(frames), "commands": len(frames)*4, "acknowledged": len(frames)*4,
            "alerts": alerts, "restored": restored, "complete": complete,
            "dynamicsReport": dynamics_report,
            "dynamicsApplication": {"status": dynamics_report["status"]},
            "injectionChanged": changed if plan else None, "anomalyDetected": detected if plan else None,
            "recovered": (changed and normal_tail >= RECOVERY_FRAMES) if plan else None,
            "framesSha256": receipt["framesSha256"],
            "vehicles": [{"vutId": v, "actorId": actors.get(v), "distanceM": distance[v],
                          "speedRmseMps": math.sqrt(sum(e*e for e in errors[v])/len(frames)) if frames else None}
                         for v in VUTS], "productionAccepted": False}
