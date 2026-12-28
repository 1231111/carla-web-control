"""Read-only third actual failure audit. No further candidate experiments."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path

from audit_preparation_failed_run import read, sha, file_sha
from modules.platform.modules.evaluation.domain.exam_evaluation import evaluate_exam
from modules.platform.modules.tasks.domain.exam_tasks import verify_archive
from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import plan_hash

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
RUN = "178474f0-f7e7-452c-aeb3-3d098f6dd3a5"
PRIOR = "ee983772-57ad-485a-a563-917299097c24"
FIRST = "650a0395-3c30-423c-8ee8-f9212c84c278"
SID = "b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a"
VID = "e6135ba9-d178-4963-81f5-49f6ccae6ade"
EGO = "actor-e63415dd-2e35-4047-8819-84c5160c3373"
NPC = "actor-9ac5caca-4f2b-49b9-87aa-1fd9ff3ac10a"
USER = "06cadef7-d9c3-4ee1-99dc-3c30e00c5a56"


def main():
    archive = ROOT / "modules/data_storage/services/archive-service/data/exam"
    platform = ROOT / "modules/platform/services/platform-api/data/management/exam"
    directory = archive / RUN
    frozen, seal = read(directory / "frozen.json"), read(directory / "sealed.json")
    task_id = frozen["taskId"]
    task_path, run_path = platform / "tasks" / (task_id + ".json"), platform / "runs" / (RUN + ".json")
    claim_path, release_path = (archive / (".execution/" + kind) / (RUN + ".json") for kind in ("claims", "releases"))
    task, run, claim, release = map(read, (task_path, run_path, claim_path, release_path))
    paths = [p for p in directory.rglob("*") if p.is_file()] + [task_path, run_path, claim_path, release_path]
    protected = {str(p.relative_to(ROOT)): file_sha(p) for p in paths}
    result, plan = seal["result"], frozen["scenario"]["authoringPlan"]
    assert frozen["runId"] == seal["runId"] == result["runId"] == run["id"] == RUN
    assert task["id"] == run["taskId"] == task_id == "2c443321-b45f-4f48-b814-8e4868934042"
    assert task["ownerId"] == run["ownerId"] == USER and task["frozen"] == frozen
    assert sha(frozen) == seal["frozenSha256"] == file_sha(directory / "frozen.json")
    assert result["status"] == "failed" and result["frames"] == 0 and frozen["frameCount"] == 100
    assert seal["frames"] == seal["events"] == [] and not list((directory / "frames").glob("*.json"))
    assert len(seal["incidents"]) == 1 and seal["incidents"][0]["reason"] == result["reason"]
    assert seal["incidents"] == [read(p) for p in sorted((directory / "incidents").glob("*.json"))]
    assert "authoringPreparation" not in result and "authoringAutomaticHandoffFailure" not in result
    assert "原生初速度回读与冻结场景不一致" in result["reason"]
    verify_archive({**seal, "frozen": frozen, "timeline": []})
    prior_frozen, first_frozen = (read(archive / run_id / "frozen.json") for run_id in (PRIOR, FIRST))
    normalize = lambda value: {key: item for key, item in value.items() if key not in {"runId", "taskId"}}
    assert normalize(frozen) == normalize(prior_frozen) == normalize(first_frozen)
    assert plan["scenarioId"] == SID and plan["scenarioVersionId"] == VID
    assert frozen["determinism"]["seed"] == result["determinismEvidence"]["seed"] == 29001
    assert result["determinismEvidence"]["python"]["applied"] is result["determinismEvidence"]["numpy"]["applied"] is True
    failure = result["authoringPreparationFailure"]
    assert failure["ready"] is False and failure["requestedDocumentChanged"] is False and failure["planHash"] == plan_hash(plan)
    steps = failure["preparationSteps"]
    assert len(steps) == 22 and all(row["formalExamFrame"] is False for row in steps)
    settling, released, initial = steps[:-2], steps[-2], steps[-1]
    assert len(settling) == 20 and all(row["phase"] == "native-defaults-braked-settling" for row in settling)
    assert [row["consecutiveStableFrames"] for row in settling[-3:]] == [1, 2, 3]
    assert all(all(speed <= .05 for speed in row["speedMps"].values()) for row in settling[-3:])
    for previous, following in zip(steps, steps[1:]):
        assert following["frameId"] == previous["frameId"] + 1
        assert math.isclose(following["simTimeSec"] - previous["simTimeSec"], .05, abs_tol=1e-6)
    assert released["phase"] == "initial-vehicle-controls-released" and released["nativeControlReadbackConfirmed"] is True
    assert released["inputFrameId"] == settling[-1]["frameId"] == 1692815533
    assert released["frameId"] == 1692815534 and initial["frameId"] == 1692815535
    assert initial["phase"] == "initial-speed-readback" and initial["complete"] is False
    assert initial["readbackTolerances"] == {"initialSpeedMps": .05}
    assert initial["initialVelocityPolicy"]["neutralVehicleIds"] == [NPC]
    assert initial["initialVelocityPolicy"]["requestedSpeedChanged"] is False
    assert initial["initialVelocityPolicy"]["physicsParametersWritten"] is False
    assert initial["initialVelocityPolicy"]["constantVelocityOverride"] is False
    assert set(released["controls"]) == set(initial["actors"]) == {EGO, NPC}
    for aid, measured in initial["actors"].items():
        row = released["controls"][aid]
        assert row["matched"] is True and row["requested"] == row["observed"]
        assert row["nativeActorId"] == measured["nativeActorId"] == (197 if aid == NPC else 195)
        assert all(row["observed"][key] == measured["nativeControl"][key] == 0 for key in ("throttle", "brake", "steer"))
        for control in (row["observed"], measured["nativeControl"]):
            assert control["hand_brake"] is control["reverse"] is False
            assert control["manual_gear_shift"] is (aid == NPC) and type(control["gear"]) is int and control["gear"] == 0
        speed = math.sqrt(sum(measured["observed"][key] ** 2 for key in ("vx", "vy", "vz")))
        assert math.isclose(speed, measured["observed"]["speedMps"], rel_tol=0, abs_tol=1e-12)
        assert measured["withinInitialSpeedTolerance"] is (abs(speed - measured["requestedSpeedMps"]) <= .05)
    npc = initial["actors"][NPC]
    assert npc["nativeNeutralConfirmed"] is True and npc["requestedSpeedMps"] == 2
    assert npc["observed"]["speedMps"] == 1.710071446450532 and npc["withinInitialSpeedTolerance"] is False
    prior_result = read(archive / PRIOR / "sealed.json")["result"]
    prior_npc = prior_result["authoringPreparationFailure"]["preparationSteps"][-1]["actors"][NPC]
    assert npc["observed"] == prior_npc["observed"]
    assert "manual_gear_shift" not in prior_npc["nativeControl"]  # second run cannot retroactively prove its gearbox mode
    cleanup, restoration = result["authoringCleanup"], result["worldRestoration"]
    assert result["cleanup"] == {"confirmed": True, "errors": []}
    assert cleanup["restored"] is cleanup["brakeConfirmed"] is True and cleanup["unknownNativeWrite"] is False and cleanup["errors"] == []
    assert set(cleanup["destroyedActorIds"]) == {195, 197}
    assert [row["frame"] for row in cleanup["cleanupChecks"]] == [1692815540, 1692815541]
    assert all(row["remaining"] == row["inWorldRegistry"] == [] for row in cleanup["cleanupChecks"])
    assert all(row["nativeControlReadbackConfirmed"] is True for row in cleanup["brakeSteps"])
    assert [row["frameId"] for row in cleanup["brakeSteps"]] == list(range(1692815536, 1692815540))
    assert all(row["defaultsRetained"] is True and row["physicsWritten"] is False for row in cleanup["dynamicsRestored"].values())
    assert restoration["confirmed"] is True and restoration["remainingParticipantIds"] == [] and len(restoration["settings"]) == 6
    for row in restoration["settings"].values():
        assert row["matched"] is True and type(row["observed"]) is type(row["requested"]) and row["observed"] == row["requested"]
    assert restoration["settings"]["synchronous_mode"]["observed"] is False and restoration["settings"]["fixed_delta_seconds"]["observed"] is None
    assert claim["runId"] == release["runId"] == RUN and claim["executionId"] == release["executionId"] == result["executionId"]
    assert claim["worldId"] == release["worldId"] == restoration["worldId"] == "14285400470314357154"
    assert claim["frozenSha256"] == release["frozenSha256"] == sha(frozen)
    assert release["claimSha256"] == sha(claim) and release["sealSha256"] == sha(seal) and release["cleanupConfirmed"] is True
    ui = {key: read(BASE / "browser" / ("positive-round3-" + key + ".json")) for key in ("task-data", "status-data", "evaluation-data", "archive-data")}
    assert ui["task-data"] == task and all(ui["status-data"][key] == value for key, value in result.items())
    assert ui["archive-data"]["archive"] == {**seal, "frozen": frozen}
    assert ui["archive-data"]["frameCount"] == 0 and ui["archive-data"]["sealSha256"] == sha(seal)
    pure = evaluate_exam(frozen, [], events=[], incidents=seal["incidents"])
    assert pure["verdict"] == "inconclusive" and pure["metrics"] == pure["frameRefs"] == [] and pure["types"] == {}
    final = {**pure, "status": "failed", "verdict": "failed", "runResult": result}
    evaluation = ui["evaluation-data"]
    assert {key: value for key, value in evaluation.items() if key != "evaluationReference"} == final
    revision_id = evaluation["evaluationReference"]["revisionId"]
    revision_path = platform / "evaluation-revisions" / RUN / (revision_id + ".json")
    revision = read(revision_path)
    assert revision["evaluation"] == final and revision["sha256"] == revision_id == sha(final)
    protected[str(revision_path.relative_to(ROOT))] = file_sha(revision_path)
    screenshots = read(BASE / "browser/screenshot-index.json")
    reviewed = []
    visible = {
        "39-neutral-candidate-round1-failed-verdict": "Full same Run ID, initial-speed failure, overall failed, native timeline missing, scene/algorithm not obtained.",
        "40-neutral-candidate-zero-frame-archive": "Same full Run ID/seal, frameCount0, frames[], page 0-0/0.",
        "41-neutral-candidate-empty-replay-blocked": "Same full Run ID, replay explicitly blocked because sealed frame count empty; no fabricated trajectory.",
    }
    for name, observation in visible.items():
        shot = next(row for row in screenshots if row["name"] == name)
        assert shot["runId"] == RUN and shot["platformUserId"] == USER and shot["platformRole"] == "operator"
        image = Path(shot["path"])
        assert image.is_file()
        reviewed.append({"path": str(image.relative_to(ROOT)), "sha256": file_sha(image), "manuallyViewed": True, "visible": observation})
    baseline_path = BASE / "existing-data-baseline.json"
    baseline = read(baseline_path)
    assert baseline["fileCount"] == len(baseline["files"]) == 326
    old_history = dict(baseline["files"])
    for prior_review in ("preparation-failed-run-independent-review.json", "preparation-failed-round2-independent-review.json", "custom-asset-negative-independent-review.json"):
        record = read(BASE / prior_review)
        old_history.update(record.get("physicalFileSha256", {}))
    for name, expected in old_history.items():
        assert file_sha(ROOT / name) == expected, name
    assert all(file_sha(ROOT / name) == expected for name, expected in protected.items())
    report = {
        "contractVersion": "aw-hil.preparation-failed-round3-independent-review/1",
        "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
        "result": "neutral-confirmed-but-original-speed-gate-failed-before-formal-frames",
        "scope": "Read-only actual archives, captured browser responses and manually viewed screenshots; no service/world/browser/account operation or new candidate research.",
        "runId": RUN, "taskId": task_id, "priorMeasuredFailedRunId": PRIOR, "firstFailedRunId": FIRST,
        "scenarioId": SID, "scenarioVersionId": VID, "platformUserId": USER, "platformRole": "operator",
        "seed": 29001, "frozenConditionsExactlyEqualToBothPriorAfterRemovingRunTaskIds": True,
        "frozenSha256": sha(frozen), "sealSha256": sha(seal), "evaluationRevisionSha256": revision_id,
        "formalFrames": 0, "requestedFormalFrames": 100, "preparationSteps": 22,
        "nativeNeutralReleaseFrameId": released["frameId"], "initialSpeedReadbackFrameId": initial["frameId"],
        "npcNativeNeutralAtBothSamples": True, "requestedNpcSpeedMps": 2.,
        "observedNpcSpeedMps": npc["observed"]["speedMps"], "speedErrorMps": 2. - npc["observed"]["speedMps"],
        "unchangedInitialSpeedToleranceMps": .05, "initialReadbackComplete": False,
        "nativeVelocityComponents": {key: npc["observed"][key] for key in ("vx", "vy", "vz")},
        "priorAndCurrentNativeVelocityComponentsExactlyEqual": True,
        "priorAndCurrentEntireNativeObservedPoseVelocityExactlyEqual": True,
        "nativeNeutralDiagnosticSucceeded": True,
        "candidateNativeValidationPassed": False,
        "candidateOutcome": "Confirmed neutral did not solve the original 2m/s initial-speed gate; run correctly remained failed with zero formal frames. First formal F/F+1 automatic handoff was never reached.",
        "causalLimit": "Engine braking is not an established measured root cause: prior run did not archive gear/manual, and the current confirmed-neutral run has exactly the same velocity components. This comparison does not identify the actual physical/timing cause.",
        "runVerdict": "failed", "pureEvaluatorVerdict": "inconclusive", "noZeroCollisionPass": True,
        "uiEvaluationMatchesImmutableRevisionAndRecomputation": True,
        "zeroFrameArchiveAndActualPlayerRefusalMatch": True, "screenshots": reviewed,
        "nativeActorsDestroyed": [195, 197], "twoNativeAbsentRegistryFrames": [1692815540, 1692815541],
        "cleanupAndSixWorldSettingsRestored": True, "claimSealReleaseBindingsMatched": True,
        "preGap1BaselineFilesRechecked": 326, "allOldProtectedHistoryFilesRechecked": len(old_history),
        "oldHistoryUnchanged": True, "currentEvidenceUnchangedDuringAudit": True,
        "physicalFileSha256": protected, "historicalPhysicalFileSha256": old_history,
        "nextGate": "Stop further candidates. A new frozen preparation-segment contract decision is required before further implementation or native trials; do not alter speed/tolerance/algorithm/scene to obtain a pass.",
        "gap1Accepted": False, "productionAccepted": False, "errors": [],
    }
    (BASE / "preparation-failed-round3-independent-review.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({key: report[key] for key in ("result", "formalFrames", "observedNpcSpeedMps", "priorAndCurrentNativeVelocityComponentsExactlyEqual", "runVerdict", "oldHistoryUnchanged", "candidateNativeValidationPassed", "gap1Accepted")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
