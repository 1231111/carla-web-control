"""One bounded, engine-driven stop trial. Never infer vehicle accuracy from a repeat."""
import math
import uuid

from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash

RUNTIME = "carla-emergency-stop/v1"
PARAMS = {"runtime": RUNTIME, "targetSpeedKmh": 60, "maxSteps": 240}
TRACK_SHA256 = "956790bf351dd7c6266436371579c42dc8ae6cdba158f6ae86c351de21808914"
MODEL = "vehicle.tesla.model3"


def selected(algorithm):
    return ((algorithm or {}).get("params") or {}).get("runtime") == RUNTIME


def plan(snapshot):
    task = ((snapshot or {}).get("components", {}).get("task") or {}).get("value") or {}
    return (task.get("executionConfig") or {}).get("brakeTest")


def validate_task(cfg, algorithm, scene):
    if "brakeTest" not in cfg and not selected(algorithm):
        return
    test = cfg.get("brakeTest")
    if (not isinstance(test, dict) or set(test) != {"schemaVersion", "baselineRunId"}
            or test["schemaVersion"] != "aw-hil.stop-test/1" or cfg.get("mode") != "single-ai"
            or cfg.get("executionTarget") != "carla-gateway"
            or set(cfg) - {"mode", "executionTarget", "resourceVersions", "dynamicsBinding", "brakeTest"}):
        raise ValueError("专用制动试验需独立单车任务，禁止混用交通、故障或其他控制")
    from modules.platform.modules.tasks.api.ports import dynamics_binding as _port_tasks_dynamics_binding
    binding_from_config = _port_tasks_dynamics_binding.binding_from_config
    if binding_from_config(cfg) is None:
        raise ValueError("制动试验是正式任务，必须绑定车辆动力学档案（dynamicsBinding）后再创建")
    original = test["baselineRunId"]
    if original is not None and (not isinstance(original, str) or str(uuid.UUID(original)) != original):
        raise ValueError("基准 Run 编号无效")
    if (not selected(algorithm) or algorithm.get("type") != "control" or algorithm.get("protocol") != "none"
            or content_hash(algorithm["params"]) != content_hash(PARAMS)):
        raise ValueError("必须绑定 60 km/h 专用制动控制器及 240 步上限")
    if (scene.get("map", {}).get("opendriveSha256") != TRACK_SHA256
            or scene.get("ego", {}).get("typeId") != MODEL):
        raise ValueError("需要先加载制动专用直道并创建 Model 3")


def check_snapshot(snapshot, binding):
    parts = snapshot["components"]
    task = parts["task"]["value"] or {}
    validate_task(task.get("executionConfig") or {}, (binding.get("algorithm") or {}).get("snapshot"),
                  parts["scene"]["value"] or {})


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def decision(step, recorded):
    obs = step["observation"]
    point = obs["emergencyStop"]
    control = step["control"]
    _require(type(obs["frame"]) is int and obs["frame"] + 1 == recorded["frame"]
             and _finite(obs["simulationTime"])
             and abs(obs["simulationTime"] + .05 - recorded["simulationTime"]) < 1e-6,
             "输入帧与原生推进回执错位")
    _require(set(control) == {"throttle", "brake", "steer"} and all(_finite(v) for v in control.values())
             and recorded["control"] == {**control, "source": "algorithm"}, "控制指令与归档不一致")
    _require(point["phase"] in ("accelerate", "stabilize", "brake", "stopped", "safe-stop"),
             "缺少工况阶段")
    if point["phase"] == "safe-stop":
        return point
    _require(point["clientVersion"] == point["serverVersion"] and point["serverVersion"] in ("1.0", "0.9.16")
             and all(_finite(point[k]) for k in ("speedMps", "longitudinalAccelerationMps2", "distanceM",
                                                  "x", "y", "z", "yaw", "requestedBrake"))
             and point["reason"] is None, "版本或工况证据不完整")
    actual = point["confirmedControl"]
    _require(isinstance(actual, dict) and set(actual) == set(control)
             and all(_finite(actual[k]) and abs(actual[k] - control[k]) <= 1e-5 for k in control),
             "车辆控制回读不一致")
    return point


def _conditions(parts):
    scene = parts["scene"]["value"]
    sensors = sorted((sensor["kind"], sensor["typeId"], sensor["attributesHash"])
                     for sensor in scene["nativeSensors"])
    return content_hash({"map": scene["map"], "weather": scene["nativeWeather"], "sensors": sensors,
                         "physics": scene["ego"]["physics"], "blueprint": scene["ego"]["typeId"],
                         "rule": parts["evaluation"]["sha256"], "controller": PARAMS})


def _metrics(replay, summary):
    parts = replay["simulationSnapshot"]["components"]
    frames = replay["frames"]
    _require(summary["collisions"] == 0, "发生碰撞或缺少原生碰撞监听证据")
    _require(summary["dataStatus"] == "complete" and 1 <= len(frames) <= 240, "归档缺帧、恢复不完整或步数越界")
    data, positions = [], []
    previous = None
    trigger = None
    low = 0
    distance = 0.
    start = replay["recording"]["start"]
    for i, row in enumerate(frames):
        step, recorded = row["algorithmStep"], row["recordedFrame"]
        p = decision(step, recorded)
        phase = p["phase"]
        _require(phase != "safe-stop", p.get("reason") or "工况保护停止")
        frame = step["observation"]["frame"]
        _require(frame == start["frame"] + i and abs(recorded["simulationTime"] - start["simulationTime"]
                 - (i + 1) * .05) <= 1e-6, "归档时钟中断")
        position = (p["x"], p["y"], p["z"])
        if previous is None:
            version = p["serverVersion"]
            _require(abs(position[0] - 20.) < .25 and abs(position[1] - .5) < .25
                     and abs(p["yaw"]) < 1 and p["speedMps"] < .1, "未确认静止起点")
        else:
            distance += math.dist(positions[-1], position)
            velocity = math.hypot(*(previous[k] for k in ("vx", "vy", "vz")))
            _require(math.dist(position, tuple(previous[k] for k in "xyz")) < .01
                     and abs(velocity - p["speedMps"]) < .01 and version == p["serverVersion"],
                     "控制器输入与前一帧原生状态不一致")
        _require(abs(distance - p["distanceM"]) < .02, "里程与位置轨迹不一致")
        positions.append(position)
        previous = recorded["ego"]
        speed = p["speedMps"]
        if phase == "brake" and trigger is None:
            trigger = i
            _require(i >= 10 and all(abs(v - 60) <= .50001 for v in
                     [s["speedKmh"] for s in data[-10:]] + [speed * 3.6]), "触发前未连续稳速 0.5 s")
        if trigger is not None:
            _require(phase in ("brake", "stopped") and p["triggerFrame"] == start["frame"] + trigger
                     and p["requestedBrake"] == 1 and step["control"]["throttle"] == 0, "制动请求中断")
            low = low + 1 if speed < .1 else 0
        _require(phase != "stopped" or i == len(frames) - 1, "停车后仍有额外业务步")
        data.append({"frame": frame, "t": i * .05, "phase": phase, "speedKmh": speed * 3.6,
                     "accel": p["longitudinalAccelerationMps2"], "brake": p["confirmedControl"]["brake"],
                     "distance": distance})
    _require(trigger is not None and low >= 11 and phase == "stopped", "尚未确认稳速触发及连续停车")
    stop = len(data) - low
    braking = data[stop]["distance"] - data[trigger]["distance"]
    _require(p["stopFrame"] == data[stop]["frame"] and braking > 0
             and abs(p["brakeDistanceM"] - braking) < .02
             and abs(p["triggerSpeedMps"] * 3.6 - data[trigger]["speedKmh"]) < .01,
             "制动距离、触发速度或停车帧回读不一致")
    receipts = replay["recording"].get("dynamicsReceipts") or {}
    from modules.platform.modules.tasks.api.ports import dynamics_binding as _port_tasks_dynamics_binding
    build_dynamics_report = _port_tasks_dynamics_binding.build_dynamics_report
    from modules.platform.modules.tasks.contracts.simulation_snapshot import dynamics_binding
    snapshot = replay["simulationSnapshot"]
    binding = dynamics_binding(snapshot)
    rows = [{**row, "vehicleKey": row.get("vehicleKey", "ego")}
            for row in parts["resources"]["value"]] if binding else []
    dynamics_report = build_dynamics_report(binding, rows, {"ego": receipts} if receipts else {})
    return {"status": "completed", "reason": None, "engine": version, "conditions": _conditions(parts),
            "dynamicsReport": dynamics_report,
            "frames": len(data), "triggerFrame": data[trigger]["frame"], "stopFrame": data[stop]["frame"],
            "triggerSpeedKmh": data[trigger]["speedKmh"], "brakeDistanceM": braking,
            "brakeTimeS": (stop - trigger) * .05, "peakDecelMps2": -min(s["accel"] for s in data[trigger:stop+1]),
            "readback": receipts.get("initialize", {}).get("readbackParams", parts["dynamics"]["value"]),
            "curve": data}


def termination(record, operator_stop):
    """Capture why driving ended before publishing the gateway's physical stop."""
    if not plan(record.get("simulationSnapshot")):
        return None
    error = ((record.get("failureReport") or {}).get("reason")
             or (record.get("brakeLoop") or {}).get("lastError"))
    if (error or record.get("collisionStopRequired") or record["state"] == "FAILED"
            or (record.get("gatewayExecution") or {}).get("recoveryOnly")):
        return {"intent": "failure", "reason": error or "制动保护停止"}
    if operator_stop:
        return {"intent": "abort", "reason": "操作员中止制动工况"}
    if (record.get("brakeProgress") or {}).get("phase") == "stopped":
        return {"intent": "finish", "reason": None}
    return {"intent": "failure", "reason": "未确认制动工况正常结束"}


def _outcome(replay, summary):
    marker = replay["recording"].get("brakeTermination")
    if marker is not None:
        _require(isinstance(marker, dict) and marker.get("intent") in ("finish", "abort", "failure"),
                 "制动结束原因无效")
        if marker["intent"] != "finish":
            _require(isinstance(marker.get("reason"), str) and marker["reason"], "缺少中止原因")
            return {"status": "cancelled" if marker["intent"] == "abort" else "failed",
                    "reason": marker["reason"], "curve": []}
    try:
        return _metrics(replay, summary)
    except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "工况缺少有效原生帧或控制回读"
        # Older archives do not record operator intent. Do not invent a reason for them.
        return {"status": "failed" if marker else "incomplete", "reason": reason, "curve": []}


def terminal_state(replay, summary):
    """One decision for the archived Run, live record and task, independent of comfort rules."""
    status = _outcome(replay, summary)["status"]
    return {"completed": "COMPLETED", "cancelled": "STOPPED", "failed": "FAILED"}[status]


def report(replay):
    from modules.data_storage.modules.replay.api.ports import carla_run_archive as _port_replay_carla_run_archive
    task_replay_summary = _port_replay_carla_run_archive.task_replay_summary
    base = {"productionAccepted": False, "accuracy": "missing-independent-reference",
            "runId": (replay or {}).get("runId"), "controller": RUNTIME}
    try:
        summary = task_replay_summary(replay)
        _require(plan(replay["simulationSnapshot"]) is not None, "缺少工况绑定")
        return {**base, **_outcome(replay, summary)}
    except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "工况缺少有效原生帧或控制回读"
        return {**base, "status": "incomplete", "reason": reason, "curve": []}


def general_assessment(evaluation):
    """Carry the original rule failures into the standalone trial report and JSON export."""
    return {"applicability": "reference-only", "verdict": evaluation["verdict"],
            "ruleVersion": evaluation["ruleVersion"],
            "violations": [row for row in evaluation["metrics"] if row["result"] == "failed"]}


def compare(current, original):
    result = {"baselineRunId": original["runId"], "comparable": False}
    if (current["status"] != "completed" or original["status"] != "completed"
            or current["engine"] != original["engine"] or current["conditions"] != original["conditions"]):
        return {**result, "reason": "两次工况证据不完整，或版本、场地、原车、天气、传感器、测评规则不同"}
    keys = ("brakeDistanceM", "brakeTimeS", "triggerSpeedKmh", "peakDecelMps2")
    return {**result, "comparable": True, "baseline": {k: original[k] for k in (*keys, "readback")},
            "delta": {k: current[k] - original[k] for k in keys}}
