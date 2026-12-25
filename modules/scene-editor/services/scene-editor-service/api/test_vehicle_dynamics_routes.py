"""Profile gateway HTTP boundaries; no CARLA or production storage writes."""
from copy import deepcopy
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.vehicle_dynamics_routes import (MAX_JSON, config_digest,
                                        create_vehicle_dynamics_router)
from app.schemas import Actor, ActorAsset
from app.document_routes import Library, Failure
from app.documents import to_snapshot
from app.schemas import SceneDocument
from test_documents import asset, example, PlatformFixture, USER

BASE = "/api/v1/scene-editor/vehicle-dynamics"
AUTH = {"X-AW-User": "operator", "Authorization": "Bearer fixture-only"}


def config(mass=1850):
    return {"model": "tesla-model3", "nativePhysics": {
        "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": "vehicle.tesla.model3",
        "targetCarlaVersion": "1.0", "source": "独立参数资料 fixture", "params": {"massKg": mass}}}


def resource(version=1, value=None):
    value = value or config()
    return {"id": "dyn-1", "version": version, "type": "vehicle", "name": "测试动力学档案",
            "config": value, "history": [], "status": "active",
            "capabilities": {"nativePhysics": {"sha256": config_digest(value)}}}


def response(data, status=200):
    return httpx.Response(status, json={"code": 0 if status == 200 else status,
                                       "message": "平台回执", "data": data})


def session(handler, timeout=1):
    app = FastAPI()
    app.include_router(create_vehicle_dynamics_router("http://platform.invalid", timeout,
                       lambda: httpx.MockTransport(handler)))
    return TestClient(app)


def test_schema_reference_is_vehicle_only_and_old_documents_do_not_gain_fields():
    old_actor = example()["actors"][0]
    assert "dynamicsProfile" not in Actor.model_validate(old_actor).model_dump(mode="json")
    assert "dynamicsProfile" not in ActorAsset.model_validate(asset()).model_dump(mode="json")
    reference = {"resourceId": "dyn-1", "resourceVersion": 1, "resourceType": "vehicle"}
    actor = Actor.model_validate({**old_actor, "dynamicsProfile": reference})
    assert actor.model_dump()["dynamicsProfile"] == reference
    with pytest.raises(ValueError):
        Actor.model_validate({**example()["actors"][-1], "dynamicsProfile": reference})
    with pytest.raises(ValueError):
        ActorAsset.model_validate({**asset(), "kind": "pedestrian", "dynamicsProfile": reference})


def test_identity_is_required_once_and_passed_to_the_platform():
    calls = []
    def handler(request):
        calls.append(request)
        assert request.headers["x-aw-user"] == "operator"
        assert request.headers["authorization"] == AUTH["Authorization"]
        assert request.url.query == b"type=vehicle"
        return response({"resources": []})
    with session(handler) as client:
        assert client.get(BASE).status_code == 401
        assert client.get(BASE, headers=[("X-AW-User", "a"), ("X-AW-User", "b")]).status_code == 401
        assert client.get(BASE, headers=AUTH).json()["data"] == {"profiles": [], "total": 0}
    assert len(calls) == 1


def test_capabilities_are_the_unmodified_platform_matrix():
    matrix = {"schemaVersion": "aw-hil.dynamics-capability-matrix/1", "productionAccepted": False,
              "parameters": [{"key": "massKg", "versions": {"1.0": {"status": "supported"}}}]}
    def handler(request):
        assert request.url.path == "/api/v1/dynamics/capability-matrix"
        return response(matrix)
    with session(handler) as client:
        assert client.get(BASE + "/capabilities", headers=AUTH).json()["data"] == matrix


def test_list_and_exact_history_preserve_configuration_and_hash():
    current = resource(2, config(1950))
    current["history"] = [{"version": 1, "config": config()}]
    with session(lambda request: response({"resources": [current, {"config": {"model": "other"}}]})
                 if request.url.query else response(current)) as client:
        data = client.get(BASE, headers=AUTH).json()["data"]
        assert data["profiles"][0]["config"] == config(1950)
        old = client.get(BASE + "/dyn-1/versions/1", headers=AUTH).json()["data"]
        assert old["config"] == config() and old["resourceVersion"] == 1
        assert old["sha256"] == config_digest(config())
        assert client.get(BASE + "/dyn-1/versions/3", headers=AUTH).status_code == 404


def test_wrong_hash_duplicate_versions_and_wrong_identity_are_rejected():
    bad_hash = resource(); bad_hash["capabilities"]["nativePhysics"]["sha256"] = "0" * 64
    duplicate = resource(); duplicate["history"] = [{"version": 1, "config": config()}]
    for row in (bad_hash, duplicate, {**resource(), "id": "other"}):
        with session(lambda request: response(row)) as client:
            assert client.get(BASE + "/dyn-1/versions/1", headers=AUTH).status_code >= 400


def test_create_writes_once_then_independently_reads_the_exact_version():
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            assert json.loads(request.content) == {"type": "vehicle", "name": "测试动力学档案", "config": config()}
        return response(resource())
    with session(handler) as client:
        result = client.post(BASE, headers=AUTH, json={"name": "测试动力学档案", "config": config()})
        assert result.status_code == 200 and result.json()["data"]["storageVerified"] is True
    assert calls == [("POST", "/api/v1/resources"), ("GET", "/api/v1/resources/dyn-1")]


def test_update_checks_expected_version_preserves_curves_and_reads_back():
    old = resource(); wanted = config(1950)
    wanted["nativePhysics"]["params"]["torqueCurve"] = [[0, 500], [5000, 400]]
    updated = resource(2, wanted); updated["history"] = [{"version": 1, "config": old["config"]}]
    calls = []
    def handler(request):
        calls.append(request.method)
        if len(calls) == 1:
            return response(old)
        if request.method == "PUT":
            assert json.loads(request.content)["config"] == wanted
        return response(updated)
    with session(handler) as client:
        result = client.put(BASE + "/dyn-1", headers=AUTH,
                            json={"name": old["name"], "config": wanted, "expectedVersion": 1})
        assert result.status_code == 200 and result.json()["data"]["config"] == wanted
    assert calls == ["GET", "PUT", "GET"]


def test_stale_update_and_invalid_payload_do_not_write():
    calls = []
    def handler(request):
        calls.append(request.method)
        return response(resource(2))
    with session(handler) as client:
        result = client.put(BASE + "/dyn-1", headers=AUTH,
                            json={"name": "档案", "config": config(), "expectedVersion": 1})
        assert result.status_code == 409 and result.json()["outcomeUnknown"] is False
        for payload in ({"name": "档案", "config": {}}, {"name": "档案", "config": config(), "type": "vehicle"}):
            assert client.post(BASE, headers=AUTH, json=payload).status_code == 422
        assert client.post(BASE, headers=AUTH, content=b'{"name":"a","name":"b"}').status_code == 400
    assert calls == ["GET"]


@pytest.mark.parametrize("failure", ["timeout", "readback", "bad-envelope"])
def test_write_unknown_never_retries(failure):
    calls = []
    def handler(request):
        calls.append(request.method)
        if failure == "timeout":
            raise httpx.ReadTimeout("fixture", request=request)
        if failure == "bad-envelope":
            return httpx.Response(200, json={"code": 0, "data": []})
        return response(resource() if request.method == "POST" else resource(value=config(2000)))
    with session(handler) as client:
        result = client.post(BASE, headers=AUTH, json={"name": "测试动力学档案", "config": config()})
        assert result.status_code == 502 and result.json()["outcomeUnknown"] is True
    assert calls.count("POST") == 1


def test_explicit_permission_rejection_is_known_and_never_replayed():
    calls = []
    def handler(request):
        calls.append(request.method)
        return response(None, 403)
    with session(handler) as client:
        result = client.post(BASE, headers=AUTH, json={"name": "测试动力学档案", "config": config()})
        assert result.status_code == 403 and result.json()["outcomeUnknown"] is False
    assert calls == ["POST"]


def test_request_and_response_sizes_are_bounded():
    calls = []
    def handler(request):
        calls.append(request.method)
        return httpx.Response(200, content=b" " * (MAX_JSON + 1), headers={"Content-Type": "application/json"})
    with session(handler) as client:
        assert client.post(BASE, headers=AUTH, content=b" " * (MAX_JSON + 1)).status_code == 413
        assert client.get(BASE, headers=AUTH).status_code == 502
    assert calls == ["GET"]


def test_document_write_and_readback_check_the_exact_asset_dynamics_reference():
    import asyncio
    reference = {"resourceId": "dyn-1", "resourceVersion": 1, "resourceType": "vehicle"}
    raw = example()
    for actor in raw["actors"]:
        if actor["kind"] == "vehicle":
            actor["dynamicsProfile"] = reference
    document = SceneDocument.model_validate(raw)
    requests = []
    def handler(request):
        requests.append(str(request.url))
        assert request.url.path == "/api/v1/resources/actor-assets/vehicle-fixture"
        assert request.url.params["version"] == "1"
        return response({"assetId": "vehicle-fixture", "version": 1, "kind": "vehicle",
                         "blueprintId": "vehicle.tesla.model3", "available": True,
                         "dynamicsProfile": reference})
    async def run():
        async with httpx.AsyncClient(base_url="http://platform.invalid", transport=httpx.MockTransport(handler)) as client:
            await Library(client).check_vehicle_dynamics(document)
    asyncio.run(run())
    assert len(requests) == 1  # One read for multiple instances of the same version.


def test_document_dynamics_asset_version_or_default_mismatch_is_rejected():
    import asyncio
    raw = example(); raw["actors"][0]["dynamicsProfile"] = {"resourceId": "dyn-1", "resourceVersion": 1}
    document = SceneDocument.model_validate(raw)
    async def run(row):
        async with httpx.AsyncClient(base_url="http://platform.invalid",
                     transport=httpx.MockTransport(lambda _: response(row))) as client:
            await Library(client).check_vehicle_dynamics(document)
    base = {"assetId": "vehicle-fixture", "version": 1, "kind": "vehicle",
            "blueprintId": "vehicle.tesla.model3", "available": True}
    for row in (base, {**base, "version": 2}, {**base, "available": False},
                {**base, "dynamicsProfile": {"resourceId": "other", "resourceVersion": 1, "resourceType": "vehicle"}}):
        with pytest.raises(Failure):
            asyncio.run(run(row))
