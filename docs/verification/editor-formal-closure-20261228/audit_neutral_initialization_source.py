"""Independent read-only source/package review, never a native success claim."""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
SERVICE = ROOT / "modules/simulation/services/simulation-service"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def function(text, name):
    tree = ast.parse(text)
    matches = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    assert len(matches) == 1, name
    return ast.get_source_segment(text, matches[0])


def main():
    lock_path = BASE / "neutral-initial-speed-source-lock.json"
    package_path = BASE / "neutral-initial-speed-package.json"
    lock, package = read(lock_path), read(package_path)
    assert digest(lock_path.read_bytes()) == "c21f856eaa16a92d4b819c7b878a1d77d0ff360ad1100e29210f94e6607adc6e"
    assert lock["sourceLocked"] is True and lock["candidateNativeValidationPassed"] is False
    assert lock["productionAccepted"] is package["productionAccepted"] is False
    sources = {}
    for row in lock["rows"]:
        path = ROOT / row["path"]
        data = path.read_bytes()
        assert len(data) == row["bytes"] and digest(data) == row["sha256"]
        sources[row["path"]] = row["sha256"]
    assert len(sources) == 8
    previous, candidate = Path(package["comparedTo"]), Path(package["package"])
    assert digest(previous.read_bytes()) == package["comparedToSha256"] == "cd55d8bdd1f84f89a9cd68065f9233b3485fd6d65200a980945b678f1571a1f5"
    assert digest(candidate.read_bytes()) == package["sha256"] == "47afe05528b156dfd700da1cdb45137f420d05c7da2a3791015c28b1b5e095af"
    assert candidate.stat().st_size == package["bytes"]
    changed, workspace_checked, diff_rows = [], [], []
    with zipfile.ZipFile(previous) as before, zipfile.ZipFile(candidate) as after:
        assert before.testzip() is None and after.testzip() is None
        names = after.namelist()
        assert len(names) == len(set(names)) == 172 and set(names) == set(before.namelist())
        assert all(not ({"tests", "data", "__pycache__"} & set(Path(name).parts)) for name in names)
        for name in names:
            data = after.read(name)
            if name != "release.json":
                source = ROOT / name if name.startswith("cluster_runtime/") else SERVICE / name
                assert source.is_file() and source.read_bytes() == data, name
                workspace_checked.append(str(source.relative_to(ROOT)))
            if data != before.read(name):
                changed.append({"path": name, "beforeSha256": digest(before.read(name)), "afterSha256": digest(data)})
                old, new = before.read(name).decode("utf8"), data.decode("utf8")
                ast.parse(old)
                ast.parse(new)
                diff_rows.extend(difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile="previous-deployed/" + name, tofile="locked-candidate/" + name, lineterm=""))
        assert changed == package["changedFiles"]
        assert [row["path"] for row in changed] == ["application/runtime/authoring_transaction.py", "application/runtime/exam_runtime.py"]
        old_tx, new_tx = (z.read("application/runtime/authoring_transaction.py").decode("utf8") for z in (before, after))
        old_rt, new_rt = (z.read("application/runtime/exam_runtime.py").decode("utf8") for z in (before, after))
        # Any changed control/physics policy must remain apparent in the exact
        # two-file diff. These unaffected functions provide explicit guards.
        unchanged = ["_settle_native_defaults", "_advance", "_apply_dynamics", "_brake", "_verify_stop", "_dispatch", "close"]
        assert all(function(old_tx, name) == function(new_tx, name) for name in unchanged)
        old_prepare, new_prepare = function(old_tx, "prepare"), function(new_tx, "prepare")
        setter = "actor.set_target_velocity(self.carla.Vector3D(x=speed*math.cos(yaw), y=speed*math.sin(yaw), z=0.))"
        assert old_prepare.count(setter) == new_prepare.count(setter) == 1
        assert old_prepare.count("self._advance(tick)") == new_prepare.count("self._advance(tick)")
        assert old_prepare.count("self._release_initial_controls(tick)") == new_prepare.count("self._release_initial_controls(tick)") == 1
        assert "abs(observed[\"speedMps\"]-self.specs[aid][\"speedMps\"])<=AUTHORING_TOLERANCES[\"initialSpeedMps\"]" in new_prepare
        # The whole final runtime delta is structured failure preservation;
        # DUT constructor, frame loop, requests and sole tick are unchanged.
        runtime_added = [line[1:] for line in difflib.unified_diff(old_rt.splitlines(), new_rt.splitlines(), n=0) if line.startswith("+") and not line.startswith("+++")]
        assert runtime_added == [
            '            if isinstance(getattr(exc, "authoringAutomaticHandoff", None), dict):',
            '                result["authoringAutomaticHandoffFailure"] = deepcopy(exc.authoringAutomaticHandoff)',
        ]
        assert old_rt.count("clock.advance(") == new_rt.count("clock.advance(")
        assert "enable_constant_velocity" not in new_tx and "time.sleep" not in new_tx
    junit = {}
    for filename, expected_nodes, failures in [
        ("neutral-initial-speed-before.xml", 1, 1),
        ("neutral-initial-speed-focused.xml", 71, 0),
        ("neutral-initial-speed-switch-fixture-failure.xml", 348, 1),
        ("neutral-initial-speed-final-regression.xml", 348, 0),
    ]:
        path = BASE / filename
        root = ET.parse(path).getroot()
        suite = root.find("testsuite")
        cases = root.findall(".//testcase")
        assert len(cases) == expected_nodes and int(suite.get("failures")) == failures
        assert int(suite.get("errors")) == int(suite.get("skipped")) == 0
        junit[filename] = {"sha256": digest(path.read_bytes()), "testcaseNodes": len(cases), "suiteTests": int(suite.get("tests")), "failures": failures, "errors": 0, "skipped": 0}
    assert junit["neutral-initial-speed-final-regression.xml"]["suiteTests"] == 422
    index = read(BASE / "neutral-initial-speed-regression-index.json")
    assert index["exitCode"] == 0 and len(index["deduplicatedFiles"]) == 23
    assert index["intermediateFailureSummary"]["firstAttempt"]["originalXMLOverwritten"] is True
    protected = {}
    for failure in lock["failedRunsPreserved"]:
        for row in failure["files"]:
            assert digest((ROOT / row["path"]).read_bytes()) == row["sha256"]
            protected[row["path"]] = row["sha256"]
    for report in ("preparation-failed-run-independent-review.json", "preparation-failed-round2-independent-review.json"):
        record = read(BASE / report)
        for name, expected in record.get("physicalFileSha256", {}).items():
            assert digest((ROOT / name).read_bytes()) == expected
            protected[name] = expected
    (BASE / "neutral-initial-speed-independent-diff.txt").write_text("\n".join(diff_rows) + "\n", encoding="utf8")
    report = {
        "contractVersion": "aw-hil.neutral-initial-speed-independent-source-review/1",
        "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
        "result": "locked-source-and-package-reviewed-candidate-awaits-real-run",
        "scope": "Read-only standard-library AST/hash/ZIP/XML and manual source review. No service/world/browser/account operation and no independent owner-test rerun.",
        "sourceLockSha256": digest(lock_path.read_bytes()), "sourceRows": sources,
        "candidatePackage": str(candidate), "candidatePackageSha256": digest(candidate.read_bytes()),
        "previousDeployedPackageSha256": digest(previous.read_bytes()),
        "zipUniqueMembers": 172, "zipCrcPassed": True, "changedMembers": changed,
        "workspacePayloadFilesCompared": len(workspace_checked), "releaseMetadataComparedThroughPackageDiff": True,
        "sourceFindings": {
            "neutralOnlyForNonzeroVehiclePreparation": True,
            "oneOriginalVelocitySetterAndUnchangedTwoPhaseTickSites": True,
            "initialSpeedToleranceMps": .05,
            "zeroSpeedAutomaticPathRetained": True,
            "noPhysicsWeatherAlgorithmSceneOrThresholdDeltaInPackage": True,
            "noCompensationRetryRepeatedVelocityOrConstantVelocityDelta": True,
            "finalPreparationSnapshotRemainsFirstFormalInputF": True,
            "noExtraPrimingTick": True,
            "firstFormalNpcAndExistingDutAutomaticControl": True,
            "nativeFplus1AutomaticModeAndActualGearReadbackRequired": True,
            "strictNeutralReleaseInitialSpeedAndAutomaticHandoffFailurePaths": True,
            "handoffFailurePreservedInResultAndIncidentPath": True,
        },
        "junitPhysicalFiles": junit,
        "finalJUnitInterpretation": "348 physical testcase nodes; suite reports 422 tests and owner execution reports 74 subtests. XML has no separate subtest elements. Zero failures/errors/skips.",
        "intermediateFailurePreservation": index["intermediateFailureSummary"],
        "knownEvidenceRecordingError": "First four-failure XML was overwritten; no claim to possess that original XML. Preserved second one-failure XML and final XML independently parsed.",
        "historicalProtectedFilesRechecked": protected,
        "candidateSourceReviewPassed": True,
        "candidateNativeValidationPassed": False,
        "gap1Accepted": False, "productionAccepted": False,
        "nextGate": "Root must create a new task/Run using original v2, speed2, seed29001 and .05; actual initial velocity plus native F/F+1 handoff required. Both prior Runs remain failures.",
        "errors": [],
    }
    (BASE / "neutral-initial-speed-independent-source-review.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({key: report[key] for key in ("result", "zipUniqueMembers", "workspacePayloadFilesCompared", "candidateSourceReviewPassed", "candidateNativeValidationPassed", "gap1Accepted", "productionAccepted")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
