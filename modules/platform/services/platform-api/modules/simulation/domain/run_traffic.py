"""Frozen native traffic plan and independent verification of the owned CARLA actors."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from itertools import chain
import math

from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash
from modules.platform.modules.scenarios.contracts.native_scene_models import is_native


SCHEMA = "aw-hil.run-traffic/1"
BLUEPRINTS = {
    "sedan": "vehicle.tesla.model3", "suv": "vehicle.nissan.patrol",
    "truck": "vehicle.carlacola.actors", "bus": "vehicle.fuso.mitsubishi",
    "bicycle": "vehicle.bh.crossbike", "pedestrian": "walker.pedestrian.0015",
}
FIELDS = {"id", "category", "blueprint", "behavior", "distanceM", "speedMps",
          "triggerStep", "durationSteps", "probabilityPct"}
STATE = {"id", "actorId", "category", "blueprint", "behavior", "x", "y", "z", "yawDeg", "speedMps", "control"}
RECEIPTS = {"trafficPlanHash", "trafficPreparation", "trafficCleanup", "trafficCoverage"}


def _require(valid, reason):
    if not valid:
        raise ValueError("trafficPlan: " + reason)


def _integer(value, lower=0, upper=2**53 - 1):
    return type(value) is int and lower <= value <= upper


def _number(value, lower=-1e6, upper=1e6):
    return type(value) in (int, float) and lower <= value <= upper and math.isfinite(value)


def validate_plan(plan):
    _require(type(plan) is dict and set(plan) == {"schemaVersion", "seed", "actors"}
             and plan["schemaVersion"] == SCHEMA and _integer(plan["seed"], 0, 2**32 - 1)
             and type(plan["actors"]) is list and 1 <= len(plan["actors"]) <= 4,
             "需要受支持的版本、32 位无符号种子和 1 至 4 个参与者")
    last = None
    for i, actor in enumerate(plan["actors"], 1):
        _require(type(actor) is dict and set(actor) == FIELDS and actor["id"] == f"npc-{i}",
                 "参与者字段不完整或编号不连续")
        category = actor["category"]
        _require(type(category) is str and category in BLUEPRINTS and actor["blueprint"] == BLUEPRINTS[category],
                 "类别与可用原生蓝图不匹配")
        limit = 2.5 if category == "pedestrian" else 5 if category == "bicycle" else 8
        distance = actor["distanceM"]
        _require(_number(distance, 8, 100) and (last is None or distance - last >= 12)
                 and _number(actor["speedMps"], .5, limit), "距离、参与者间隔或速度越界")
        last = distance
        behaviors = ("cross",) if category == "pedestrian" else ("cruise", "lead-brake", "wrong-way")
        _require(actor["behavior"] in behaviors and _integer(actor["triggerStep"], 1, 1200)
                 and _integer(actor["durationSteps"], 1, 1200) and _integer(actor["probabilityPct"], 0, 100)
                 and (actor["behavior"] != "cruise"
                      or actor["triggerStep"] == 1 and actor["probabilityPct"] == 100),
                 "行为、触发时间、持续步数或概率无效")
    return plan


def behaviors(plan):
    result = []
    for actor in plan["actors"]:
        draw = int(hashlib.sha256(f"{plan['seed']}:{actor['id']}".encode()).hexdigest()[:8], 16) % 100
        result.append({k: actor[k] for k in ("id", "behavior", "triggerStep", "durationSteps", "probabilityPct")}
                      | {"draw": draw, "selected": draw < actor["probabilityPct"]})
    return result


def _only_dynamics_resources(parts, config):
    """Frozen resources may only be the bound ego dynamics profile row."""
    rows = parts["resources"]["value"] or []
    if any(not isinstance(row, dict) or row.get("kind") != "vehicle" for row in rows):
        return False
    refs = config.get("resourceVersions") or []
    return all(isinstance(ref, dict) and ref.get("type") == "vehicle" for ref in refs)


def bound_traffic_plan(snapshot):
    if not snapshot:
        return None
    parts = snapshot["components"]
    task = parts["task"]["value"] or {}
    config = task.get("executionConfig") or {}
    traffic, actions = parts["traffic"], parts["behaviors"]
    scene = parts["scene"]["value"]
    if "trafficPlan" not in config:
        # A historical editor scene can contain a list of traffic actors, never a runtime plan.
        _require(not isinstance(traffic["value"], dict), "未绑定的交通计划")
        if is_native(scene):
            _require(traffic["value"] is None and actions["value"] is None, "原生快照含未绑定的参与者")
        return None
    plan = validate_plan(config["trafficPlan"])
    _require(snapshot["mode"] == config.get("mode") == "single-ai"
             and parts["execution"]["value"]["target"] == config.get("executionTarget") == "carla-gateway"
             and is_native(scene) and scene.get("map", {}).get("opendriveSha256")
             and parts["map"]["value"]["openDriveSha256"] == scene["map"]["opendriveSha256"]
             and _only_dynamics_resources(parts, config)
             and not config.get("resourceIds") and parts["faults"]["value"] is None and "faults" not in config,
             "必须使用有地图摘要的单车 CARLA 原生任务；仅可叠加已绑定的动力学档案，不可叠加其他资源或传感器故障")
    _require(content_hash(plan) == traffic["sha256"] == content_hash(traffic["value"])
             and content_hash(behaviors(plan)) == actions["sha256"] == content_hash(actions["value"])
             and traffic["version"] == actions["version"] == parts["scene"]["version"],
             "交通和行为组件与冻结任务不一致")
    return plan


def unavailable_traffic_coverage(plan):
    actors = []
    for actor, event in zip(validate_plan(plan)["actors"], behaviors(plan)):
        actors.append({key: actor[key] for key in ("id", "blueprint", "category", "behavior")}
                      | {"actorId": None, "draw": event["draw"], "selected": event["selected"],
                         "activeSteps": 0, "expectedActiveSteps": actor["durationSteps"] if event["selected"] else 0})
    return {"plan": deepcopy(plan), "planSha256": content_hash(plan), "evidenceSha256": None,
            "status": "unverified", "expectedFrames": None, "observedFrames": 0, "restored": False,
            "actorCount": len(actors), "selectedCount": sum(a["selected"] for a in actors),
            "activeFrames": 0, "actors": actors, "productionAccepted": False}


def _validate_actor(obs, spec, event, *, step=None):
    preparing = step is None
    expected = STATE | ({"draw", "selected"} if preparing else {"active"})
    _require(type(obs) is dict and set(obs) == expected and _integer(obs["actorId"], 1)
             and all(obs[k] == spec[k] for k in ("id", "category", "blueprint", "behavior"))
             and all(_number(obs[k]) for k in ("x", "y", "z")) and _number(obs["yawDeg"], -360, 360)
             and _number(obs["speedMps"], 0, 200), "原生身份、位置、速度或航向不正确")
    if preparing:
        _require(_integer(obs["draw"], 0, 99) and obs["draw"] == event["draw"]
                 and obs["selected"] is event["selected"], "准备回执的种子抽样不一致")
        active = False
    else:
        active = event["selected"] and spec["triggerStep"] <= step < spec["triggerStep"] + spec["durationSteps"]
        _require(obs["active"] is active, "实际行为窗口与冻结计划不一致")
    ctl = obs["control"]
    if spec["category"] == "pedestrian":
        _require(type(ctl) is dict and set(ctl) == {"speed", "direction", "jump"}
                 and ctl["jump"] is False and _number(ctl["speed"], 0, 2.5001)
                 and abs(ctl["speed"] - (spec["speedMps"] if active else 0)) <= 1e-4
                 and type(ctl["direction"]) is dict and set(ctl["direction"]) == {"x", "y", "z"}
                 and all(_number(v, -1.0001, 1.0001) for v in ctl["direction"].values()),
                 "行人速度或方向回读不一致")
    else:
        _require(type(ctl) is dict and set(ctl) == {"throttle", "brake", "steer"}
                 and _number(ctl["throttle"], 0, 1) and _number(ctl["brake"], 0, 1)
                 and _number(ctl["steer"], -1, 1) and not (ctl["brake"] and ctl["throttle"]),
                 "车辆控制回读无效")
        if preparing or (active if spec["behavior"] == "lead-brake" else not active):
            _require(ctl["brake"] == 1 and ctl["throttle"] == ctl["steer"] == 0, "未确认计划要求的停车制动")


def validate_preparation(plan, preparation, start_frame=None, ego_id=None, dynamics_frames=0):
    """Traffic preparation precedes dynamics application in single-AI Runs.

    ``dynamics_frames`` is the number of braked dynamics preparation ticks
    between the traffic preparation frame and the business start frame
    (0 when no dynamics profile is bound, otherwise 2-4).
    """
    validate_plan(plan)
    _require(_integer(dynamics_frames) and dynamics_frames in (0, 2, 3, 4),
             "动力学准备帧数不符")
    _require(type(preparation) is dict and set(preparation) == {"actors", "frame", "preparationTicks"}
             and _integer(preparation["frame"])
             and (start_frame is None or preparation["frame"] + dynamics_frames == start_frame)
             and _integer(preparation["preparationTicks"], 5, 30) and type(preparation["actors"]) is list
             and len(preparation["actors"]) == len(plan["actors"]), "缺少起始帧或准备步骤")
    seen = {ego_id}
    for obs, spec, event in zip(preparation["actors"], plan["actors"], behaviors(plan)):
        _validate_actor(obs, spec, event)
        _require(obs["actorId"] not in seen, "参与者原生编号重复或与自车重合")
        seen.add(obs["actorId"])


def validate_frame(plan, preparation, frame, step, expected_frame, dynamics_frames=0):
    _require(type(frame) is dict and set(frame) == {"actors", "frame", "step"}
             and _integer(frame["frame"]) and frame["frame"] == expected_frame
             and _integer(frame["step"], 1)
             and frame["step"] == step == expected_frame - preparation["frame"] - dynamics_frames
             and type(frame["actors"]) is list and len(frame["actors"]) == len(plan["actors"]),
             "参与者数量或时钟与原生帧不一致")
    for obs, spec, initial in zip(frame["actors"], plan["actors"], preparation["actors"]):
        _validate_actor(obs, spec, initial, step=frame["step"])
        _require(obs["actorId"] == initial["actorId"], "参与者原生编号异常改变")


def validate_cleanup(plan, preparation, cleanup, last_frame):
    _require(len(preparation["actors"]) == len(plan["actors"]), "缺少参与者准备回执")
    _require(type(cleanup) is dict and set(cleanup) == {"restored", "destroyedActorIds", "frame",
             "brakeConfirmed", "brakeTicks", "cleanupChecks", "errors"}
             and cleanup["restored"] is True and cleanup["brakeConfirmed"] is True and cleanup["errors"] == []
             and _integer(cleanup["frame"]) and _integer(cleanup["brakeTicks"], 1, 32)
             and type(cleanup["destroyedActorIds"]) is list and type(cleanup["cleanupChecks"]) is list
             and 2 <= len(cleanup["cleanupChecks"]) <= 8, "缺少已制动并还原的完整清理回读")
    ids = {v["actorId"] for v in preparation["actors"]}
    removed = cleanup["destroyedActorIds"]
    _require(all(_integer(i, 1) for i in removed) and len(removed) == len(ids) and set(removed) == ids,
             "销毁的原生编号与初始化不符")
    checks = cleanup["cleanupChecks"]
    for offset, check in enumerate(checks, 1):
        _require(type(check) is dict and set(check) == {"frame", "remaining"}
                 and _integer(check["frame"]) and check["frame"] == last_frame + cleanup["brakeTicks"] + offset
                 and type(check["remaining"]) is list and all(_integer(i, 1) and i in ids for i in check["remaining"]),
                 "清理帧或剩余参与者编号不符")
    _require(cleanup["frame"] == checks[-1]["frame"] and all(not row["remaining"] for row in checks[-2:]),
             "清理没有连续两帧确认参与者移除")


def build_coverage(plan, preparation, frames, cleanup, *, expected_frames=None, partial=False,
                   dynamics_frames=0):
    """Verify a contiguous fleet series or a single-AI replay with explicit gaps."""
    validate_preparation(plan, preparation, dynamics_frames=dynamics_frames)
    expected = len(frames) if expected_frames is None else expected_frames
    _require(_integer(expected) and expected >= len(frames), "帧数超出预期")
    start = preparation["frame"] + dynamics_frames
    validate_cleanup(plan, preparation, cleanup, start + expected)
    result = unavailable_traffic_coverage(plan)
    for item, actor in zip(result["actors"], preparation["actors"]):
        item["actorId"] = actor["actorId"]
    previous = 0
    for frame in frames:
        _require(type(frame) is dict and _integer(frame.get("step"), previous + 1, expected),
                 "参与者帧倒序、越界或重复")
        step = frame["step"]
        validate_frame(plan, preparation, frame, step, start + step, dynamics_frames)
        previous = step
        if any(actor["active"] for actor in frame["actors"]):
            result["activeFrames"] += 1
        for item, obs in zip(result["actors"], frame["actors"]):
            item["activeSteps"] += obs["active"]
    result.update(expectedFrames=expected, observedFrames=len(frames), restored=True,
                  evidenceSha256=content_hash([result["planSha256"], preparation, frames, cleanup]))
    if result["activeFrames"]:
        full = (len(frames) == expected and not partial
                and all(v["activeSteps"] == v["expectedActiveSteps"] for v in result["actors"]))
        result["status"] = "verified" if full else "partial"
    return result


def _coverage(archive, recording, plan):
    prep, cleanup = recording["trafficPreparation"], recording["trafficCleanup"]
    start, end = recording["start"]["frame"], recording["end"]["frame"]
    _require(archive["engine"] == "carla" and archive["terminalState"] == "STOPPED"
             and recording["source"] == "carla-gateway" and recording["trafficPlanHash"] == content_hash(plan)
             and _integer(start) and _integer(end, start) and recording["expectedFrames"] == end - start,
             "归档与交通计划或时钟不匹配")
    dynamics_frames = start - prep["frame"]
    validate_preparation(plan, prep, start, recording["gateway"]["source"]["egoId"], dynamics_frames)
    frames, missing = archive["frames"], archive.get("unrenderableFrames", [])
    _require(len(frames) == archive["frameCount"] and len(frames) + len(missing) == recording["observedFrames"]
             and recording["missingEgoFrames"] == len(missing), "原生参与者帧计数不符")
    rows = sorted(chain(frames, missing), key=lambda row: row["recordedFrame"]["frame"])
    result = build_coverage(plan, prep, [r["trafficFrame"] for r in rows], cleanup, expected_frames=end - start,
                            partial=bool(missing or archive["gaps"] or archive["truncated"] is not False),
                            dynamics_frames=dynamics_frames)
    evidence = []
    previous = start
    commands = set()
    for row in rows:
        measurement, traffic = row["recordedFrame"], row["trafficFrame"]
        frame = measurement["frame"]
        _require(_integer(frame, previous + 1, end) and type(row["commandId"]) is str
                 and row["commandId"] not in commands, "参与者帧倒序、越界或重复")
        commands.add(row["commandId"])
        previous = frame
        _require(traffic["frame"] == frame, "交通状态未与原生帧对齐")
        if measurement["ego"] is not None:
            _require(row["frameId"] == frame and row["participants"] == participant_view(traffic),
                     "回放参与者与原生读数不一致")
        evidence.append([row["commandId"], measurement["simulationTime"]])
    result["evidenceSha256"] = content_hash([archive["runId"], archive["recordId"],
                                             recording["simulationSnapshotHash"], result["evidenceSha256"], evidence])
    return result


def participant_view(frame):
    """Mirror the replay ego's world-to-platform conversion for display only."""
    from modules.simulation.modules.live_engine.api.ports import carla_adapter as _port_live_engine_carla_adapter
    carla_to_sim_xy = _port_live_engine_carla_adapter.carla_to_sim_xy
    carla_yaw_to_sim_deg = _port_live_engine_carla_adapter.carla_yaw_to_sim_deg
    actors = []
    for row in frame["actors"]:
        x, y = carla_to_sim_xy(row["x"], row["y"])
        actors.append({"id": row["id"], "actorId": row["actorId"], "type": row["category"],
                       "behavior": row["behavior"], "active": row["active"], "x": x, "y": y,
                       "yaw": carla_yaw_to_sim_deg(row["yawDeg"]), "speed": row["speedMps"]})
    return actors


def traffic_coverage(archive, *, verify=True):
    try:
        recording = archive.get("recording") or {}
        plan = bound_traffic_plan(archive.get("simulationSnapshot"))
        if plan is None:
            _require(not RECEIPTS.intersection(recording)
                     and all("trafficFrame" not in row for row in chain(archive.get("frames", []),
                                                                       archive.get("unrenderableFrames", []))),
                     "归档中包含未绑定的交通证据")
            return None
        result = _coverage(archive, recording, plan)
        if verify:
            _require(recording.get("participants") is bool(result["observedFrames"])
                     and content_hash(recording.get("trafficCoverage")) == content_hash(result),
                     "回放交通覆盖与原生证据不一致")
        return result
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("trafficPlan: 缺少完整的交通参与者证据") from exc
