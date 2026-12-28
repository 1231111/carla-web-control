"""Strict same-editor-version positive audit skeleton; NOT RUN or accepted.

Run only after two new real Runs and full browser evidence exist. Input JSON:
  scenePath, v1BeforeResponsePath, baselineFrozenPath,
  runs[2]: {runId, taskId, taskUiPath, statusUiPath, evaluationUiPath,
            manifestUiPath, replayPagePaths[], screenshotIndexPath},
  visualIndependentReviewPath.

All paths are actual local evidence, never fixture substitutes. Two explicit
pending validators fail closed until real script/UI records are reviewed. The
native handoff validator follows the independently reviewed locked candidate.
This skeleton cannot issue an acceptance decision.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "modules/platform/services/platform-api"))
sys.path.insert(0, str(ROOT / "docs/verification/business-closure-20261228"))
from audit_preparation_failed_run import read, sha, file_sha
from audit_operator_runs import physical_projection
from cluster_runtime.exam_contracts import no_ground_truth, validate_input_frame, validate_output
from cluster_runtime.safety_observation import validate_geometry_observation_v2, validate_safety_continuity, obb_overlap_3d
from modules.platform.modules.evaluation.domain.exam_evaluation import evaluate_exam
from modules.platform.modules.scenarios.domain.authoring_document_v1 import read_document
from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import plan_hash

SID = "b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a"
VID = "e6135ba9-d178-4963-81f5-49f6ccae6ade"
EGO = "actor-e63415dd-2e35-4047-8819-84c5160c3373"
NPC = "actor-9ac5caca-4f2b-49b9-87aa-1fd9ff3ac10a"
USER = "06cadef7-d9c3-4ee1-99dc-3c30e00c5a56"
FAILED_RUNS = {
    "650a0395-3c30-423c-8ee8-f9212c84c278",
    "ee983772-57ad-485a-a563-917299097c24",
    "178474f0-f7e7-452c-aeb3-3d098f6dd3a5",
}


def path(value):
    result = Path(value)
    return result if result.is_absolute() else ROOT / result


def unwrap(value):
    if type(value) is dict and "response" in value:
        value = value["response"]
    return value["data"] if type(value) is dict and "code" in value and "data" in value else value


def validate_native_handoff(frozen, result, frames):
    plan = frozen["scenario"]["authoringPlan"]
    specs = {row["id"]: row for row in plan["document"]["actors"]}
    vehicles = {aid for aid, row in specs.items() if row["kind"] == "vehicle"}
    neutral = sorted(aid for aid in vehicles if specs[aid]["speedMps"] > 0)
    assert neutral == [NPC] and specs[EGO]["speedMps"] == 0 and specs[NPC]["speedMps"] == 2
    preparation = result["authoringPreparation"]
    assert preparation["planHash"] == plan_hash(plan)
    policy = {
        "contractVersion": "aw-hil.native-initial-velocity/1",
        "strategy": "confirmed-native-neutral-one-shot-prephysics-target",
        "neutralVehicleIds": neutral, "requestedSpeedChanged": False,
        "physicsParametersWritten": False, "constantVelocityOverride": False,
        "firstInputSnapshot": "final-preparation-snapshot-neutral-for-listed-actors",
        "firstFormalControl": "automatic", "automaticReadback": "first-input-frame+1",
    }
    assert preparation["initialVelocityPolicy"] == policy
    assert preparation["readbackTolerances"]["initialSpeedMps"] == .05
    steps = preparation["preparationSteps"]
    assert len(steps) >= 5 and all(row["formalExamFrame"] is False for row in steps)
    settling, release, initial = steps[:-2], steps[-2], steps[-1]
    assert all(row["phase"] == "native-defaults-braked-settling" for row in settling)
    assert [row["consecutiveStableFrames"] for row in settling[-3:]] == [1, 2, 3]
    assert all(all(speed <= .05 for speed in row["speedMps"].values()) for row in settling[-3:])
    assert release["phase"] == "initial-vehicle-controls-released" and release["nativeControlReadbackConfirmed"] is True
    assert release["inputFrameId"] == settling[-1]["frameId"]
    assert initial["phase"] == "initial-speed-readback" and initial["complete"] is True
    assert initial["readbackTolerances"] == {"initialSpeedMps": .05} and initial["initialVelocityPolicy"] == policy
    for previous, following in zip(steps, steps[1:]):
        assert following["frameId"] == previous["frameId"] + 1
        assert math.isclose(following["simTimeSec"] - previous["simTimeSec"], .05, abs_tol=1e-6)
    assert preparation["frame"] == initial["frameId"] == frames[0]["frameId"]
    assert preparation["simulationTime"] == initial["simTimeSec"] == frames[0]["simTimeSec"]
    native_ids = {row["actorId"]: row["nativeActorId"] for row in preparation["actors"]}
    assert set(release["controls"]) == set(initial["actors"]) == vehicles
    for aid in vehicles:
        released, measured = release["controls"][aid], initial["actors"][aid]
        assert released["matched"] is True and released["nativeActorId"] == measured["nativeActorId"] == native_ids[aid]
        assert all(released["requested"][key] == released["observed"][key] for key in released["comparisonFields"])
        assert measured["requestedSpeedMps"] == specs[aid]["speedMps"]
        state = measured["observed"]
        speed = math.sqrt(sum(state[key] ** 2 for key in ("vx", "vy", "vz")))
        assert math.isclose(speed, state["speedMps"], rel_tol=0, abs_tol=1e-12)
        assert measured["withinInitialSpeedTolerance"] is True and abs(speed - specs[aid]["speedMps"]) <= .05
        for control in (released["observed"], measured["nativeControl"]):
            assert all(control[key] == 0 for key in ("throttle", "brake", "steer"))
            assert control["hand_brake"] is control["reverse"] is False
            if aid in neutral:
                assert control["manual_gear_shift"] is True and type(control["gear"]) is int and control["gear"] == 0
            else:
                assert control["manual_gear_shift"] is False and type(control["gear"]) is int
        if aid in neutral:
            assert measured["nativeNeutralConfirmed"] is True
        else:
            assert "nativeNeutralConfirmed" not in measured
    first = frames[0]
    authored = first["authoringFrame"]
    assert authored["frame"] == first["frameId"] + 1 and authored["step"] == 1
    handoff = authored["initialVelocityAutomaticHandoff"]
    assert handoff["contractVersion"] == "aw-hil.native-initial-velocity-handoff/1"
    assert handoff["inputFrameId"] == first["frameId"] and handoff["readbackFrameId"] == authored["frame"]
    assert handoff["simTimeSec"] == authored["simulationTime"]
    assert handoff["neutralVehicleIds"] == neutral and handoff["complete"] is True
    assert handoff["source"] == "native-get-control-after-first-formal-advance" and set(handoff["actors"]) == vehicles
    for aid, row in handoff["actors"].items():
        assert row["nativeActorId"] == native_ids[aid]
        assert row["requestedManualGearShift"] is False and row["automaticConfirmed"] is True
        assert row["observed"]["manual_gear_shift"] is False and type(row["observed"]["gear"]) is int
    actual_ego = handoff["actors"][EGO]["observed"]
    for key, requested in first["vehicles"][0]["control"].items():
        assert math.isclose(actual_ego[key] * (-1 if key == "steer" else 1), requested, abs_tol=1e-5)
    assert all("initialVelocityAutomaticHandoff" not in row["authoringFrame"] for row in frames[1:])


def pending_npc_script_execution(frozen, result, frames):
    # Must bind archived route/action to this exact NPC UUID and immutable event:
    # time>=1s -> set-speed0, actual trigger/start/finish frames and native motion,
    # never ego trajectory control; preparation event records cannot fill gaps.
    raise AssertionError("pending: actual same-Run NPC route/time1/set-speed0 execution evidence shape")


def pending_browser_playback_checks(input_record, run_records):
    # Require ordinary operator login/save/publish/freeze/start/evaluation/archive
    # and actual playable visual replay, full 0..99 play, matching seals/frame
    # refs, manual screenshot/DOM review and all page offsets. JSON index alone
    # and a previous-gap replay report with different Run IDs cannot pass.
    raise AssertionError("pending: actual ordinary-user two-Run visual playback and screenshot review")


def check_core(entry, original_frozen, published):
    archive_root = ROOT / "modules/data_storage/services/archive-service/data/exam"
    platform = ROOT / "modules/platform/services/platform-api/data/management/exam"
    run_id, task_id = entry["runId"], entry["taskId"]
    assert run_id not in FAILED_RUNS
    directory = archive_root / run_id
    frozen, seal = read(directory / "frozen.json"), read(directory / "sealed.json")
    task = read(platform / "tasks" / (task_id + ".json"))
    run = read(platform / "runs" / (run_id + ".json"))
    assert run["ownerId"] == task["ownerId"] == USER and run["taskId"] == task_id
    assert task["frozen"] == frozen and frozen["runId"] == run_id and frozen["taskId"] == task_id
    assert task["scene"]["sourceKind"] == "editor-carla-official"
    assert task["scenarioId"] == SID and task["scenarioVersionId"] == VID
    strip = lambda value: {k: v for k, v in value.items() if k not in {"runId", "taskId"}}
    assert strip(frozen) == strip(original_frozen), "frozen conditions changed to obtain a pass"
    assert frozen["frameCount"] == 100 and frozen["determinism"]["seed"] == 29001
    plan = frozen["scenario"]["authoringPlan"]
    document = read_document(published["snapshot"]).model_dump(mode="json", exclude_none=True)
    assert plan["scenarioId"] == SID and plan["scenarioVersionId"] == VID
    assert plan["document"] == document and plan["documentSha256"] == sha(document)
    assert document["provenance"]["sourceSha256"] == sha(plan["nativeSource"])
    assert {a["id"] for a in document["actors"]} == {EGO, NPC}
    assert all(a["assetId"] == "carla-native-" + a["assetDigest"] and a["assetVersion"] == 1 for a in document["actors"])
    files = sorted((directory / "frames").glob("*.json"))
    frames = [read(p) for p in files]
    assert len(frames) == 100 and seal["result"]["status"] == "completed" and seal["result"]["frames"] == 100
    assert seal["frozenSha256"] == sha(frozen)
    assert seal["frames"] == [{"frameId": f["frameId"], "sha256": file_sha(p)} for f, p in zip(frames, files)]
    assert all(sha(frame) == ref["sha256"] for frame, ref in zip(frames, seal["frames"]))
    objects = {row["id"]: row for row in frozen["objects"]}
    previous = None
    for index, frame in enumerate(frames):
        assert frame["runId"] == run_id and frame["frameId"] == frames[0]["frameId"] + index
        assert math.isclose(frame["simTimeSec"] - frames[0]["simTimeSec"], index * .05, abs_tol=1e-6)
        assert len(frame["vehicles"]) == 1 and frame["vehicles"][0]["vehicleId"] == EGO
        vehicle = frame["vehicles"][0]
        truth = vehicle["groundTruth"]
        if previous is not None: validate_safety_continuity(previous, truth)
        previous = truth
        safety = frozen["safetyObservation"]
        geometry = validate_geometry_observation_v2(truth["coverage"]["geometry"], safety, {**truth, "worldId": frame["worldId"]})
        assert geometry["frameReceipt"]["complete"] is True
        assert all(obb_overlap_3d(p["egoBox"], p["participantBox"], tolerance=safety["geometry"]["overlapToleranceM"])["overlap"] is p["overlap"] for p in geometry["overlaps"])
        assert vehicle["exchanges"]
        for exchange in vehicle["exchanges"]:
            obj = objects[exchange["algorithmId"]]
            request, output = exchange["input"], exchange["output"]
            assert no_ground_truth(request) is None
            validate_input_frame(request, obj["type"], obj["selectedInputs"])
            validate_output(output, request, obj["type"])
            assert request["frameId"] == frame["frameId"] and request["runId"] == run_id and request["vehicleId"] == EGO
            assert output["control"] == vehicle["control"]
        assert vehicle["controlReadback"]["nativeFrameId"] == frame["frameId"] + 1
        assert all(vehicle["controlReadback"][key] == value for key, value in vehicle["control"].items())
    final = evaluate_exam(frozen, frames, events=seal["events"], incidents=seal["incidents"])
    ui = unwrap(read(path(entry["evaluationUiPath"])))
    ref = ui["evaluationReference"]
    revision = read(platform / "evaluation-revisions" / run_id / (ref["revisionId"] + ".json"))
    assert final == revision["evaluation"] == {k: v for k, v in ui.items() if k != "evaluationReference"}
    assert final["verdict"] == "passed", "a completed but failed/inconclusive evaluation is not accepted"
    assert sha(final) == revision["sha256"] == ref["revisionId"]
    manifest = unwrap(read(path(entry["manifestUiPath"])))
    assert manifest["archive"] == {**seal, "frozen": frozen} and manifest["sealSha256"] == sha(seal)
    pages = [unwrap(read(path(p))) for p in entry["replayPagePaths"]]
    assert [p["offset"] for p in pages] == list(range(0, 100, 8))
    assert all(p["runId"] == run_id and p["sealSha256"] == sha(seal) and p["timeline"] == frames[p["offset"]:p["nextOffset"]] for p in pages)
    assert unwrap(read(path(entry["taskUiPath"]))) == task
    status = unwrap(read(path(entry["statusUiPath"])))
    assert all(status[key] == value for key, value in seal["result"].items())
    claim = read(archive_root / ".execution/claims" / (run_id + ".json"))
    release = read(archive_root / ".execution/releases" / (run_id + ".json"))
    assert release["claimSha256"] == sha(claim) and release["sealSha256"] == sha(seal) and release["cleanupConfirmed"] is True
    validate_native_handoff(frozen, seal["result"], frames)
    pending_npc_script_execution(frozen, seal["result"], frames)
    return {"runId": run_id, "frozen": frozen, "frames": frames, "seal": seal}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, help="Actual post-Run evidence index; do not supply fixtures")
    index = read(path(parser.parse_args().evidence))
    scene = read(path(index["scenePath"]))
    published = next(v for v in scene["versions"] if v["id"] == VID)
    v1_before = unwrap(read(path(index["v1BeforeResponsePath"])))
    assert next(v for v in scene["versions"] if v["id"] == v1_before["id"]) == v1_before
    baseline = read(path(index["baselineFrozenPath"]))
    assert baseline["runId"] in FAILED_RUNS
    assert len(index["runs"]) == 2 and len({r["runId"] for r in index["runs"]}) == 2
    records = [check_core(entry, baseline, published) for entry in index["runs"]]
    assert [physical_projection(frame) for frame in records[0]["frames"]] == [physical_projection(frame) for frame in records[1]["frames"]]
    pending_browser_playback_checks(index, records)
    raise AssertionError("skeleton has not been promoted for formal auditing; no acceptance output is implemented")


if __name__ == "__main__": main()
