"""Actual reference reads and honest S6 blockers, without generated fake output."""
import asyncio
from copy import deepcopy
import hashlib
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import export_readiness as readiness
from app.schemas import SceneDocument
from test_asset_routes import RAW as GLB
from test_documents import asset, example
from test_road_routes import RAW as ROAD_RAW, ROAD
from test_vehicle_dynamics_routes import config, resource
from test_authoring_export import standard_definition

BASE = "/api/v1/scene-editor/exports/preflight"
HEADERS = {"X-AW-User": "operator", "Authorization": "Bearer test-fixture"}
DIGEST = hashlib.sha256(GLB).hexdigest()
REF = {"resourceId": "dyn-1", "resourceVersion": 1, "resourceType": "vehicle"}


def document():
    value = example()
    value["road"] = deepcopy(ROAD)
    value["actors"] = [value["actors"][0]]
    value["actors"][0].update(assetId="fixture", dynamicsProfile=REF)
    value["environment"] = {"weather": "clear"}
    return value


def registered():
    value = asset()
    value["source"]["sha256"] = DIGEST
    value["dynamicsProfile"] = REF
    return {**value, "status": "active", "available": True}


def handler(calls, *, changed=None):
    def upstream(request):
        calls.append(request)
        assert request.method == "GET"
        assert request.headers["x-aw-user"] == "operator"
        assert request.headers["authorization"] == HEADERS["Authorization"]
        path = request.url.path
        if path.endswith("/original"):
            return httpx.Response(200, content=ROAD_RAW, headers={"Content-Type": "application/octet-stream"})
        if path == "/api/v1/resources/actor-assets/fixture":
            assert request.url.params["version"] == "1"
            value = registered()
            if changed: changed(value)
            return httpx.Response(200, json={"code": 0, "contract": "aw-hil.actor-assets/1", "data": value})
        if "/versions/1/files/" in path:
            return httpx.Response(200, content=GLB, headers={"Content-Type": "model/gltf-binary"})
        if path == "/api/v1/resources/dyn-1":
            return httpx.Response(200, json={"code": 0, "data": resource()})
        pytest.fail(f"Unexpected reference read {request.url}")
    return upstream


def client(callback, timeout=3):
    app = FastAPI()
    app.include_router(readiness.create_export_readiness_router("http://platform.invalid", timeout,
                       lambda: httpx.MockTransport(callback)))
    return TestClient(app)


def codes(response):
    return {issue["code"] for issue in response.json()["data"]["issues"]}


def test_preflight_reads_real_exact_references_but_never_claims_ready(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    calls = []
    with patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})) as inspect:
        with client(handler(calls)) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": document()})
    assert response.status_code == 200
    value = response.json()["data"]
    assert value["contract"] == readiness.CONTRACT
    assert value["ready"] is False and value["engineVerified"] is False and value["productionAccepted"] is False
    assert {"missing-design-data", "tool-not-configured"} <= codes(response)
    assert any(check["name"] == "asset:fixture@1" and check["passed"] for check in value["checks"])
    assert any(check["name"] == "dynamics:dyn-1@1" and check["passed"] for check in value["checks"])
    inspect.assert_called_once()
    assert inspect.call_args.args[0] == ROAD_RAW
    assert inspect.call_args.args[1].fileSha256 == ROAD["fileSha256"]
    assert len(calls) == 4


def test_missing_or_wrong_asset_version_blueprint_and_dynamics_are_not_silently_accepted(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    for change in (lambda value: value.update(version=2), lambda value: value.update(blueprintId="vehicle.other"),
                   lambda value: value.pop("dynamicsProfile"), lambda value: value.update(available=False)):
        with patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})):
            with client(handler([], changed=change)) as api:
                response = api.post(BASE, headers=HEADERS, json={"document": document()})
        assert "asset-reference-mismatch" in codes(response)


def test_tampered_glb_and_road_originals_are_detected(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    for target, code in (("original", "road-original-hash-mismatch"), ("files", "asset-original-hash-mismatch")):
        base = handler([])
        def changed(request):
            if target in request.url.path:
                mime = "application/octet-stream" if target == "original" else "model/gltf-binary"
                return httpx.Response(200, content=b"tampered", headers={"Content-Type": mime})
            return base(request)
        with patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})):
            with client(changed) as api:
                response = api.post(BASE, headers=HEADERS, json={"document": document()})
        assert code in codes(response)


def test_reference_reads_are_authenticated_and_request_paths_cannot_be_supplied():
    calls = []
    with client(handler(calls)) as api:
        assert api.post(BASE, json={"document": document()}).status_code == 401
        assert api.post(BASE, headers=[("X-AW-User", "a"), ("X-AW-User", "b")], json={"document": document()}).status_code == 401
        assert api.post(BASE + "?source=C:/private", headers=HEADERS, json={"document": document()}).status_code == 400
        assert api.post(BASE, headers=HEADERS, json={"document": document(), "command": "execute"}).status_code == 400
        assert api.post(BASE, headers={**HEADERS, "Content-Type": "text/plain"}, content=b"{}").status_code == 415
    assert calls == []


def test_document_validation_and_request_size_are_bounded_before_platform_access(monkeypatch):
    calls = []
    with client(handler(calls)) as api:
        invalid = document(); invalid["actors"][0]["pose"]["yawDeg"] = 500
        response = api.post(BASE, headers=HEADERS, json={"document": invalid})
        assert response.status_code == 422 and "invalid-document" in codes(response)
        with patch.object(readiness, "MAX_DOCUMENT_BYTES", 32):
            assert api.post(BASE, headers=HEADERS, json={"document": document()}).status_code == 413
    assert calls == []


def test_road_inspection_failure_and_missing_tools_are_separate_blockers(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    for failure, code in ((ValueError("lane links broken"), "road-inspection-failed"),
                          (readiness.RoadgenUnavailable("missing XSD"), "road-tool-not-configured")):
        with patch.object(readiness, "inspect_xodr", side_effect=failure):
            with client(handler([])) as api:
                response = api.post(BASE, headers=HEADERS, json={"document": document()})
        assert code in codes(response) and "tool-not-configured" in codes(response)


def test_actual_asam_road_inspector_checks_the_readback_bytes(monkeypatch):
    # Mirrors normal app.main startup. The test still uses the real installed,
    # digest-locked ASAM schema rather than a patched inspector.
    from app.tool_configuration import configure_tools
    configure_tools()
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    with client(handler([])) as api:
        response = api.post(BASE, headers=HEADERS, json={"document": document()})
    assert response.status_code == 200
    assert any(check["name"] == "road-original" and check["passed"] for check in response.json()["data"]["checks"])
    assert response.json()["data"]["ready"] is False


def test_same_asset_instances_cannot_sneak_in_a_different_dynamics_reference(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    value = document(); other = deepcopy(value["actors"][0]); other.update(id="other", role="traffic")
    other.pop("dynamicsProfile"); value["actors"].append(other)
    with patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})):
        with client(handler([])) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": value})
    assert "asset-reference-mismatch" in codes(response)


def test_duplicate_asset_instances_do_not_skip_per_instance_blueprint_identity(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    value = document(); other = deepcopy(value["actors"][0]); other.update(id="other", role="traffic", blueprintId="vehicle.other")
    value["actors"].append(other)
    # The existing document contract catches this before source-file work.
    with client(handler([])) as api:
        response = api.post(BASE, headers=HEADERS, json={"document": value})
    assert response.status_code == 422 and "invalid-document" in codes(response)


def test_asset_permissions_and_dynamics_hash_mismatch_are_reported_as_reference_failures(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    base = handler([])
    def rejected(request):
        if request.url.path == "/api/v1/resources/actor-assets/fixture":
            return httpx.Response(403, json={"code": 403, "message": "no read permission"})
        if request.url.path == "/api/v1/resources/dyn-1":
            broken = resource(); broken["config"]["nativePhysics"]["params"]["massKg"] = 2100
            return httpx.Response(200, json={"code": 0, "data": broken})
        return base(request)
    with patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})):
        with client(rejected) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": document()})
    assert {"platform-read-rejected", "invalid-dynamics-profile"} <= codes(response)


def test_design_diagnostics_reject_undefined_behaviors_and_environment_values():
    value = document(); value["actors"][0]["behaviors"] = [{"action": "cut-in", "trigger": {
        "type": "time", "value": 5, "comparison": "at-least"}}]
    value["environment"] = {"weather": "fog", "timeOfDay": "night", "roadState": "wet"}
    issues = readiness.design_issues(SceneDocument.model_validate(value))
    assert {"behavior-semantics-incomplete", "missing-design-data"} <= {issue["code"] for issue in issues}
    assert any(issue["field"] == "document.environment.standardDefinition" for issue in issues)
    assert any(issue["field"] == "document.environment.clockTime" for issue in issues)
    text = "；".join(issue["message"] for issue in issues)
    for required in ("类别", "参考系", "最大转角", "轮径", "轮距", "局部轴位",
                     "最大速度", "加速度", "减速度"):
        assert required in text


def test_distance_diagnostic_does_not_select_an_undefined_distance_reference():
    value = document()
    target = deepcopy(value['actors'][0]); target.update(id='lead', role='traffic')
    value['actors'].append(target)
    value['actors'][0]['behaviors'] = [{'action': 'stop', 'trigger': {
        'type': 'distance', 'targetId': 'lead', 'value': 5, 'comparison': 'at-most'}}]
    issues = readiness.design_issues(SceneDocument.model_validate(value))
    assert any(issue['code'] == 'distance-semantics-incomplete'
               and issue['field'] == 'document.actors.0.behaviors.0.trigger' for issue in issues)


def test_reused_vehicle_asset_standard_definition_clears_all_instance_design_issues():
    value = document()
    second = deepcopy(value["actors"][0])
    second["id"] = "traffic-2"
    second["role"] = "traffic"
    second["pose"] = {"x": 10, "y": 0, "yawDeg": 0}
    value["actors"].append(second)
    value["environment"] = {"weather": "clear", "standardDefinition": {
        "schemaVersion": "aw-hil.standard-environment-definition/1",
        "dateTime": "2026-12-22T12:00:00", "animation": False,
        "cloudState": "free", "sun": {"intensityLux": 100000, "azimuthRad": 0, "elevationRad": 1},
        "fogVisualRangeM": 10000, "precipitation": {"type": "dry", "intensity": 0},
        "source": {"kind": "design", "reference": "fixture"}}}
    row = registered()
    row["standardDefinition"] = {
        **standard_definition(), "modelSha256": DIGEST,
        "modelToVehicle": {"translationM": {"x": 0, "y": 0, "z": 0},
                            "rotationDeg": {"x": 0, "y": 0, "z": 0},
                            "rotationOrder": "XYZ"}}
    upstream = handler([])
    def complete(request):
        if request.url.path == "/api/v1/resources/actor-assets/fixture":
            return httpx.Response(200, json={"code": 0, "contract": "aw-hil.actor-assets/1", "data": row})
        return upstream(request)
    with patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})):
        with client(complete) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": value})
    assert response.status_code == 200
    issues = response.json()["data"]["issues"]
    assert not any(issue["field"].endswith("assetId") and issue["code"] == "missing-design-data" for issue in issues)


def test_esmini_status_never_calls_a_missing_tool_and_version_is_measured(monkeypatch, tmp_path):
    from app.esmini_runner import EsminiUnavailable
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    with patch('app.esmini_runner.probe', side_effect=EsminiUnavailable('not configured')):
        assert readiness.esmini_status()["status"] == "not-configured"
    with patch('app.esmini_runner.probe', return_value={'version':'3.9.0','sha256':'a'*64}) as run:
        status = readiness.esmini_status()
        assert status["status"] == "version-locked" and status["version"] == "3.9.0"
        assert run.call_count == 1
    with patch('app.esmini_runner.probe', side_effect=EsminiUnavailable('bad runtime digest')):
        assert readiness.esmini_status()["status"] == "not-configured"


def test_total_response_budget_prevents_unbounded_asset_reads(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    with patch.object(readiness, "MAX_TOTAL_BYTES", 10):
        with client(handler([])) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": document()})
    assert "response-size-limit" in codes(response)


def test_asset_read_parallelism_is_at_most_four():
    state = {"active": 0, "max": 0}
    async def slow(request):
        state["active"] += 1; state["max"] = max(state["max"], state["active"])
        await asyncio.sleep(.002)
        state["active"] -= 1
        return httpx.Response(200, content=GLB, headers={"Content-Type": "model/gltf-binary"})
    async def run():
        async with httpx.AsyncClient(base_url="http://platform.invalid", transport=httpx.MockTransport(slow)) as upstream:
            admission = readiness.ExportAdmission(upstream)
            await asyncio.gather(*(admission.get(f"/asset-{i}", limit=readiness.MAX_GLB_BYTES, mime="model/gltf-binary") for i in range(13)))
    asyncio.run(run())
    assert state["max"] == 4


def test_timeout_cancels_all_active_reference_tasks(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    state = {"active": 0, "cancelled": 0}
    async def slow(request):
        state["active"] += 1
        try:
            await asyncio.sleep(5)
            return httpx.Response(200)
        except asyncio.CancelledError:
            state["cancelled"] += 1
            raise
        finally:
            state["active"] -= 1
    value = document(); value["road"] = {"source": "carla-map", "mapName": "Town03", "roadMu": .8}
    with client(slow, timeout=.02) as api:
        response = api.post(BASE, headers=HEADERS, json={"document": value})
    assert response.status_code == 502 and "read-timeout" in codes(response)
    assert state["active"] == 0 and state["cancelled"] == 1


def test_compressed_or_oversized_metadata_does_not_pass_asset_check(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    base = handler([])
    def compressed(request):
        if request.url.path == "/api/v1/resources/actor-assets/fixture":
            return httpx.Response(200, content=b"{}", headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
        return base(request)
    value = document(); value["road"] = {"source": "carla-map", "mapName": "Town03", "roadMu": .8}
    with client(compressed) as api:
        result = api.post(BASE, headers=HEADERS, json={"document": value})
    assert "invalid-response-type" in codes(result) or "asset-read-failed" in codes(result)
    assert not any(check["name"].startswith("asset:") and check["passed"] for check in result.json()["data"]["checks"])


def test_static_diagnostic_budget_rejects_many_instances_before_reference_reads(monkeypatch):
    calls = []
    value = document()
    for index in range(30):
        actor = deepcopy(value["actors"][0]); actor.update(id=f"npc-{index}", role="traffic")
        value["actors"].append(actor)
    with patch.object(readiness, "MAX_DIAGNOSTIC_BYTES", 12_000):
        with client(handler(calls)) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": value})
    assert response.status_code == 413 and "export-diagnostics-size-limit" in codes(response)
    assert response.json()["data"]["checks"] == [] and response.json()["data"]["ready"] is False
    assert calls == []


def test_final_diagnostic_budget_rejects_growth_without_partial_success(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    value = document()
    static = {"code": 0, "message": "导出准入检查完成，阶段 6 尚未通过", "data": {
        "contract": readiness.CONTRACT, "ready": False, "checks": [],
        "issues": readiness.design_issues(SceneDocument.model_validate(value)),
        "engineVerified": False, "productionAccepted": False}}
    import json
    budget = len(json.dumps(static, ensure_ascii=False, separators=(",", ":")).encode()) + 30
    calls = []
    with patch.object(readiness, "MAX_DIAGNOSTIC_BYTES", budget), patch.object(readiness, "inspect_xodr", return_value=({"passed": True}, {})):
        with client(handler(calls)) as api:
            response = api.post(BASE, headers=HEADERS, json={"document": value})
    assert calls
    assert response.status_code == 413 and "export-diagnostics-size-limit" in codes(response)
    assert response.json()["data"]["checks"] == [] and response.json()["data"]["ready"] is False
