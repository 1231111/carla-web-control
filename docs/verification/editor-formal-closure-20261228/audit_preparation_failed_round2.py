"""Read-only measured second preparation-failure audit. No live operations."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

from audit_preparation_failed_run import read, sha, file_sha
from modules.platform.modules.evaluation.domain.exam_evaluation import evaluate_exam
from modules.platform.modules.tasks.domain.exam_tasks import verify_archive
from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import plan_hash

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
RUN = "ee983772-57ad-485a-a563-917299097c24"
PRIOR = "650a0395-3c30-423c-8ee8-f9212c84c278"
NPC = "actor-9ac5caca-4f2b-49b9-87aa-1fd9ff3ac10a"


def main():
    archive = ROOT / "modules/data_storage/services/archive-service/data/exam"
    platform = ROOT / "modules/platform/services/platform-api/data/management/exam"
    directory = archive / RUN
    frozen, seal = read(directory / "frozen.json"), read(directory / "sealed.json")
    task_id = frozen["taskId"]
    task_path, run_path = platform / "tasks" / (task_id + ".json"), platform / "runs" / (RUN + ".json")
    claim_path = archive / ".execution/claims" / (RUN + ".json")
    release_path = archive / ".execution/releases" / (RUN + ".json")
    paths = [p for p in directory.rglob("*") if p.is_file()] + [task_path, run_path, claim_path, release_path]
    protected = {str(p.relative_to(ROOT)): file_sha(p) for p in paths}
    task, run, claim, release = map(read, [task_path, run_path, claim_path, release_path])
    result, plan = seal["result"], frozen["scenario"]["authoringPlan"]
    assert frozen["runId"] == seal["runId"] == result["runId"] == run["id"] == RUN
    assert task_id == task["id"] == run["taskId"] and task["frozen"] == frozen
    assert task["ownerId"] == run["ownerId"] == "06cadef7-d9c3-4ee1-99dc-3c30e00c5a56"
    assert sha(frozen) == seal["frozenSha256"] == file_sha(directory / "frozen.json")
    assert result["status"] == "failed" and result["frames"] == 0 and frozen["frameCount"] == 100
    assert seal["frames"] == seal["events"] == [] and not list((directory / "frames").glob("*.json"))
    assert len(seal["incidents"]) == 1 and seal["incidents"][0]["reason"] == result["reason"]
    verify_archive({**seal, "frozen": frozen, "timeline": []})
    prior = read(archive / PRIOR / "frozen.json")
    normalize = lambda value: {k: v for k, v in value.items() if k not in {"runId", "taskId"}}
    assert normalize(frozen) == normalize(prior)
    assert plan["scenarioId"] == "b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a"
    assert plan["scenarioVersionId"] == "e6135ba9-d178-4963-81f5-49f6ccae6ade"
    assert frozen["determinism"]["seed"] == 29001
    failure = result["authoringPreparationFailure"]
    assert failure["ready"] is False and failure["requestedDocumentChanged"] is False and failure["planHash"] == plan_hash(plan)
    steps = failure["preparationSteps"]
    assert len(steps) == 22 and all(row["formalExamFrame"] is False for row in steps)
    settling, released, initial = steps[:-2], steps[-2], steps[-1]
    assert len(settling) == 20 and all(row["phase"] == "native-defaults-braked-settling" for row in settling)
    assert [row["consecutiveStableFrames"] for row in settling[-3:]] == [1, 2, 3]
    assert all(all(speed <= .05 for speed in row["speedMps"].values()) for row in settling[-3:])
    assert released["phase"] == "initial-vehicle-controls-released" and released["nativeControlReadbackConfirmed"] is True
    assert released["inputFrameId"] == settling[-1]["frameId"]
    assert initial["phase"] == "initial-speed-readback" and initial["complete"] is False
    assert initial["frameId"] == released["frameId"] + 1 == 1677269907
    assert initial["readbackTolerances"]["initialSpeedMps"] == .05
    for row in released["controls"].values():
        assert row["matched"] is True and row["requested"] == row["observed"]
        assert all(row["observed"][key] == 0 for key in ("throttle", "brake", "steer"))
        assert row["observed"]["hand_brake"] is row["observed"]["reverse"] is False
    for aid, row in initial["actors"].items():
        assert all(row["nativeControl"][key] == 0 for key in ("throttle", "brake", "steer"))
        assert row["nativeControl"]["hand_brake"] is row["nativeControl"]["reverse"] is False
        measured = math.sqrt(sum(row["observed"][key] ** 2 for key in ("vx", "vy", "vz")))
        assert math.isclose(measured, row["observed"]["speedMps"], rel_tol=0, abs_tol=1e-12)
        assert row["withinInitialSpeedTolerance"] is (abs(measured - row["requestedSpeedMps"]) <= .05)
    npc = initial["actors"][NPC]
    assert npc["requestedSpeedMps"] == 2 and npc["observed"]["speedMps"] == 1.710071446450532
    assert npc["withinInitialSpeedTolerance"] is False
    for previous, following in zip(steps, steps[1:]):
        assert following["frameId"] == previous["frameId"] + 1
        assert abs(following["simTimeSec"] - previous["simTimeSec"] - .05) < 1e-6
    cleanup, world = result["authoringCleanup"], result["worldRestoration"]
    assert result["cleanup"] == {"confirmed": True, "errors": []}
    assert cleanup["restored"] is True and cleanup["brakeConfirmed"] is True and cleanup["unknownNativeWrite"] is False and cleanup["errors"] == []
    assert set(cleanup["destroyedActorIds"]) == {192, 194}
    assert [row["frame"] for row in cleanup["cleanupChecks"]] == [1677269912, 1677269913]
    assert all(row["remaining"] == row["inWorldRegistry"] == [] for row in cleanup["cleanupChecks"])
    assert world["confirmed"] is True and world["remainingParticipantIds"] == []
    assert len(world["settings"]) == 6
    for row in world["settings"].values():
        assert row["matched"] is True and type(row["observed"]) is type(row["requested"]) and row["observed"] == row["requested"]
    assert world["settings"]["synchronous_mode"]["observed"] is False and world["settings"]["fixed_delta_seconds"]["observed"] is None
    assert claim["runId"] == release["runId"] == RUN and claim["executionId"] == release["executionId"] == result["executionId"]
    assert claim["worldId"] == release["worldId"] == world["worldId"] == "14285400470314357154"
    assert claim["frozenSha256"] == release["frozenSha256"] == sha(frozen)
    assert release["claimSha256"] == sha(claim) and release["sealSha256"] == sha(seal)
    assert release["cleanupConfirmed"] is True
    ui = {suffix: read(BASE / "browser" / ("positive-round2-" + suffix + ".json"))
          for suffix in ("task-data", "status-data", "evaluation-data", "archive-data")}
    assert ui["task-data"] == task
    assert all(ui["status-data"][key] == value for key, value in result.items())
    assert ui["archive-data"]["archive"] == {**seal, "frozen": frozen}
    assert ui["archive-data"]["frameCount"] == 0 and ui["archive-data"]["sealSha256"] == sha(seal)
    pure = evaluate_exam(frozen, [], events=[], incidents=seal["incidents"])
    assert pure["verdict"] == "inconclusive" and pure["metrics"] == pure["frameRefs"] == [] and pure["types"] == {}
    final = {**pure, "status": "failed", "verdict": "failed", "runResult": result}
    evaluation = ui["evaluation-data"]
    assert {k: v for k, v in evaluation.items() if k != "evaluationReference"} == final
    revision_id = evaluation["evaluationReference"]["revisionId"]
    revision_path = platform / "evaluation-revisions" / RUN / (revision_id + ".json")
    revision = read(revision_path)
    assert revision["evaluation"] == final and revision["sha256"] == revision_id == sha(final)
    protected[str(revision_path.relative_to(ROOT))] = file_sha(revision_path)
    assert all(file_sha(ROOT / path) == digest for path, digest in protected.items())
    image_path = BASE / "browser/32-postfix-round1-preparation-failed-measured.png"
    report = {
        "contractVersion": "aw-hil.preparation-failed-round2-independent-review/1",
        "reviewedAtUtc": datetime.now(timezone.utc).isoformat(), "result": "measured-second-failure-correctly-rejected-sealed-and-released",
        "runId": RUN, "taskId": task_id, "priorFailedRunId": PRIOR,
        "scenarioId": plan["scenarioId"], "scenarioVersionId": plan["scenarioVersionId"], "seed": 29001,
        "frozenConditionsEqualToPriorAfterRemovingRunAndTaskIds": True,
        "formalFrames": 0, "requestedFormalFrames": 100, "runVerdict": "failed", "noZeroCollisionPass": True,
        "frozenSha256": sha(frozen), "sealSha256": sha(seal), "evaluationRevisionSha256": revision_id,
        "preparationSteps": 22, "controlReleaseFrameId": released["frameId"], "initialSpeedFrameId": initial["frameId"],
        "allVehiclesNativeReleaseConfirmed": True, "nativeControlsStillReleasedAtSpeedReadback": True,
        "requestedNpcSpeedMps": 2., "observedNpcSpeedMps": npc["observed"]["speedMps"],
        "observedNpcVelocity": {key: npc["observed"][key] for key in ("vx", "vy", "vz")},
        "speedErrorMps": 2. - npc["observed"]["speedMps"], "unchangedInitialSpeedToleranceMps": .05,
        "initialSpeedReadbackComplete": False, "measuredDiagnosticRetained": initial,
        "initialReleaseDiagnosticRetained": released, "cleanupAndWorldRestorationConfirmed": True,
        "durableClaimSealReleaseBindingMatched": True, "uiEvaluationMatchesImmutableRevisionAndRecomputation": True,
        "screenshot": {"path": str(image_path.relative_to(ROOT)), "sha256": file_sha(image_path), "manuallyViewed": True,
                       "visible": "same complete Run ID, failed status/overall verdict and native timeline missing; scene/algorithm not obtained"},
        "immutableOriginalsUnchanged": True, "physicalFileSha256": protected,
        "fixOutcome": "Two-phase control release is measured, but it has not solved the actual nonzero initial-speed mismatch. Neither real Run is accepted; no tolerance/scene/algorithm adjustment.",
        "causalLimit": "These native controls and speed samples do not establish gearbox/internal force causality. Further SDK semantics research is read-only; no constant-velocity or repeated override is authorized by this audit.",
        "gap1Accepted": False, "productionAccepted": False, "errors": [],
    }
    (BASE / "preparation-failed-round2-independent-review.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({key: report[key] for key in ("result", "formalFrames", "observedNpcSpeedMps", "speedErrorMps", "runVerdict", "immutableOriginalsUnchanged")}, ensure_ascii=False))


if __name__ == "__main__": main()
