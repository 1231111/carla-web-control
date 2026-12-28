"""Independent sealed-archive comparison fixtures, never native Run evidence."""
from copy import deepcopy

import pytest

from .test_exam_evaluation import fixture, exchange
from modules.platform.modules.evaluation.api.exam import compare_exam_archives
from modules.platform.modules.evaluation.domain.exam_comparison import _hash
from modules.platform.modules.tasks.domain.exam_tasks import verify_archive


def sealed(run="run-1", *, kind="perception", metric="recall", threshold=1., **parameters):
    frozen, timeline = fixture(kind, metric=metric, threshold=threshold, **parameters)
    frozen.update(runId=run, taskId="task-" + run, mode="single", sensorConfig={
        "camera_image": {"attributes": {"sensor_tick": .05}, "mount": {"x": 0., "y": 0., "z": 2.}}})
    frozen["scenario"].update(versionId="scene-version-1", map="Town10", mapSha256="c"*64,
        authoringPlan={"documentSha256": "d"*64, "nativeSource": {"worldId": "17"}, "document": {"name": "同一原件"}})
    def identity(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "runId": value[key] = run
                else: identity(item)
        elif isinstance(value, list):
            for item in value: identity(item)
    identity(timeline)
    value = {"contractVersion": "aw-hil.exam-archive/1", "runId": run, "frozen": frozen,
        "timeline": timeline, "events": [], "incidents": [],
        "result": {"runId": run, "status": "completed", "cleanup": {"confirmed": True, "errors": []}},
        "productionAccepted": False}
    return reseal(value)


def reseal(value):
    value["frozenSha256"] = _hash(value["frozen"])
    value["frames"] = [{"frameId": frame["frameId"], "sha256": _hash(frame)} for frame in value["timeline"]]
    return verify_archive(value)


def replace_candidate(value):
    obj = value["frozen"]["objects"][0]
    obj.update(id="replacement-2", version="declared-version-2", configurationHash="b"*64)
    for frame in value["timeline"]:
        exchange(frame).update(algorithmId=obj["id"], implementationVersion=obj["version"], configurationHash=obj["configurationHash"])
    return reseal(value)


def test_same_conditions_new_candidate_is_compared_and_frame_provenance_is_retained_without_mutation():
    base, replacement = sealed(), replace_candidate(sealed("run-2"))
    before = deepcopy((base, replacement))
    for frame in replacement["timeline"]: exchange(frame)["latencyMs"] = 7.
    reseal(replacement)
    result = compare_exam_archives(base, replacement)
    assert result["comparable"] and result["status"] == "compared"
    assert result["conditionsSha256"]["baseline"] == result["conditionsSha256"]["candidate"]
    metric = next(row for row in result["metricComparisons"] if row["metricId"] == "latency_p95_ms")
    assert metric["delta"] == -5. and metric["baseline"]["value"] == 12. and metric["candidate"]["value"] == 7.
    assert metric["baseline"]["frameRefs"][0]["runId"] == "run-1"
    assert metric["candidate"]["frameRefs"][0]["runId"] == "run-2"
    assert result["candidateChanges"][0]["candidate"]["version"] == "declared-version-2"
    assert result["productionAccepted"] is False and "winner" not in result
    assert base == before[0]
    after = deepcopy(replacement)
    compare_exam_archives(base, replacement)
    assert replacement == after


@pytest.mark.parametrize("field", ["original", "threshold", "sensor", "frames", "route", "target",
    "version", "script", "selected", "deadline", "hardware", "unknown", "unknown-object", "tested-role"])
def test_changed_conditions_are_explicitly_not_comparable(field):
    base, other = sealed(), sealed("run-2")
    frozen = other["frozen"]
    if field == "original": frozen["scenario"]["authoringPlan"]["document"]["name"] = "另一个原件"
    elif field == "threshold": frozen["evaluation"]["thresholds"]["perception"]["recall"]["value"] = .5
    elif field == "sensor": frozen["sensorConfig"]["camera_image"]["mount"]["z"] = 3.
    elif field == "frames": frozen["frameCount"] += 1
    elif field == "route": frozen["scenario"]["route"][0]["x"] = 3.
    elif field == "target": frozen["scenario"]["targetSpeedMps"] = 2.
    elif field == "version": frozen["scenario"]["versionId"] = "scene-version-2"
    elif field == "script": frozen["scenario"]["script"] = {"unknownRule": "changed"}
    elif field == "selected": frozen["objects"][0]["selectedInputs"][0]["required"] = False
    elif field == "deadline": frozen["objects"][0]["deadlineMs"] = 501.
    elif field == "hardware": frozen["objects"][0]["hardwareBinding"] = {"deviceId": "another-device"}
    elif field == "unknown": frozen["futureExecutionCondition"] = {"value": 1}
    elif field == "unknown-object": frozen["objects"][0]["futureCondition"] = 1
    else:
        support = deepcopy(frozen["objects"][0]); support["id"] = "support-1"
        frozen["objects"].append(support); frozen["testedAlgorithmIds"] = [support["id"]]
    result = compare_exam_archives(base, reseal(other))
    assert result["status"] == "notComparable" and not result["comparable"]
    assert result["conditionMismatches"] and result["metricComparisons"] == []


def test_same_run_cannot_be_presented_as_rerun():
    base = sealed()
    result = compare_exam_archives(base, deepcopy(base))
    assert not result["comparable"] and result["reasons"][0]["code"] == "same-run"


@pytest.mark.parametrize("status,cleanup", [("failed", True), ("stopped", True), ("completed", False)])
def test_incomplete_execution_retains_result_and_cannot_claim_quality_pass(status, cleanup):
    other = sealed("run-2")
    other["result"].update(status=status, cleanup={"confirmed": cleanup})
    result = compare_exam_archives(sealed(), other)
    assert not result["comparable"] and result["candidate"]["qualityVerdict"] == "inconclusive"
    assert result["candidate"]["result"]["status"] == status and result["metricComparisons"] == []


def test_quality_failure_is_preserved_in_a_completed_run():
    other = sealed("run-2")
    for frame in other["timeline"]: exchange(frame)["output"]["objects"] = []
    result = compare_exam_archives(sealed(), reseal(other))
    assert result["comparable"] and result["candidate"]["qualityVerdict"] == "failed"
    metric = next(row for row in result["metricComparisons"] if row["metricId"] == "recall")
    assert metric["delta"] == -1. and metric["candidate"]["passed"] is False


def test_unavailable_collision_keeps_inconclusive_and_never_gets_zero_or_delta():
    base = sealed(kind="planning", metric="collision_count", threshold=0)
    other = sealed("run-2", kind="planning", metric="collision_count", threshold=0)
    result = compare_exam_archives(base, other)
    assert result["comparable"] and result["baseline"]["qualityVerdict"] == "inconclusive"
    metric = next(row for row in result["metricComparisons"] if row["metricId"] == "collision_count")
    assert metric["status"] == "unavailable" and metric["delta"] is None
    assert metric["baseline"]["value"] is None and metric["candidate"]["value"] is None


def test_missing_frames_never_produce_partial_performance_delta():
    other = sealed("run-2"); other["timeline"].pop()
    result = compare_exam_archives(sealed(), reseal(other))
    assert not result["comparable"] and any(reason["code"] == "invalid-or-incomplete-evidence" for reason in result["reasons"])


def test_cloud_binding_identity_can_change_but_runner_constraints_and_unknown_conditions_cannot():
    base, other = sealed(), replace_candidate(sealed("run-2"))
    for archive in (base, other):
        obj = archive["frozen"]["objects"][0]
        archive["frozen"]["cloudBinding"] = {"runId": archive["runId"], "implementationVersion": obj["version"],
            "configurationHash": obj["configurationHash"], "runner": "external",
            "constraints": {"maxSpeedMps": 1., "priorityOrder": ["VUT1", "VUT2", "VUT3", "VUT4"]}}
        reseal(archive)
    assert compare_exam_archives(base, other)["comparable"]
    for key, value in (("runner", "local"), ("constraints", {"maxSpeedMps": 2.}), ("futureBinding", "different")):
        changed = deepcopy(other); changed["frozen"]["cloudBinding"][key] = value
        assert not compare_exam_archives(base, reseal(changed))["comparable"]


def test_shadow_archive_is_explicitly_not_comparable_instead_of_ignoring_transition_ledger():
    other = sealed("run-2"); other["events"] = [{"event": "controller-switch"}]
    result = compare_exam_archives(sealed(), other)
    assert not result["comparable"] and any(reason["code"] == "controller-handoff-not-supported" for reason in result["reasons"])
    assert result["metricComparisons"] == []


def test_archive_hashing_accepts_full_inventory_larger_than_single_frame_limit():
    base, other = sealed(), sealed("run-2")
    for archive in (base, other):
        archive["frozen"]["scenario"]["authoringPlan"]["directoryMetadata"] = "x" * (300 * 1024)
        reseal(archive)
    assert compare_exam_archives(base, other)["comparable"]
