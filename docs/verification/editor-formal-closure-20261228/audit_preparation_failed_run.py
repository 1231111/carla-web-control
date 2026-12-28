"""Read-only audit of the real zero-formal-frame preparation failure."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import zipfile
from xml.etree import ElementTree

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "modules/platform/services/platform-api"))
from modules.platform.modules.evaluation.domain.exam_evaluation import evaluate_exam
from modules.platform.modules.tasks.domain.exam_tasks import verify_archive
from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import plan_hash

RUN = "650a0395-3c30-423c-8ee8-f9212c84c278"
TASK = "d4eb8a61-0023-4474-92b1-9f97daa8e5cd"
USER = "06cadef7-d9c3-4ee1-99dc-3c30e00c5a56"


def read(path): return json.loads(path.read_bytes())
def file_sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def main():
    archive = ROOT / "modules/data_storage/services/archive-service/data/exam"
    platform = ROOT / "modules/platform/services/platform-api/data/management/exam"
    directory = archive / RUN
    frozen_path, seal_path = directory / "frozen.json", directory / "sealed.json"
    claim_path = archive / ".execution/claims" / (RUN + ".json")
    release_path = archive / ".execution/releases" / (RUN + ".json")
    task_path, run_path = platform / "tasks" / (TASK + ".json"), platform / "runs" / (RUN + ".json")
    protected = [path for path in directory.rglob("*") if path.is_file()] + [claim_path, release_path, task_path, run_path]
    before = {str(path.relative_to(ROOT)): file_sha(path) for path in protected}
    frozen, seal, claim, release, task, run = map(read, [frozen_path, seal_path, claim_path, release_path, task_path, run_path])
    result = seal["result"]
    assert frozen["runId"] == seal["runId"] == result["runId"] == run["id"] == RUN
    assert frozen["taskId"] == task["id"] == run["taskId"] == TASK
    assert task["ownerId"] == run["ownerId"] == USER and task["frozen"] == frozen
    assert seal["frozenSha256"] == sha(frozen) == file_sha(frozen_path)
    assert task["scene"]["sourceKind"] == "editor-carla-official"
    plan = frozen["scenario"]["authoringPlan"]
    assert task["scenarioId"] == plan["scenarioId"] == "b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a"
    assert task["scenarioVersionId"] == plan["scenarioVersionId"] == frozen["scenario"]["versionId"] == "e6135ba9-d178-4963-81f5-49f6ccae6ade"
    document = task["scene"]["snapshot"]["metadata"]["authoringDocument"]
    assert document["document"] == plan["document"] and document["sha256"] == plan["documentSha256"] == sha(plan["document"])
    assert frozen["determinism"]["seed"] == result["determinismEvidence"]["seed"] == 29001
    assert frozen["frameCount"] == 100 and result["status"] == "failed" and result["frames"] == 0
    assert not list((directory / "frames").glob("*.json"))
    assert seal["frames"] == [] and seal["events"] == []
    assert len(seal["incidents"]) == 1 and seal["incidents"][0]["safetyRequested"] is True
    assert seal["incidents"][0]["reason"] == result["reason"]
    assert "authoringPreparation" not in result and result["authoringPreparationFailure"]["ready"] is False
    failure = result["authoringPreparationFailure"]
    assert failure["requestedDocumentChanged"] is False and failure["planHash"] == plan_hash(plan)
    registration = failure["registrationSnapshot"]
    assert registration["planHash"] == plan_hash(plan) and registration["readbackTolerances"]["initialSpeedMps"] == .05
    assert sha({k: v for k, v in registration.items() if k != "sha256"}) == registration["sha256"]
    steps = failure["preparationSteps"]
    assert len(steps) == 20
    previous = registration
    for step in steps:
        assert step["phase"] == "native-defaults-braked-settling" and step["formalExamFrame"] is False
        assert step["frameId"] == previous["frameId"] + 1 and abs(step["simTimeSec"]-previous["simTimeSec"]-.05) <= 1e-6
        assert step["withinStopTolerance"] is all(value <= .05 for value in step["speedMps"].values())
        previous = step
    assert [row["consecutiveStableFrames"] for row in steps[-3:]] == [1, 2, 3]
    assert [row["frameId"] for row in steps[-3:]] == [1667381564, 1667381565, 1667381566]
    actor_ids = {row["nativeActorId"] for row in registration["actors"]}
    cleanup = result["authoringCleanup"]
    assert cleanup["restored"] is True and cleanup["brakeConfirmed"] is True and cleanup["unknownNativeWrite"] is False
    assert cleanup["errors"] == [] and set(cleanup["destroyedActorIds"]) == actor_ids == {189, 191}
    assert len(cleanup["cleanupChecks"]) == 2
    assert cleanup["cleanupChecks"][1]["frame"] == cleanup["cleanupChecks"][0]["frame"] + 1
    assert all(row["remaining"] == row["inWorldRegistry"] == [] for row in cleanup["cleanupChecks"])
    assert result["cleanup"] == {"confirmed": True, "errors": []}
    world = result["worldRestoration"]
    assert world["confirmed"] is True and world["remainingParticipantIds"] == [] and world["worldId"] == registration["worldId"]
    assert set(world["settings"]) == {"synchronous_mode", "fixed_delta_seconds", "max_substep_delta_time", "max_substeps", "no_rendering_mode", "substepping"}
    for row in world["settings"].values():
        assert row["matched"] is True and type(row["requested"]) is type(row["observed"]) and row["requested"] == row["observed"]
    assert world["settings"]["synchronous_mode"]["observed"] is False and world["settings"]["fixed_delta_seconds"]["observed"] is None
    assert claim["executionId"] == release["executionId"] == result["executionId"]
    assert claim["runId"] == release["runId"] == RUN and claim["worldId"] == release["worldId"] == world["worldId"]
    assert claim["frozenSha256"] == release["frozenSha256"] == sha(frozen)
    assert release["claimSha256"] == sha(claim) and release["sealSha256"] == sha(seal) == file_sha(seal_path)
    assert release["cleanupConfirmed"] is True
    verify_archive({**seal, "frozen": frozen, "timeline": []})
    evidence_path = BASE / "browser/preparation-failed-ui-evidence.json"
    evidence = read(evidence_path)
    assert len(evidence) == 4
    rows = {}
    for exchange in evidence:
        raw_path = BASE / exchange["rawResponsePath"]
        assert exchange["method"] == "GET" and exchange["status"] == 200
        assert file_sha(raw_path) == exchange["rawResponseSha256"] and read(raw_path) == exchange["response"]
        assert exchange["response"]["data"]["runId"] == RUN
        rows[exchange["path"].rsplit("/", 1)[-1]] = exchange["response"]["data"]
    assert all(rows[RUN][key] == value for key, value in result.items())
    assert rows["manifest"]["archive"] == {**seal, "frozen": frozen}
    assert rows["manifest"]["frameCount"] == rows["frames"]["frameCount"] == 0
    assert rows["manifest"]["sealSha256"] == rows["frames"]["sealSha256"] == sha(seal)
    assert rows["frames"]["timeline"] == [] and rows["frames"]["done"] is True and rows["frames"]["nextOffset"] == 0
    pure = evaluate_exam(frozen, [], events=seal["events"], incidents=seal["incidents"])
    assert pure["verdict"] == "inconclusive" and pure["status"] == "insufficient-evidence"
    assert pure["metrics"] == pure["frameRefs"] == [] and pure["types"] == {}
    final = {**pure, "status": "failed", "verdict": "failed", "runResult": result}
    evaluation = rows["evaluation"]
    assert {k: v for k, v in evaluation.items() if k != "evaluationReference"} == final
    ref = evaluation["evaluationReference"]
    revision_path = platform / "evaluation-revisions" / RUN / (ref["revisionId"] + ".json")
    revision = read(revision_path)
    assert revision["evaluation"] == final and revision["sha256"] == ref["sha256"] == ref["revisionId"] == sha(final)
    assert revision["ownerId"] == USER
    before[str(revision_path.relative_to(ROOT))] = file_sha(revision_path)
    assert all(file_sha(ROOT / path) == digest for path, digest in before.items())
    lock_path, package_path = BASE / "initial-speed-source-lock.json", BASE / "initial-speed-package.json"
    lock, package = read(lock_path), read(package_path)
    assert lock["sourceLocked"] is True and lock["sourceOrAlgorithmThresholdsChanged"] is False
    for row in lock["sourceFiles"] + lock["failedRunFiles"]:
        path = ROOT / row["path"]
        assert path.stat().st_size == row["bytes"] and file_sha(path) == row["sha256"]
    old_zip, new_zip = Path(package["oldPackage"]), Path(package["package"])
    assert file_sha(old_zip) == package["oldPackageSha256"] and file_sha(new_zip) == package["packageSha256"]
    with zipfile.ZipFile(old_zip) as old, zipfile.ZipFile(new_zip) as new:
        assert old.testzip() is new.testzip() is None
        assert set(old.namelist()) == set(new.namelist()) and len(new.namelist()) == len(set(new.namelist())) == 172
        changed = [name for name in old.namelist() if old.read(name) != new.read(name)]
        assert changed == ["application/runtime/authoring_transaction.py"]
    test_counts = []
    for name in ("initial-speed-before-fix.xml", "initial-speed-after-fix.xml", "initial-speed-regression.xml"):
        path = BASE / name
        suites = ElementTree.parse(path).getroot().findall("testsuite")
        counts = {key: sum(int(suite.get(key, 0)) for suite in suites) for key in ("tests", "failures", "errors", "skipped")}
        assert counts["errors"] == counts["skipped"] == 0
        assert counts["failures"] == (1 if name == "initial-speed-before-fix.xml" else 0)
        test_counts.append({"path": str(path.relative_to(ROOT)), "sha256": file_sha(path), "junitCounts": counts,
                            "independentlyRerun": False})
    images = []
    for name in ("28-preparation-failed-verdict-visible.png", "29-preparation-failed-zero-frame-archive-visible.png"):
        path = BASE / "browser" / name
        images.append({"path": str(path.relative_to(ROOT)), "sha256": file_sha(path), "manuallyViewed": True})
    report = {
        "contractVersion": "aw-hil.preparation-failed-run-independent-review/1",
        "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
        "result": "failed-run-correctly-rejected-sealed-and-released",
        "runId": RUN, "taskId": TASK, "scenarioId": plan["scenarioId"], "scenarioVersionId": plan["scenarioVersionId"],
        "platformUserId": USER, "ownerRoleFromPriorIdentityEvidence": "operator", "seed": 29001,
        "formalFrames": 0, "requestedFormalFrames": 100, "runVerdict": "failed", "pureEvaluatorVerdict": "inconclusive",
        "missingTimelineReasonRetained": True, "noZeroCollisionPass": True,
        "frozenSha256": sha(frozen), "sealSha256": sha(seal), "evaluationRevisionSha256": sha(final),
        "preparationFrames": len(steps), "preparationFrameRange": [steps[0]["frameId"], steps[-1]["frameId"]],
        "lastThreeStableFrameIds": [row["frameId"] for row in steps[-3:]], "initialSpeedToleranceMps": .05,
        "nativeActorsDestroyed": sorted(actor_ids), "twoConsecutiveNativeCleanupChecks": cleanup["cleanupChecks"],
        "cleanupAndWorldRestorationConfirmed": True, "durableClaimSealReleaseBindingMatched": True,
        "uiResponsesMatchedArchiveAndEvaluation": True, "immutableOriginalsUnchanged": True,
        "archivePath": str(directory.relative_to(ROOT)), "physicalFileSha256": before,
        "diagnosticLimit": "Old failure has no observed speed/control sample for failure frame1667381567. Cleanup frame1667381568 is later evidence and cannot establish the precise failure-frame speed or brake state.",
        "visibleFailedVerdictAndEmptyArchiveScreenshotsReviewed": images,
        "initialSpeedFixSourceReview": {"result": "verified-for-controlled-deployment", "sourceLockSha256": file_sha(lock_path),
            "packageSha256": package["packageSha256"], "packageMemberCount": 172, "crcVerified": True,
            "onlyChangedPackageMember": changed[0], "originalSpeedToleranceMps": .05,
            "sourceOrAlgorithmThresholdsChanged": False, "ownerTestArtifactsRead": test_counts,
            "boundary": "Preparation records do not increment timeline/formal count; after ready, the final prepared snapshot remains first algorithm input F under the existing design. No extra priming tick.",
            "actualNewCarlaFixEffectVerified": False},
        "gap1Accepted": False, "productionAccepted": False, "errors": [],
    }
    (BASE / "preparation-failed-run-independent-review.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({key: report[key] for key in ("result", "formalFrames", "runVerdict", "noZeroCollisionPass", "immutableOriginalsUnchanged")}, ensure_ascii=False))


if __name__ == "__main__": main()
