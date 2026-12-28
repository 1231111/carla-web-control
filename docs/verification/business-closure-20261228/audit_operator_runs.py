"""Read-only native evidence audit; only writes its own independent report."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "modules/platform/services/platform-api"))
from cluster_runtime.exam_contracts import no_ground_truth, validate_input_frame, validate_output
from cluster_runtime.safety_observation import (
    SafetyVerdictTrace, validate_geometry_observation_v2, validate_safety_continuity,
    validate_safety_plan, obb_overlap_3d, validate_safety_event,
)
from modules.platform.modules.evaluation.domain.exam_evaluation import evaluate_exam

BASE = Path(__file__).resolve().parent
BROWSER = BASE / "browser"
ARCHIVE = ROOT / "modules/data_storage/services/archive-service/data/exam"
PLATFORM = ROOT / "modules/platform/services/platform-api/data/management/exam"


def read(path):
    return json.loads(path.read_bytes())


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf8")


def sha(value):
    return hashlib.sha256(raw(value)).hexdigest()


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unwrap(value):
    value = value.get("response", value)
    return value.get("data", value)


def snapshot(paths):
    return {str(path.relative_to(ROOT)): file_sha(path) for path in sorted(set(paths))}


def normalized(value):
    if isinstance(value, dict):
        excluded = {"frameId", "simTimeSec", "worldId", "nativeActorId", "nativeActorIds",
                    "actorId", "otherActorId", "nativeFrameId"}
        return {key: normalized(item) for key, item in value.items() if key not in excluded}
    if isinstance(value, list):
        return [normalized(item) for item in value]
    return value


def physical_projection(frame):
    return [{"vehicleId": row["vehicleId"], "ego": row["groundTruth"]["ego"],
             "control": row["control"], "controlReadback": normalized(row["controlReadback"]),
             "geometry": normalized({key: row["groundTruth"]["coverage"]["geometry"][key]
                                     for key in ("bboxPolicy", "egoBox", "overlaps")})}
            for row in frame["vehicles"]]


def compare_physics(left, right):
    mismatch = []
    for index, (a, b) in enumerate(zip(left, right)):
        if physical_projection(a) != physical_projection(b): mismatch.append(index + 1)
    return {"comparedFrames": min(len(left), len(right)), "exactNormalizedPhysicalEquality": not mismatch,
            "mismatchedRelativeFrames": mismatch,
            "normalization": "Only absolute frame/time/world/native actor identities removed; raw OBB centers/axes/halfExtents/SAT, ego pose and control values retained."}


def audit():
    summaries = read(BROWSER / "three-run-ui-summary.json")
    login = read(BASE / "operator-login-ui.json")
    screenshots = read(BROWSER / "screenshot-index.json")
    network = read(BROWSER / "ui-network-evidence.json")
    user = login["user"]
    assert user["role"] == "operator" and user["id"] != "admin"
    expected = {"zero80": ("zero", 80, "passed", "passed"),
                "known-drop108": ("drop", 108, "inconclusive", "blocked"),
                "within-grace-late108": ("late", 108, "failed", "failed")}
    result = {"contractVersion": "aw-hil.operator-formal-independent-review/1",
              "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
              "mode": "Read-only immutable local evidence and captured real browser responses; no service/world/account/browser operations.",
              "productionAccepted": False, "gap2Accepted": False,
              "acceptanceBoundary": "Three Run physics/evaluation/ownership/index audit only; playable visual replay screenshots remain second-stage acceptance.",
              "platformUserId": user["id"], "platformRole": user["role"], "runs": [], "errors": []}
    all_paths, timelines, raw_events = [], {}, {}
    for summary in summaries:
        kind, count, verdict, scene_verdict = expected[summary["kind"]]
        run_id, task_id = summary["runId"], summary["taskId"]
        directory = ARCHIVE / run_id
        paths = list(directory.rglob("*"))
        paths = [path for path in paths if path.is_file()]
        frozen = read(directory / "frozen.json")
        seal = read(directory / "sealed.json")
        files = sorted((directory / "frames").glob("*.json"))
        frames = [read(path) for path in files]
        task_path = PLATFORM / "tasks" / (task_id + ".json")
        run_path = PLATFORM / "runs" / (run_id + ".json")
        task = read(task_path)
        ui_task = unwrap(read(BROWSER / (kind + "-task.json")))
        ui_status = unwrap(read(BROWSER / (kind + "-status.json")))
        evaluation = read(BROWSER / (kind + "-evaluation-ui.json"))
        reference = evaluation["evaluationReference"]
        revision_path = PLATFORM / "evaluation-revisions" / run_id / (reference["revisionId"] + ".json")
        revision = read(revision_path)
        assert revision["ownerId"] == user["id"] and revision["runId"] == run_id
        scene_path = PLATFORM / "official-scenes" / (task["scenarioId"] + ".json")
        scene = read(scene_path)
        claim_path = ARCHIVE / ".execution/claims" / (run_id + ".json")
        release_path = ARCHIVE / ".execution/releases" / (run_id + ".json")
        claim, release = read(claim_path), read(release_path)
        evidence_paths = paths + [task_path, run_path, revision_path, scene_path, claim_path, release_path]
        before = snapshot(evidence_paths)
        all_paths.extend(evidence_paths)
        assert task == ui_task and task["frozen"] == frozen
        assert task["ownerId"] == read(run_path)["ownerId"] == scene["ownerId"] == user["id"]
        assert seal["runId"] == frozen["runId"] == run_id and frozen["taskId"] == task_id
        assert sha(frozen) == seal["frozenSha256"] == claim["frozenSha256"]
        assert file_sha(directory / "sealed.json") == sha(seal) == summary["seal"]
        assert len(files) == len(frames) == count == frozen["frameCount"] == seal["result"]["frames"]
        assert seal["productionAccepted"] is False and task["productionAccepted"] is False
        assert seal["result"]["cleanup"]["confirmed"] is True
        assert seal["result"]["worldRestoration"]["confirmed"] is True
        assert claim["executionId"] == seal["result"]["executionId"] == release["executionId"]
        assert release["sealSha256"] == summary["seal"] and release["claimSha256"] == sha(claim)
        assert ui_status["executionReceipt"]["result"] == seal["result"]
        assert ui_status["executionReceipt"]["released"] is True
        assert frozen["determinism"]["seed"] == 29001
        de = seal["result"]["determinismEvidence"]
        assert de["seed"] == 29001 and de["python"]["applied"] is True and de["numpy"]["applied"] is True
        assert de["clock"] == {"synchronousMode": True, "fixedDeltaSeconds": .05}
        assert scene["versionId"] == frozen["scenario"]["versionId"]
        assert scene["plan"] == frozen["scenario"]["authoringPlan"]
        assert sha(scene["plan"]) == scene["sha256"]
        assert seal["frames"] == [{"frameId": frame["frameId"], "sha256": sha(frame)} for frame in frames]
        assert all(file_sha(path) == entry["sha256"] for path, entry in zip(files, seal["frames"]))
        assert seal.get("incidents", []) == [read(path) for path in sorted((directory / "incidents").glob("*.json"))]
        assert seal.get("events", []) == [read(path) for path in sorted((directory / "events").glob("*.json"))]
        previous = {}; overlap_count = receipt_count = exchange_count = 0
        diagnostics, delivered, callbacks = [], [], {}
        trace = SafetyVerdictTrace(frozen)
        safety = frozen["safetyObservation"]
        validate_safety_plan(safety, scene_actors=frozen["scenario"]["actors"], tested_vehicle_ids=["ego"])
        mandatory = [source["sourceId"] for source in safety["expectedSources"] if source["kind"] != "collision"]
        mandatory += [pair["sourceId"] for pair in safety["geometry"]["expectedPairs"]]
        objects = {obj["id"]: obj for obj in frozen["objects"]}
        for index, frame in enumerate(frames):
            assert frame["frameId"] == frames[0]["frameId"] + index
            assert math.isclose(frame["simTimeSec"] - frames[0]["simTimeSec"], index * .05, abs_tol=1e-6)
            assert frame["runId"] == run_id and frame["worldId"] == claim["worldId"]
            original = {key: item for key, item in frame.items() if key != "safetyVerdictCheckpoint"}
            assert frame["safetyVerdictCheckpoint"] == trace.observe(original)
            for row in frame["vehicles"]:
                truth = row["groundTruth"]
                identity = row["vehicleId"]
                if identity in previous: validate_safety_continuity(previous[identity], truth)
                previous[identity] = truth
                geometry = validate_geometry_observation_v2(truth["coverage"]["geometry"], safety,
                    {**truth, "worldId": frame["worldId"]})
                receipt = geometry["frameReceipt"]
                assert receipt["expectedSources"] == mandatory and receipt["complete"] is True
                assert receipt["missingSources"] == [] and receipt["receivedCount"] == len(mandatory)
                receipt_count += 1
                for pair in geometry["overlaps"]:
                    a, b = pair["egoBox"], pair["participantBox"]
                    recomputed = obb_overlap_3d(a, b, tolerance=safety["geometry"]["overlapToleranceM"])
                    assert recomputed["overlap"] is pair["overlap"]
                    overlap_count += int(pair["overlap"])
                direct = truth["collisions"]
                delivered.extend(direct)
                anomalies = truth["coverage"]["collision"]["receipt"]["anomalies"]
                diagnostics.extend(anomalies)
                for event in direct + [a["event"] for a in anomalies if a.get("event")]:
                    validate_safety_event(event)
                    channel = event["channelDelivery"]
                    assert sha(channel["rawEvent"]) == channel["payloadSha256"]
                    callbacks[(event["sourceId"], event["sequence"])] = channel["rawEvent"]
                for exchange in row["exchanges"]:
                    obj = objects[exchange["algorithmId"]]
                    request, output = exchange["input"], exchange["output"]
                    assert no_ground_truth(request) is None
                    validate_input_frame(request, obj["type"], obj["selectedInputs"])
                    validate_output(output, request, obj["type"])
                    assert request["frameId"] == frame["frameId"] and request["runId"] == run_id
                    assert output["control"] == row["control"]
                    exchange_count += 1
                assert row["controlReadback"]["nativeFrameId"] == frame["frameId"] + 1
                assert {key: row["controlReadback"][key] for key in row["control"]} == row["control"]
        evaluated = evaluate_exam(frozen, frames, events=seal.get("events", []), incidents=seal.get("incidents", []))
        ui_without_reference = {key: item for key, item in evaluation.items() if key != "evaluationReference"}
        assert evaluated == ui_without_reference == revision["evaluation"]
        assert sha(evaluated) == reference["revisionId"] == reference["sha256"] == revision["sha256"]
        assert evaluation["verdict"] == verdict and evaluation["sceneVerdict"] == scene_verdict
        page_records = []
        for page_path in sorted(BROWSER.glob(kind + "-replay-page-*.json")):
            payload = read(page_path); manifest, page = payload["manifest"], payload["page"]
            assert manifest["runId"] == page["runId"] == run_id
            assert manifest["sealSha256"] == page["sealSha256"] == summary["seal"]
            assert manifest["archive"] == {**seal, "frozen": frozen}
            assert manifest["frameCount"] == page["frameCount"] == count
            start, end = page["offset"], page["nextOffset"]
            assert page["timeline"] == frames[start:end] and end == start + len(page["timeline"])
            assert page["done"] is (end == count)
            page_records.append({"path": str(page_path.relative_to(ROOT)), "offset": start, "nextOffset": end,
                                 "frameIds": [frame["frameId"] for frame in page["timeline"]], "sha256": file_sha(page_path)})
        if kind != "zero":
            assert [entry["offset"] for entry in page_records] == list(range(0, count, 8))
            assert sum(entry["nextOffset"] - entry["offset"] for entry in page_records) == count
        else:
            assert [entry["offset"] for entry in page_records] == [0, 8]
        archive_ui = read(BROWSER / (kind + "-archive-ui.json"))
        assert archive_ui["manifest"]["archive"] == {**seal, "frozen": frozen}
        assert archive_ui["page"]["timeline"] == frames[:8]
        start_posts = [entry for entry in network if entry["method"] == "POST" and entry["path"] == f"/api/v1/exam/tasks/{task_id}/start"]
        assert len(start_posts) == 1 and start_posts[0]["status"] == 200
        assert unwrap(start_posts[0])["runId"] == run_id
        freeze_posts = [entry for entry in network if entry["method"] == "POST" and entry["path"] == "/api/v1/exam/tasks" and unwrap(entry).get("runId") == run_id]
        assert len(freeze_posts) == 1 and freeze_posts[0]["status"] == 200
        assert freeze_posts[0] == read(BROWSER / (kind + "-task.json"))
        shots = [entry for entry in screenshots if entry.get("runId") == run_id]
        assert shots and all(entry["platformRole"] == "operator" and entry["platformUserId"] == user["id"] for entry in shots)
        for shot in shots:
            path = Path(shot["path"])
            assert path.is_file()
        after = snapshot(evidence_paths)
        assert before == after
        timelines[kind], raw_events[kind] = frames, list(callbacks.values())
        safety_result = evaluation["safetyObservation"]["vehicles"][0]
        assert overlap_count == safety_result["geometryOverlapCount"] == 0
        assert safety["geometry"]["inflationFactor"] == 1.0 and safety["geometry"]["overlapToleranceM"] == 1e-7
        if kind == "zero":
            assert not callbacks and not diagnostics and safety_result["complete"] is True
        elif kind == "drop":
            assert safety_result["observedEventCount"] == 0 and safety_result["eventDiagnostics"]["missing"] == 1
            assert seal["result"]["observationFaultEvidence"]["injectedEventCount"] == 1
            assert len(diagnostics) == 1 and diagnostics[0]["event"]["channelDelivery"]["disposition"] == "dropped"
        else:
            assert safety_result["observedEventCount"] == 1 and safety_result["eventDiagnostics"]["late"] == 1
            assert safety_result["eventDiagnostics"]["withinGrace"] == 1 and safety_result["eventDiagnostics"]["graceExceeded"] == 0
            transition, = evaluation["safetyVerdictTrace"]["transitionRefs"]
            event_ref, = transition["eventRefs"]
            assert event_ref["eventFrameId"] == 1603136657 and event_ref["receivedAtFrameId"] == transition["frameId"] == 1603136658
            assert event_ref["graceThroughFrameId"] == 1603136659 and event_ref["withinGrace"] is True
            by_id = {frame["frameId"]: frame["safetyVerdictCheckpoint"] for frame in frames}
            assert by_id[1603136657]["vehicles"][0]["collisionVerdict"] == "no-collision-observed"
            assert by_id[1603136658]["vehicles"][0]["collisionVerdict"] == "failed"
        result["runs"].append({"kind": kind, "runId": run_id, "taskId": task_id, "ownerId": task["ownerId"],
            "sceneId": task["scenarioId"], "sceneVersionId": task["scenarioVersionId"], "objects": frozen["objects"],
            "seed": 29001, "determinismEvidence": de, "frameCount": count,
            "firstFrameId": frames[0]["frameId"], "lastFrameId": frames[-1]["frameId"],
            "frozenSha256": sha(frozen), "sealSha256": summary["seal"], "executionId": claim["executionId"],
            "released": True, "geometryOverlapCount": overlap_count, "mandatoryCompleteReceipts": receipt_count,
            "algorithmExchangesWithoutGroundTruth": exchange_count, "uniqueNativeRawCallbacks": len(callbacks),
            "nativeRawCallbacks": list(callbacks.values()),
            "deliveryDiagnostics": [{"kind": a["kind"], "eventFrameId": a["eventFrameId"],
                "receivedAtFrameId": a["receivedAtFrameId"], "reason": a["reason"],
                "channelDelivery": a["event"]["channelDelivery"] if a.get("event") else None} for a in diagnostics],
            "overallVerdict": evaluation["verdict"], "sceneVerdict": evaluation["sceneVerdict"],
            "algorithmVerdict": evaluation["algorithmVerdict"], "safety": safety_result,
            "evaluationRevision": reference, "evaluationRecomputedExact": True,
            "safetyTransitions": evaluation["safetyVerdictTrace"]["transitionRefs"],
            "archiveDirectory": str(directory.relative_to(ROOT)), "frameFileSha256Verified": count,
            "capturedReplayPages": page_records, "replayUiCoverage": "full-index" if kind != "zero" else "first-two-index-pages",
            "visualPlaybackAccepted": False,
            "screenshots": [{**entry, "sha256": file_sha(Path(entry["path"]))} for entry in shots],
            "immutableEvidenceUnchangedDuringAudit": True, "physicalFileSha256": before})
    result["dropVsLatePhysicalComparison"] = compare_physics(timelines["drop"], timelines["late"])
    assert result["dropVsLatePhysicalComparison"]["exactNormalizedPhysicalEquality"]
    assert len(raw_events["drop"]) == len(raw_events["late"]) == 1
    def event_identity(event, first):
        return {"relativeFrame": event["frameId"] - first + 1, "sourceId": event["sourceId"],
                "sequence": event["sequence"], "otherActorId": event["otherActorId"],
                "impulse": event["impulse"], "completeness": event["completeness"]}
    left = event_identity(raw_events["drop"][0], timelines["drop"][0]["frameId"])
    right = event_identity(raw_events["late"][0], timelines["late"][0]["frameId"])
    assert left == right
    result["dropVsLateNativeEventComparison"] = {"equal": True, "normalizedEvent": left,
        "absoluteReceiveFrameAndActorIdentityRemoved": True, "rawPayloadsPreservedSeparately": True}
    prior_path = ROOT / "docs/verification/four-gaps-20261225/gap2-final/late-flip-108-archive.json"
    prior = unwrap(read(prior_path)); prior = prior.get("body", {}).get("data", prior)
    comparison = compare_physics(timelines["late"], prior["timeline"])
    comparison.update({"priorRunId": prior["runId"], "priorSceneVersionId": prior["frozen"]["scenario"]["versionId"],
                       "priorSeed": prior["frozen"]["determinism"]["seed"],
                       "scope": "Physical normalized trajectory comparison only; different published scene versions are not claimed identical frozen tasks."})
    result["priorStatic108Comparison"] = comparison
    published_ui = unwrap(read(BROWSER / "published-scene.json"))
    assert published_ui["ownerId"] == user["id"]
    published_capture = read(BROWSER / "published-scene.json")
    assert published_capture["request"]["document"] == read(BASE / "official-static-contact-scene.json")
    result["operatorUiPublishedScene"] = {"scenarioId": published_ui["scenarioId"], "versionId": published_ui["versionId"],
        "ownerId": published_ui["ownerId"], "sha256": published_ui["sha256"]}
    all_screenshots = []
    for entry in screenshots:
        path = Path(entry["path"])
        all_screenshots.append({**entry, "sha256": file_sha(path)})
    result["screenshotIndex"] = all_screenshots
    result["networkRequests"] = len(network)
    denied = [entry for entry in network if entry["status"] == 403]
    assert denied and any("考试记录属于其他用户" in json.dumps(entry, ensure_ascii=False) for entry in denied)
    result["foreignPrivateRunReadDenied"] = [{"method": entry["method"], "path": entry["path"], "status": entry["status"]} for entry in denied]
    result["screenshotsVisuallyInspected"] = ["03-operator-identity.png", "09-zero-evaluation.png",
        "16-drop-evaluation.png", "23-late-evaluation.png", "28-operator-private-run-denied.png"]
    result["physicallyVerifiedFrames"] = sum(len(frames) for frames in timelines.values())
    result["result"] = "passed-with-visual-playback-acceptance-pending"
    result["sourceSha256"] = {str(path.relative_to(ROOT)): file_sha(path) for path in [
        ROOT / "cluster_runtime/safety_observation.py",
        ROOT / "modules/platform/services/platform-api/modules/platform/modules/evaluation/domain/exam_evaluation.py",
        ROOT / "modules/platform/services/platform-api/modules/platform/modules/evaluation/domain/script_evaluation.py"]}
    (BASE / "operator-three-run-independent-review.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(json.dumps({"result": result["result"], "runs": [{key: row[key] for key in ["kind", "runId", "frameCount", "overallVerdict", "sceneVerdict", "uniqueNativeRawCallbacks"]} for row in result["runs"]],
                      "physicalComparison": result["dropVsLatePhysicalComparison"], "priorComparison": comparison}, ensure_ascii=False))


if __name__ == "__main__":
    audit()
