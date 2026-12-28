"""Pure, versioned archive/evaluation validation for controller handoff evidence."""
from copy import deepcopy
import re
from .exam_contracts import canonical_hash, contract_for, identifier, keys, number, validate_input_frame, validate_output

VERSION = "aw-hil.exam-controller-switch/1"
SHA = re.compile("[a-f0-9]{64}\\Z")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def object_identity(obj):
    return {"algorithmId": obj["id"], "implementationVersion": obj["version"], "configurationHash": obj["configurationHash"],
        "type": obj["type"], "contractVersion": contract_for(obj["type"]), "outputMode": obj.get("outputMode"),
        "selectedInputs": obj["selectedInputs"], "deadlineMs": obj["deadlineMs"]}


def object_from_identity(value):
    keys(value, {"algorithmId", "implementationVersion", "configurationHash", "type", "contractVersion", "outputMode", "selectedInputs", "deadlineMs"})
    identifier(value["algorithmId"]); identifier(value["implementationVersion"])
    need(value["type"] in {"control", "end_to_end"} and value["contractVersion"] == contract_for(value["type"])
        and value["outputMode"] == "control" and type(value["configurationHash"]) is str and SHA.fullmatch(value["configurationHash"]), "invalid direct-controller switch identity")
    from .input_catalog import validate_selected_inputs
    validate_selected_inputs(value["type"], value["selectedInputs"])
    number(value["deadlineMs"], .1, 30000, "deadlineMs")
    return {"id": value["algorithmId"], "version": value["implementationVersion"],
        **{k: deepcopy(value[k]) for k in ("configurationHash", "type", "outputMode", "selectedInputs", "deadlineMs")}}


def validate_switch_event(event, run_id):
    keys(event, {"contractVersion", "event", "runId", "vehicleId", "frameId", "simTimeSec", "shadowId", "frozenShadow",
        "frozenShadowSha256", "stableFramesObserved", "inputHash", "activeOutputHash", "outputHash", "productionAccepted"})
    need(event["contractVersion"] == VERSION and event["event"] == "controller-switch" and event["runId"] == run_id
        and event["productionAccepted"] is False, "switch event version/Run differs")
    identifier(event["vehicleId"]); identifier(event["shadowId"])
    need(type(event["frameId"]) is int and event["frameId"] >= 0, "switch frame invalid")
    number(event["simTimeSec"], 0, 1e9, "simTimeSec")
    shadow = event["frozenShadow"]
    keys(shadow, {"contractVersion", "runId", "vehicleId", "activeLeaseId", "candidateLeaseId", "active", "candidate", "policy"})
    need(shadow["contractVersion"] == "aw-hil.exam-shadow/1" and shadow["runId"] == run_id
        and shadow["vehicleId"] == event["vehicleId"] and canonical_hash(shadow) == event["frozenShadowSha256"], "frozen shadow identity/digest differs")
    identifier(shadow["activeLeaseId"]); identifier(shadow["candidateLeaseId"])
    active, candidate = object_from_identity(shadow["active"]), object_from_identity(shadow["candidate"])
    need(active["id"] != candidate["id"] and all(active[k] == candidate[k] for k in ("type", "outputMode", "selectedInputs"))
        and candidate["deadlineMs"] <= active["deadlineMs"], "candidate differs from frozen compatible controller boundary")
    policy = shadow["policy"]
    keys(policy, {"stableFrames", "maxControlDelta"})
    need(type(policy["stableFrames"]) is int and 2 <= policy["stableFrames"] <= 1000
        and type(event["stableFramesObserved"]) is int and event["stableFramesObserved"] >= policy["stableFrames"], "switch stability window invalid")
    keys(policy["maxControlDelta"], {"throttle", "brake", "steer"})
    for key, limit in (("throttle", 1.), ("brake", 1.), ("steer", 2.)):
        number(policy["maxControlDelta"][key], 0, limit, key)
    for field in ("frozenShadowSha256", "inputHash", "activeOutputHash", "outputHash"):
        need(type(event[field]) is str and SHA.fullmatch(event[field]), "switch hash invalid")
    return deepcopy(event)


def effective_objects(frozen, vehicle, frame_id, events):
    objects = {o["id"]: deepcopy(o) for o in frozen["objects"] if frozen.get("mode") != "cloud-four" or o["type"] != "cloud_control"}
    seen = set()
    for event in sorted(events, key=lambda e: (e["frameId"], e["vehicleId"], e["shadowId"])):
        validate_switch_event(event, frozen["runId"])
        need(event["shadowId"] not in seen, "switch token/shadow reused")
        seen.add(event["shadowId"])
        if event["vehicleId"] != vehicle or event["frameId"] > frame_id:
            continue
        active = event["frozenShadow"]["active"]
        current = objects.get(active["algorithmId"])
        need(current is not None and object_identity(current) == active, "switch does not extend current immutable controller version")
        candidate = object_from_identity(event["frozenShadow"]["candidate"])
        need(candidate["id"] not in objects, "candidate duplicates an existing stage")
        del objects[current["id"]]
        objects[candidate["id"]] = candidate
    return objects


def comparison(frame, vehicle, event, *, prepared=False):
    row = next((v for v in frame["vehicles"] if v["vehicleId"] == vehicle), None)
    need(row is not None, "switch tested vehicle missing")
    comparisons = row.get("shadowComparisons", [])
    need(type(comparisons) is list, "shadow comparison list invalid")
    found = [c for c in comparisons if type(c) is dict and type(c.get("receipt")) is dict and c["receipt"].get("shadowId") == event["shadowId"]]
    need(len(found) == 1, "exact same-frame shadow comparison missing/duplicated")
    item = found[0]
    keys(item, {"input", "activeOutput", "receipt"})
    request, active_output, receipt = item["input"], item["activeOutput"], item["receipt"]
    active, candidate = event["frozenShadow"]["active"], event["frozenShadow"]["candidate"]
    validate_input_frame(request, active["type"], active["selectedInputs"])
    validate_output(active_output, request, active["type"], "control")
    validate_output(receipt["shadowOutput"], request, candidate["type"], "control")
    need(active_output["status"] == "ok" and receipt["shadowOutput"]["status"] == "ok", "shadow comparison output rejected")
    for key in ("runId", "frameId", "simTimeSec"):
        need(request[key] == frame[key] and receipt.get(key) == frame[key], "shadow comparison identity/clock differs")
    need(request["vehicleId"] == vehicle and receipt.get("vehicleId") == vehicle
        and receipt.get("contractVersion") == "aw-hil.exam-shadow/1" and receipt.get("shadowOnly") is True
        and receipt.get("frozenSha256") == event["frozenShadowSha256"] and receipt.get("withinBounds") is True
        and receipt.get("requiredStableFrames") == event["frozenShadow"]["policy"]["stableFrames"]
        and type(receipt.get("stableFramesObserved")) is int and receipt["stableFramesObserved"] >= 1,
        "shadow comparison frozen state differs")
    need(receipt.get("inputHash") == canonical_hash(request) and receipt.get("activeOutputHash") == canonical_hash(active_output)
        and receipt.get("outputHash") == canonical_hash(receipt["shadowOutput"]), "shadow comparison hashes differ")
    if not prepared:
        applied = next((e for e in row["exchanges"] if e.get("algorithmId") == active["algorithmId"]), None)
        need(applied is not None and applied.get("configurationHash") == active["configurationHash"]
            and applied.get("implementationVersion") == active["implementationVersion"]
            and canonical_hash(applied["input"]) == receipt["inputHash"]
            and canonical_hash(applied["output"]) == receipt["activeOutputHash"], "shadow active output is not actual archived controller output")
    bounds = event["frozenShadow"]["policy"]["maxControlDelta"]
    need(all(abs(active_output["control"][k]-receipt["shadowOutput"]["control"][k]) <= bound for k,bound in bounds.items()), "shadow output outside frozen active bounds")
    if prepared:
        need(receipt.get("status") == "prepared" and receipt.get("atFrameId") == event["frameId"]
            and all(receipt[key] == event[key] for key in ("inputHash", "activeOutputHash", "outputHash", "stableFramesObserved")), "switch does not match prepared shadow frame")
    return item


def verify_switch_evidence(event, frozen, previous_frames, current_frame=None):
    validate_switch_event(event, frozen["runId"])
    window = event["frozenShadow"]["policy"]["stableFrames"]
    prior = [f for f in previous_frames if event["frameId"]-window <= f["frameId"] < event["frameId"]]
    need([f["frameId"] for f in prior] == list(range(event["frameId"]-window, event["frameId"])), "continuous shadow warm-up native frames missing")
    last = None
    for frame in prior:
        item = comparison(frame, event["vehicleId"], event)
        if last:
            bounds = event["frozenShadow"]["policy"]["maxControlDelta"]
            need(all(abs(item["receipt"]["shadowOutput"]["control"][k]-last["receipt"]["shadowOutput"]["control"][k]) <= bound
                for k,bound in bounds.items()), "shadow controller not continuously smooth")
            need(item["receipt"]["stableFramesObserved"] == last["receipt"]["stableFramesObserved"]+1,
                "shadow stability count is not consecutive")
        last = item
    need(last["receipt"].get("status") == "stable" and last["receipt"].get("atFrameId") == event["frameId"]
        and last["receipt"]["stableFramesObserved"] >= window, "previous frame did not authorize exact next switch frame")
    if current_frame is not None:
        need(current_frame["frameId"] == event["frameId"] and current_frame["simTimeSec"] == event["simTimeSec"], "switch native boundary differs")
        prepared = comparison(current_frame, event["vehicleId"], event, prepared=True)
        bounds = event["frozenShadow"]["policy"]["maxControlDelta"]
        need(all(abs(prepared["receipt"]["shadowOutput"]["control"][k]-last["receipt"]["shadowOutput"]["control"][k]) <= bound
            for k,bound in bounds.items()), "prepared switch output not smooth from prior native frame")
        row = next(v for v in current_frame["vehicles"] if v["vehicleId"] == event["vehicleId"])
        candidate = event["frozenShadow"]["candidate"]
        applied = next((e for e in row["exchanges"] if e.get("algorithmId") == candidate["algorithmId"]), None)
        need(applied is not None and applied["configurationHash"] == candidate["configurationHash"]
            and applied["implementationVersion"] == candidate["implementationVersion"]
            and canonical_hash(applied["input"]) == event["inputHash"] and canonical_hash(applied["output"]) == event["outputHash"],
            "actual switched controller differs from immutable handoff")
    return deepcopy(event)
