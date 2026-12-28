"""Independent read-only source/contract and historical-plan consistency audit.

No app/main import, HTTP, account, service or CARLA/world operations. Only this
audit's own JSON is written. Source review is not a formal Run acceptance.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import runpy
import sys
from xml.etree import ElementTree

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
PLATFORM = ROOT / "modules/platform/services/platform-api"
sys.dont_write_bytecode = True
sys.path.insert(0, str(PLATFORM))
from modules.platform.modules.scenarios.contracts.official_scene_contract import validate_official_scene_plan


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    paths = [
        "PRODUCT_SPEC.md",
        "modules/scene-editor/services/scene-editor-service/api/app/official_scene_contract.py",
        "modules/scene-editor/services/scene-editor-service/api/app/asset_routes.py",
        "modules/scene-editor/services/scene-editor-service/api/app/document_routes.py",
        "modules/scene-editor/services/scene-editor-service/api/app/documents.py",
        "modules/scene-editor/services/scene-editor-service/tools/publish-contract.py",
        "modules/scene-editor/services/scene-editor-service/contracts/platform-v1.manifest.json",
        "modules/platform/services/platform-api/app/main.py",
        "modules/platform/services/platform-api/modules/platform/modules/resource_library/domain/actor_assets.py",
        "modules/platform/services/platform-api/modules/platform/modules/scenarios/api/router.py",
        "modules/platform/services/platform-api/modules/platform/modules/scenarios/api/official.py",
        "modules/platform/services/platform-api/modules/platform/modules/scenarios/application/handlers.py",
        "modules/platform/services/platform-api/modules/platform/modules/scenarios/contracts/official_scene_contract.py",
        "modules/platform/services/platform-api/modules/platform/modules/scenarios/domain/official_scenes.py",
        "modules/platform/services/platform-api/modules/platform/modules/tasks/api/exam.py",
        "modules/platform/services/platform-api/modules/platform/modules/tasks/domain/authoring_execution.py",
        "modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_editor_native_execution.py",
        "modules/simulation/services/simulation-service/application/runtime/official_native_source.py",
        "modules/simulation/services/simulation-service/application/runtime/official_scene_contract.py",
        "modules/simulation/services/simulation-service/application/runtime/native_signal_hold.py",
        "modules/simulation/services/simulation-service/application/runtime/authoring_transaction.py",
        "modules/scene-editor/services/scene-editor-service/web/src/nativeAssets.ts",
        "modules/scene-editor/services/scene-editor-service/web/src/NativeAssetChoice.vue",
        "modules/scene-editor/services/scene-editor-service/web/src/NativeMapChoice.vue",
        "modules/scene-editor/services/scene-editor-service/web/src/sceneComposer.ts",
        "modules/scene-editor/services/scene-editor-service/web/src/SceneComposer.vue",
        "modules/scene-editor/services/scene-editor-service/web/src/sceneViewport.ts",
        "modules/scene-editor/services/scene-editor-service/web/src/SceneViewport.vue",
        "modules/scene-editor/services/scene-editor-service/web/src/ActorEditorDialog.vue",
        "modules/scene-editor/services/scene-editor-service/web/src/EditorIdentityGate.vue",
        "apps/sim-workstation/src/modules/algorithms/models/exam.ts",
        "apps/sim-workstation/src/modules/algorithms/api/exam.ts",
        "apps/sim-workstation/src/modules/algorithms/views/ExamCenterView.vue",
    ]
    before = {path: sha(ROOT / path) for path in paths}
    backend = ROOT / "docs/verification/business-closure-20261228"
    lock_path = backend / "gap1-backend-source-lock.json"
    lock = json.loads(lock_path.read_bytes())
    assert lock["sourceLocked"] is True and lock["productionAccepted"] is False
    for item in lock["rows"]:
        path = ROOT / item["path"]
        assert path.stat().st_size == item["bytes"] and sha(path) == item["sha256"]
    test_evidence = []
    for name in ("gap1-backend-platform-final.xml", "gap1-backend-last-review.xml", "gap1-backend-editor.xml", "gap1-backend-simulation.xml", "gap1-backend-before-source.xml"):
        path = backend / name
        root = ElementTree.parse(path).getroot()
        suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
        counts = {key: sum(int(suite.get(key, 0)) for suite in suites)
                  for key in ("tests", "failures", "errors", "skipped")}
        if name != "gap1-backend-before-source.xml":
            assert counts["failures"] == counts["errors"] == counts["skipped"] == 0
        else:
            assert counts == {"tests": 3, "failures": 3, "errors": 0, "skipped": 0}
        test_evidence.append({"path": str(path.relative_to(ROOT)), "sha256": sha(path),
                              "junitCounts": counts, "independentlyRerun": False})
    publisher = runpy.run_path(str(ROOT / paths[5]))
    manifest = publisher["publish"](check=True)
    old_runs = []
    for run_id in ("79ab1942-53ae-46e6-990b-54dc0e83afaa", "c275e34e-689f-4e37-8742-625b22e026b3", "0077dc5e-3c65-4803-b730-837dc43fc114"):
        path = ROOT / "modules/data_storage/services/archive-service/data/exam" / run_id / "frozen.json"
        original = path.read_bytes()
        frozen = json.loads(original)
        plan = frozen["scenario"]["authoringPlan"]
        assert validate_official_scene_plan(plan) == plan
        assert path.read_bytes() == original
        old_runs.append({"runId": run_id, "frozenFileSha256": hashlib.sha256(original).hexdigest(),
                         "planValidatedWithoutNormalizationOrRewrite": True})
    assert before == {path: sha(ROOT / path) for path in paths}, "source changed during independent read"
    result = {
        "contractVersion": "aw-hil.editor-source-independent-review/1",
        "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
        "mode": "Read-only source/contract audit and pure validation of three existing immutable plans; no HTTP, app startup, account, service or world operations.",
        "result": "source-gates-verified-formal-acceptance-pending",
        "sourceReviewAccepted": True,
        "formalRunAccepted": False,
        "gap1Accepted": False,
        "productionAccepted": False,
        "publishedContractCheck": {"passed": True, "manifest": manifest},
        "backendSourceLock": {"path": str(lock_path.relative_to(ROOT)), "sha256": sha(lock_path),
                              "rowsVerified": len(lock["rows"]), "matched": True},
        "ownerTestArtifactsIndependentlyRead": test_evidence,
        "legacyPlans": old_runs,
        "sourceSha256": before,
        "sourceFilesUnchangedDuringAudit": True,
        "resolvedFindings": [
            {"id": "detached-scene-during-native-await", "severity": "P1", "verifiedFix": "After fresh source await, same live scenario map identity and full original content required; synchronous original registry/file admission and mutation contain no new await."},
            {"id": "offline-envelope-integrity", "severity": "P2", "verifiedFix": "Pure read_document validates stored envelope SHA, metadata source and compatibility projection; historical GET performs no native read or execution qualification."},
            {"id": "legacy-custom-alias-new-execution", "severity": "P1", "verifiedFix": "Existing official GET remains byte compatible; new preflight/freeze and task start reject identities already registered as custom assets."},
            {"id": "native-sdk-version-family", "severity": "P2", "verifiedFix": "Raw native SDK version/source bytes preserved; only weather target family uses same backend startsWith classification."},
        ],
        "errors": [],
        "acceptanceBoundary": "Source gates only. Owner software fixture results are reported separately. A new same-editor-version ordinary-operator formal CARLA Run and complete custom-asset freeze rejection with real UI evidence remain required.",
    }
    target = BASE / "source-independent-review.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps({"result": result["result"], "sourceFiles": len(paths),
                      "publishedContractCheck": True, "legacyPlansUnchanged": len(old_runs),
                      "formalRunAccepted": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
