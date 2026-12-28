"""Read-only real saved/published custom-asset freeze rejection audit."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from audit_preparation_failed_run import read, sha, file_sha
from modules.platform.modules.scenarios.domain.authoring_document_v1 import read_document
from modules.platform.modules.resource_library.domain.actor_assets import ActorAssetRegistry, AssetError

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
SID = "18009594-5bdf-4acc-bfb2-866cca74d1e1"
VID = "9d0ea0da-07e5-4e19-bccc-7d710ab1cad9"
ASSET = "aw-hil-traffic-light-design"


def main():
    browser = BASE / "browser"
    published = read(browser / "negative-published-scene.json")
    attempt = read(browser / "negative-freeze-attempt.json")
    supplemental = read(BASE / "supplemental-negative-freeze-http.json")
    store = ROOT / "modules/platform/services/platform-api/data"
    scene_path = store / "scenarios" / (SID + ".json")
    asset_path = store / "management/resources/actor-asset-2355e88cdbbe7a1a84d2c0aa4787f67f52d95133198f0b3cf6d8e499b3f38e5f.json"
    protected = {str(path.relative_to(ROOT)): file_sha(path) for path in (scene_path, asset_path)}
    persisted = read(scene_path)
    version = next(row for row in persisted["versions"] if row["id"] == VID)
    document = read_document(version["snapshot"]).model_dump(mode="json", exclude_none=True)
    public = published["response"]["data"]
    assert published["status"] == 200 and published["method"] == "POST" and published["path"].endswith(SID + "/versions")
    assert public["scenarioId"] == SID and public["versionId"] == VID and public["version"] == version["version"] == "v2"
    assert public["storageVerified"] is True and public["engineVerified"] is False
    assert public["document"] == document and public["sha256"] == sha(document) == "97fc46a0011a2fdfa233857beb1f568e104331950da597cb35b4575c030edefe"
    assert len(document["actors"]) == 2 and sum(actor["role"] == "ego" and actor["kind"] == "vehicle" for actor in document["actors"]) == 1
    lamp = next(actor for actor in document["actors"] if actor["assetId"] == ASSET)
    ego = next(actor for actor in document["actors"] if actor["role"] == "ego")
    assert ego["assetId"] == "carla-native-" + ego["assetDigest"] and ego["assetVersion"] == 1
    asset = read(asset_path)["record"]
    assert lamp["assetVersion"] == asset["version"] == 1 and lamp["kind"] == asset["config"]["kind"] == "traffic-light"
    assert lamp["role"] == "static" and lamp.get("blueprintId") is asset["config"].get("blueprintId") is None
    assert lamp["assetDigest"] == asset["config"]["source"]["sha256"] == "55f7bbe4b85c8df78d611bdd03ab6a5a6c5e088e91557f765ed784016e0465c2"
    assert asset.get("qualityReview") is asset.get("engineAssetBinding") is asset.get("carlaContent") is None
    try:
        ActorAssetRegistry.require_quality_review(None, asset)
        raise AssertionError("actual unreviewed asset must be rejected")
    except AssetError as error:
        assert "quality_review_missing" in str(error)
    for exchange in (published, attempt["preflight"]):
        raw = BASE / exchange["rawResponsePath"]
        assert file_sha(raw) == exchange["rawResponseSha256"] and read(raw) == exchange["response"]
    preflight = attempt["preflight"]["response"]["data"]
    assert preflight["scenarioId"] == SID and preflight["scenarioVersionId"] == VID and preflight["readyToFreeze"] is False
    assert preflight["checks"][0]["code"] == "quality_review_missing" and preflight["checks"][0]["blocking"] is True
    assert {row["assetId"] for row in preflight["assetReferences"]} == {ego["assetId"], ASSET}
    assert attempt["postSent"] is attempt["newTaskCreated"] is attempt["newRunCreated"] is False
    assert supplemental["method"] == "POST" and supplemental["path"] == "/api/v1/exam/tasks" and supplemental["httpStatus"] == 422
    assert supplemental["actor"] == {"id": "06cadef7-d9c3-4ee1-99dc-3c30e00c5a56", "role": "operator"}
    assert supplemental["loginHTTPStatus"] == 200 and supplemental["credentialsOrTokensRecorded"] is False
    response_path = BASE / "supplemental-negative-freeze-422-response.json"
    assert read(response_path) == supplemental["response"] and supplemental["response"]["code"] == 422
    assert "quality_review_missing" in supplemental["response"]["message"]
    assert supplemental["request"]["scenarioId"] == SID and supplemental["request"]["scenarioVersionId"] == VID
    assert supplemental["requestDidNotStartRun"] is True
    assert supplemental["beforeSameScene"] == supplemental["afterSameScene"] == {"tasks": 0, "runs": 0, "taskIds": [], "runIds": []}
    raw_requests = [(path, read(path)) for path in (browser / "raw").glob("*-request.json")]
    assert not [path for path, body in raw_requests if type(body) is dict and body.get("scenarioId") == SID]
    strip_scene = lambda value: {key: item for key, item in value.items() if key not in ("scenarioId", "scenarioVersionId")}
    assert any(type(body) is dict and body.get("scenarioId") == "b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a"
               and strip_scene(body) == strip_scene(supplemental["request"]) for _, body in raw_requests)
    tasks = [read(path) for path in (store / "management/exam/tasks").glob("*.json")]
    scene_tasks = [row for row in tasks if row["scenarioId"] == SID]
    assert scene_tasks == []
    baseline = read(BASE / "existing-data-baseline.json")["files"]
    prior_asset_digest = next(value for path, value in baseline.items() if Path(path).name == asset_path.name)
    assert file_sha(asset_path) == prior_asset_digest
    assert all(file_sha(ROOT / path) == digest for path, digest in protected.items())
    names = ["24-custom-lamp-complete-saved.png", "25-custom-lamp-published.png", "26-custom-lamp-preflight-blocked.png", "27-custom-lamp-freeze-blocked.png"]
    report = {
        "contractVersion": "aw-hil.custom-asset-negative-independent-review/1", "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
        "result": "complete-real-published-scene-blocked-before-formal-execution", "negativeGateAccepted": True,
        "scenarioId": SID, "scenarioVersionId": VID, "documentSha256": sha(document),
        "completeSceneSavedAndExplicitlyPublished": True, "nativeEgoAssetId": ego["assetId"],
        "customAsset": {"assetId": ASSET, "assetVersion": 1, "sourceSha256": lamp["assetDigest"], "kind": "traffic-light", "nativeBlueprint": None},
        "browserFlow": {"actualSavedPublishedScreenshotsReviewed": True, "actualServerPreflightCode": "quality_review_missing",
                        "freezeClicked": True, "postSent": False, "classification": "ordinary-user browser blocked on preflight before freeze HTTP; not a browser POST422"},
        "supplementalHttp": {"classification": supplemental["evidenceKind"], "actor": supplemental["actor"], "method": "POST",
                            "path": "/api/v1/exam/tasks", "httpStatus": 422, "code": "quality_review_missing",
                            "responseSha256": file_sha(response_path), "onlyChangedPositiveRequestFields": ["scenarioId", "scenarioVersionId"]},
        "newTasksForScene": 0, "newRunsForScene": 0, "customQualificationUnchangedFromPreGapBaseline": True,
        "publishedDocumentMatchesActualStoredVersion": True, "protectedFilesUnchangedDuringAudit": True,
        "protectedFileSha256": protected,
        "screenshots": [{"path": str((browser / name).relative_to(ROOT)), "sha256": file_sha(browser / name), "manuallyViewed": True} for name in names],
        "gateMeaning": "Stored complete scene and direct authenticated freeze refusal are verified. First actual blocker is missing quality review; no engine/content qualification has been passed or fabricated.",
        "selfAuthoredAssetEngineEffective": False, "contentPackageAccepted": False, "gap1Accepted": False, "productionAccepted": False,
        "notPerformed": ["browser", "HTTP", "service", "world", "account", "business/source edits"], "errors": [],
    }
    (BASE / "custom-asset-negative-independent-review.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({key: report[key] for key in ("result", "negativeGateAccepted", "newTasksForScene", "customQualificationUnchangedFromPreGapBaseline", "contentPackageAccepted")}, ensure_ascii=False))


if __name__ == "__main__": main()
