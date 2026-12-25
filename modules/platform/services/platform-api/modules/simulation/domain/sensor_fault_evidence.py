"""Recompute bounded fault coverage from archived algorithm receipts, never from a UI flag."""
from copy import deepcopy
from itertools import chain

from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash
from modules.algorithm_center.api.ports import sensor_rest_contract as _port_algorithm_center_sensor_rest_contract
sensor_rest_sensors = _port_algorithm_center_sensor_rest_contract.sensor_rest_sensors
validate_fault_plan = _port_algorithm_center_sensor_rest_contract.validate_fault_plan
validate_sensor_rest_step = _port_algorithm_center_sensor_rest_contract.validate_sensor_rest_step


def bound_fault_plan(snapshot):
    if not snapshot:
        return None
    components = snapshot["components"]
    plan = components["faults"]["value"]
    saved = ((components["task"]["value"] or {}).get("executionConfig") or {}).get("faults")
    if plan is None and saved is None:
        return None
    kinds = components["execution"]["value"].get("sensorAlgorithmKinds")
    if not kinds or content_hash(plan) != content_hash(saved):
        raise ValueError("sensor fault plan is not bound to a sensor algorithm and task")
    return validate_fault_plan(plan, kinds)


def unavailable_fault_coverage(plan):
    """A missing stop archive is different from a confirmed stop before the first injection."""
    return {"plan": deepcopy(plan), "planSha256": content_hash(plan), "status": "unverified",
            "scheduledSteps": plan["length"], "reachedSteps": None, "observedSteps": 0,
            "missingSteps": None, "changedSteps": 0, "unchangedSteps": 0, "interceptedSteps": 0,
            "deliveredSteps": 0, "safeStopSteps": 0, "evidenceSha256": None}


def _coverage(archive, plan):
    recording = archive["recording"]
    start, end = recording["start"], recording["end"]
    kinds = archive["simulationSnapshot"]["components"]["execution"]["value"]["sensorAlgorithmKinds"]
    sensors = sensor_rest_sensors(recording["gateway"], kinds)
    if (set(sensors) != set(kinds) or recording["source"] != "carla-gateway"
            or archive["terminalState"] != "STOPPED" or type(start["frame"]) is not int
            or type(end["frame"]) is not int or end["frame"] < start["frame"]
            or recording["expectedFrames"] != end["frame"] - start["frame"]):
        raise ValueError("sensor fault recording differs from confirmed Run")
    # Priming consumes step 0. For output F+1 the tested input is frame F.
    expected = recording["expectedFrames"]
    reached = min(plan["length"], max(0, expected - plan["startStep"]))
    result = unavailable_fault_coverage(plan)
    result.update(reachedSteps=reached, missingSteps=reached)
    rows = sorted(chain(archive["frames"], archive["unrenderableFrames"]),
                  key=lambda row: row["recordedFrame"]["frame"])
    evidence, previous = [], start
    counts = {"primingFrames": 0, "appliedFrames": 0, "safeStopFrames": 0, "missingFrames": expected}
    held = None
    for row in rows:
        raw = row["recordedFrame"]
        output_frame = raw["frame"]
        if (type(output_frame) is not int or not previous["frame"] < output_frame <= end["frame"]
                or not previous["simulationTime"] < raw["simulationTime"] <= end["simulationTime"]):
            raise ValueError("invalid sensor fault frame order")
        index = output_frame - 1 - start["frame"]
        step = row.get("algorithmStep")
        if step is not None:
            state = validate_sensor_rest_step(step, raw, sensors, first_frame=index == 0,
                input_clock=previous if previous["frame"] + 1 == output_frame else None,
                fault_plan=plan, input_step=index)
            fault = state.get("fault")
            counts[{"priming": "primingFrames", "applied": "appliedFrames", "safe-stop": "safeStopFrames"}[state["state"]]] += 1
            counts["missingFrames"] -= 1
            if plan["effect"] == "freeze" and index == plan["startStep"] - 1:
                held = next((s for s in state.get("inputSensors", []) if s["kind"] == plan["kind"]), None)
            if fault is not None:
                if fault["effect"] == "freeze" and held != fault["source"]:
                    raise ValueError("held observation is not the verified pre-freeze input")
                if (not plan["startStep"] <= index < plan["startStep"] + reached
                        or fault["planSha256"] != result["planSha256"] or fault["step"] != index):
                    raise ValueError("sensor fault outside the confirmed plan")
                evidence.append({"inputFrame": output_frame - 1, "commandId": row["commandId"],
                                 "fault": fault, "state": state["state"], "reason": state.get("reason")})
                result["observedSteps"] += 1
                result["missingSteps"] -= 1
                if fault["injected"] is None:
                    result["interceptedSteps"] += 1
                elif fault["effect"] == "delay" and fault["actualDelayMs"] >= plan["delayMs"]:
                    result["changedSteps"] += 1
                elif fault["original"]["sha256"] == fault["injected"]["sha256"]:
                    result["unchangedSteps"] += 1
                else:
                    result["changedSteps"] += 1
                if state["state"] == "applied":
                    result["deliveredSteps"] += 1
                elif state["state"] == "safe-stop":
                    result["safeStopSteps"] += 1
            if state["state"] == "safe-stop" and output_frame != end["frame"]:
                raise ValueError("sensor fault run advanced after a safety stop")
        previous = raw
    if content_hash(recording["sensorAlgorithmCoverage"]) != content_hash(counts):
        raise ValueError("sensor fault step counts differ from archived decisions")
    result["evidenceSha256"] = content_hash(evidence)
    observed = len(evidence)
    if not reached:
        result["status"] = "not-reached"
    elif observed:
        if (observed != plan["length"] or archive["truncated"] or len(rows) != expected
                or recording["sensorAlgorithmCoverage"]["missingFrames"]):
            result["status"] = "partial"
        elif result["interceptedSteps"] == result["safeStopSteps"] == observed:
            result["status"] = "verified"
        elif result["deliveredSteps"] != observed:
            result["status"] = "partial"
        elif result["unchangedSteps"] == observed:
            result["status"] = "no-effect"
        else:
            result["status"] = "verified" if result["changedSteps"] == observed else "partial"
    return result


def fault_coverage(archive, *, verify=True):
    """On read, a missing or altered summary must never be silently regenerated."""
    try:
        recording = archive.get("recording") or {}
        plan = bound_fault_plan(archive.get("simulationSnapshot"))
        if plan is None:
            if isinstance(recording, dict) and "sensorFaultCoverage" in recording:
                raise ValueError("unbound sensor fault coverage")
            for row in chain(archive.get("frames", []), archive.get("unrenderableFrames", [])):
                step = row.get("algorithmStep") or {}
                if "fault" in ((step.get("observation") or {}).get("sensorAlgorithm") or {}):
                    raise ValueError("unbound sensor fault event")
            return None
        result = _coverage(archive, plan)
        if verify and content_hash(recording.get("sensorFaultCoverage")) != content_hash(result):
            raise ValueError("sensor fault coverage differs from recorded receipts")
        return result
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("incomplete sensor fault evidence") from exc
