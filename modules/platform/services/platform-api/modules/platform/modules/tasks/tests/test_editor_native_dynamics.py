"""Native editor profile freezing through real private platform stores and HTTP."""
from copy import deepcopy

import pytest

from . import test_editor_native_execution as fixtures
from modules.platform.modules.resource_library.domain.actor_assets import referenced_dynamics_versions
from modules.platform.modules.scenarios.contracts.official_scene_contract import DYNAMICS_PLAN_SCHEMA, official_hash
from modules.platform.modules.tasks.domain.authoring_execution import plan_hash


REF = {"resourceId": "native-dyn", "resourceVersion": 1, "resourceType": "vehicle"}


def profile(mass=1650.):
    return {"model": "tesla-model3", "nativePhysics": {
        "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": "vehicle.tesla.model3",
        "targetCarlaVersion": "1.0", "source": "协议测试参数，非实车标定", "params": {"massKg": mass}}}


def fixture(tmp_path):
    source = fixtures.source_fixture()
    source["blueprints"][1]["id"] = "vehicle.tesla.model3"
    source["blueprintsSha256"] = official_hash(source["blueprints"])
    document = fixtures.document_fixture(source)
    document["actors"][0]["dynamicsProfile"] = deepcopy(REF)
    registry = fixtures.registry_fixture(tmp_path)
    config = profile()
    registry.resources[REF["resourceId"]] = {"id": REF["resourceId"], "type": "vehicle", "version": 1,
        "status": "active", "name": "原生场景车辆参数", "config": config, "history": [],
        "capabilities": {"nativePhysics": {"sha256": plan_hash(config)}}}
    client, runtime, store, algorithm = fixtures.app_fixture(tmp_path, registry)
    runtime.gateway_client.exam_native_source.return_value = source
    return client, runtime, store, algorithm, document


def test_native_scene_save_publish_freeze_start_pins_real_profile_without_rewriting_document(tmp_path):
    client, runtime, store, _, document = fixture(tmp_path)
    saved, version = fixtures.save_publish(client, document)
    before = deepcopy(runtime.scenario_versions[saved["id"]])
    path = f"/api/v1/exam/scenarios/{saved['id']}/versions/{version['id']}/preflight"
    ready = client.get(path, headers=fixtures.HEADERS)
    assert ready.status_code == 200 and ready.json()["data"]["readyToFreeze"] is True, ready.text
    response = client.post("/api/v1/exam/tasks", headers=fixtures.HEADERS,
                          json=fixtures.task_body(saved["id"], version["id"]))
    assert response.status_code == 200, response.text
    task = response.json()["data"]
    plan = task["frozen"]["scenario"]["authoringPlan"]
    assert plan["schemaVersion"] == DYNAMICS_PLAN_SCHEMA
    assert plan["document"] == document == version["snapshot"]["metadata"]["authoringDocument"]["document"]
    assert plan["documentSha256"] == version["snapshot"]["metadata"]["authoringDocument"]["sha256"]
    assert plan["dynamics"] == [{"resourceId": REF["resourceId"], "resourceVersion": 1,
                                 "configSha256": plan_hash(profile()), "config": profile()}]
    assert plan["dynamics"][0]["configSha256"] != official_hash(profile())
    started = client.post(f"/api/v1/exam/tasks/{task['id']}/start", headers=fixtures.HEADERS, json={})
    assert started.status_code == 200, started.text
    assert runtime.gateway_client.exam_request.call_args.args[3] == task["frozen"]
    assert store.get(task["id"], fixtures.ACTOR)["frozen"] == task["frozen"]
    assert runtime.scenario_versions[saved["id"]] == before
    assert not (tmp_path / "exam/official-scenes").exists()
    refs = referenced_dynamics_versions(runtime._actor_asset_registry.resources,
                                        runtime.scenarios, runtime.scenario_versions, REF["resourceId"])
    assert any(row["resourceVersion"] == 1 for row in refs)


@pytest.mark.parametrize("change", ["missing", "retired", "version", "blueprint", "digest", "parameter"])
def test_invalid_native_profile_is_rejected_before_scenario_persistence(tmp_path, change):
    client, runtime, store, _, document = fixture(tmp_path)
    resources = runtime._actor_asset_registry.resources
    row = resources[REF["resourceId"]]
    if change == "missing":
        resources.clear()
    elif change == "retired":
        row["status"] = "retired"
    elif change == "version":
        document["actors"][0]["dynamicsProfile"]["resourceVersion"] = 2
    elif change == "blueprint":
        row["config"]["model"] = "nissan-patrol"
        row["config"]["nativePhysics"]["blueprintId"] = "vehicle.nissan.patrol"
        row["capabilities"]["nativePhysics"]["sha256"] = plan_hash(row["config"])
    elif change == "digest":
        row["capabilities"]["nativePhysics"]["sha256"] = "0" * 64
    else:
        row["config"]["nativePhysics"]["params"]["unsupportedInventedSetting"] = 1.
        row["capabilities"]["nativePhysics"]["sha256"] = plan_hash(row["config"])
    response = client.post("/api/v1/scenarios", headers=fixtures.HEADERS,
                           json={"snapshot": fixtures.to_snapshot(fixtures.SceneDocument.model_validate(document))})
    assert response.status_code in {409, 422}, response.text
    assert not runtime.scenarios and not runtime.scenario_versions
    assert store.list(fixtures.ACTOR) == []
    runtime.gateway_client.exam_request.assert_not_called()


def test_native_frozen_version_survives_upgrade_but_rejects_same_version_tampering(tmp_path):
    client, runtime, store, _, document = fixture(tmp_path)
    saved, version = fixtures.save_publish(client, document)
    response = client.post("/api/v1/exam/tasks", headers=fixtures.HEADERS,
                          json=fixtures.task_body(saved["id"], version["id"]))
    assert response.status_code == 200, response.text
    task = response.json()["data"]
    resource = runtime._actor_asset_registry.resources[REF["resourceId"]]
    resource["history"] = [{"version": 1, "config": deepcopy(resource["config"])}]
    resource.update(version=2, config=profile(1900.))
    resource["capabilities"]["nativePhysics"]["sha256"] = plan_hash(resource["config"])
    started = client.post(f"/api/v1/exam/tasks/{task['id']}/start", headers=fixtures.HEADERS, json={})
    assert started.status_code == 200, started.text
    assert runtime.gateway_client.exam_request.call_args.args[3] == task["frozen"]
    runtime.gateway_client.exam_request.reset_mock()
    resource["history"][0]["config"] = profile(1750.)
    rejected = client.post(f"/api/v1/exam/tasks/{task['id']}/start", headers=fixtures.HEADERS, json={})
    assert rejected.status_code == 409 and "native_editor_version_changed" in rejected.text
    runtime.gateway_client.exam_request.assert_not_called()
    assert store.get(task["id"], fixtures.ACTOR)["frozen"] == task["frozen"]


def test_native_historical_document_remains_readable_without_live_profiles_or_carla(tmp_path):
    client, runtime, _, _, document = fixture(tmp_path)
    saved, version = fixtures.save_publish(client, document)
    runtime._actor_asset_registry.resources.clear()
    runtime.gateway_client.exam_native_source.side_effect = ConnectionError("isolated offline fixture")
    count = runtime.gateway_client.exam_native_source.await_count
    response = client.get(f"/api/v1/scenarios/{saved['id']}/versions/{version['id']}")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["snapshot"]["metadata"]["authoringDocument"]["document"] == document
    assert runtime.gateway_client.exam_native_source.await_count == count
