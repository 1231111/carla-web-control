"""Direct official JSON publication uses authoritative profiles, not client physics."""
from copy import deepcopy

import pytest

from . import test_editor_native_dynamics as dynamics
from . import test_editor_native_execution as scenes
from modules.platform.modules.scenarios.api.official import OfficialScenes
from modules.platform.modules.scenarios.contracts.official_scene_contract import DYNAMICS_PLAN_SCHEMA
from modules.platform.modules.tasks.domain.authoring_execution import plan_hash


def publish(client, document):
    return client.post("/api/v1/exam/official-scenes", headers=scenes.HEADERS, json={"document":document})


def freeze(client, record):
    return client.post("/api/v1/exam/tasks", headers=scenes.HEADERS,
                       json=scenes.task_body(record["scenarioId"],record["versionId"]))


def test_imported_native_json_publishes_freezes_and_starts_authoritative_profile(tmp_path):
    client,runtime,store,_,document=dynamics.fixture(tmp_path)
    before=deepcopy(document)
    response=publish(client,document)
    assert response.status_code==200,response.text
    record=response.json()["data"];plan=record["plan"]
    assert plan["schemaVersion"]==DYNAMICS_PLAN_SCHEMA and plan["document"]==before
    assert plan["dynamics"]==[{"resourceId":dynamics.REF["resourceId"],"resourceVersion":1,
        "configSha256":plan_hash(dynamics.profile()),"config":dynamics.profile()}]
    assert record["sourceKind"]=="carla-official" and record["ownerId"]==scenes.ACTOR["id"]
    path=f"/api/v1/exam/scenarios/{record['scenarioId']}/versions/{record['versionId']}/preflight"
    ready=client.get(path,headers=scenes.HEADERS)
    assert ready.status_code==200 and ready.json()["data"]["readyToFreeze"] is True,ready.text
    frozen=freeze(client,record)
    assert frozen.status_code==200,frozen.text
    task=frozen.json()["data"]
    assert task["frozen"]["scenario"]["authoringPlan"]==plan
    started=client.post(f"/api/v1/exam/tasks/{task['id']}/start",headers=scenes.HEADERS,json={})
    assert started.status_code==200,started.text
    assert runtime.gateway_client.exam_request.call_args.args[3]==task["frozen"]
    assert store.get(task["id"],scenes.ACTOR)["frozen"]==task["frozen"]
    assert document==before and runtime.scenarios=={} and runtime.scenario_versions=={}


@pytest.mark.parametrize("change",["missing","retired","version","blueprint","digest","parameter"])
def test_imported_invalid_profile_rejects_before_publishing_or_freezing(tmp_path,change):
    client,runtime,store,_,document=dynamics.fixture(tmp_path)
    resources=runtime._actor_asset_registry.resources;row=resources[dynamics.REF["resourceId"]]
    if change=="missing":resources.clear()
    elif change=="retired":row["status"]="retired"
    elif change=="version":document["actors"][0]["dynamicsProfile"]["resourceVersion"]=2
    elif change=="blueprint":
        row["config"]["model"]="nissan-patrol"
        row["config"]["nativePhysics"]["blueprintId"]="vehicle.nissan.patrol"
        row["capabilities"]["nativePhysics"]["sha256"]=plan_hash(row["config"])
    elif change=="digest":row["capabilities"]["nativePhysics"]["sha256"]="0"*64
    else:
        row["config"]["nativePhysics"]["params"]["inventedSetting"]=1.
        row["capabilities"]["nativePhysics"]["sha256"]=plan_hash(row["config"])
    response=publish(client,document)
    assert response.status_code==422 and "native_dynamics_invalid" in response.text,response.text
    assert not (tmp_path/"exam"/"official-scenes").exists()
    assert store.list(scenes.ACTOR)==[]
    runtime.gateway_client.exam_request.assert_not_called()


def test_imported_profile_upgrade_preserves_pinned_version_and_rejects_history_tampering(tmp_path):
    client,runtime,store,_,document=dynamics.fixture(tmp_path)
    published=publish(client,document)
    assert published.status_code==200,published.text
    record=published.json()["data"]
    frozen=freeze(client,record)
    assert frozen.status_code==200,frozen.text
    task=frozen.json()["data"]
    resource=runtime._actor_asset_registry.resources[dynamics.REF["resourceId"]]
    resource["history"]=[{"version":1,"config":deepcopy(resource["config"])}]
    resource.update(version=2,config=dynamics.profile(1900.))
    resource["capabilities"]["nativePhysics"]["sha256"]=plan_hash(resource["config"])
    path=f"/api/v1/exam/tasks/{task['id']}/start"
    assert client.post(path,headers=scenes.HEADERS,json={}).status_code==200
    runtime.gateway_client.exam_request.reset_mock()
    resource["history"][0]["config"]=dynamics.profile(1750.)
    rejected=client.post(path,headers=scenes.HEADERS,json={})
    assert rejected.status_code==422 and "native_dynamics_version_changed" in rejected.text
    assert freeze(client,record).status_code==422
    assert store.get(task["id"],scenes.ACTOR)["frozen"]==task["frozen"]
    runtime.gateway_client.exam_request.assert_not_called()


def test_imported_native_dynamics_history_read_is_offline_and_owner_checked(tmp_path):
    client,runtime,_,_,document=dynamics.fixture(tmp_path)
    published=publish(client,document)
    assert published.status_code==200,published.text
    record=published.json()["data"]
    runtime._actor_asset_registry.resources.clear()
    runtime.gateway_client.exam_native_source.side_effect=ConnectionError("isolated offline fixture")
    count=runtime.gateway_client.exam_native_source.await_count
    path=f"/api/v1/exam/official-scenes/{record['scenarioId']}/versions/{record['versionId']}"
    response=client.get(path,headers=scenes.HEADERS)
    assert response.status_code==200 and response.json()["data"]==record
    assert client.get(path,headers={"X-AW-User":"other"}).status_code==403
    assert runtime.gateway_client.exam_native_source.await_count==count


def test_imported_native_dynamics_owner_is_checked_before_live_source_reads(tmp_path):
    client,runtime,_,_,document=dynamics.fixture(tmp_path)
    published=publish(client,document)
    assert published.status_code==200,published.text
    record=published.json()["data"]
    runtime.gateway_client.exam_native_source.reset_mock()
    path=f"/api/v1/exam/scenarios/{record['scenarioId']}/versions/{record['versionId']}/preflight"
    response=client.get(path,headers={"X-AW-User":"other"})
    assert response.status_code==403,response.text
    runtime.gateway_client.exam_native_source.assert_not_awaited()


def test_imported_native_dynamics_source_drift_rejects_freeze_start_and_late_source_change(tmp_path):
    client,runtime,store,_,document=dynamics.fixture(tmp_path)
    published=publish(client,document)
    assert published.status_code==200,published.text
    record=published.json()["data"]
    frozen=freeze(client,record)
    assert frozen.status_code==200,frozen.text
    task=frozen.json()["data"]
    source=deepcopy(runtime.gateway_client.exam_native_source.return_value)
    drift=deepcopy(source);drift["weather"]["wetness"]+=1.
    runtime.gateway_client.exam_native_source.return_value=drift
    rejected=freeze(client,record)
    assert rejected.status_code==422 and "native_source_changed" in rejected.text,rejected.text
    rejected=client.post(f"/api/v1/exam/tasks/{task['id']}/start",headers=scenes.HEADERS,json={})
    assert rejected.status_code==422 and "native_source_changed" in rejected.text,rejected.text
    runtime.gateway_client.exam_native_source.side_effect=[source,drift]
    rejected=freeze(client,record)
    assert rejected.status_code==409 and "native_source_changed" in rejected.text,rejected.text
    assert len(store.list(scenes.ACTOR))==1
    assert store.get(task["id"],scenes.ACTOR)["frozen"]==task["frozen"]
    runtime.gateway_client.exam_request.assert_not_called()


@pytest.mark.parametrize("field",["nativeSource","dynamics"])
def test_import_cannot_supply_source_or_frozen_directory(tmp_path,field):
    client,runtime,_,_,document=dynamics.fixture(tmp_path)
    response=client.post("/api/v1/exam/official-scenes",headers=scenes.HEADERS,
                         json={"document":document,field:[]})
    assert response.status_code==422,response.text
    runtime.gateway_client.exam_native_source.assert_not_awaited()
    assert not (tmp_path/"exam"/"official-scenes").exists()


def test_legacy_default_official_store_remains_readable_without_profiles_or_fresh_source(tmp_path):
    client,runtime,_,_,document=dynamics.fixture(tmp_path)
    document["actors"][0].pop("dynamicsProfile")
    source=runtime.gateway_client.exam_native_source.return_value
    legacy=OfficialScenes(tmp_path/"exam"/"official-scenes").publish(document,source,scenes.ACTOR)
    assert legacy["plan"]["schemaVersion"]=="aw-hil.official-scene-plan/1"
    runtime._actor_asset_registry.resources.clear()
    runtime.gateway_client.exam_native_source.side_effect=ConnectionError("offline old default scene")
    ready=client.get(f"/api/v1/exam/scenarios/{legacy['scenarioId']}/versions/{legacy['versionId']}/preflight",
                     headers=scenes.HEADERS)
    assert ready.status_code==200 and ready.json()["data"]["readyToFreeze"] is True,ready.text
    runtime.gateway_client.exam_native_source.assert_not_awaited()
