"""Private-store software tests; no services, credentials or CARLA are started."""
import asyncio
from copy import deepcopy
import hashlib
import json
import math
import re
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock
import uuid

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest

from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import SceneDocument
from modules.platform.modules.scenarios.contracts.official_scene_contract import (
    EDITOR_SOURCE, official_hash, native_asset_catalog, validate_native_editor_document,
    build_editor_official_scene_plan, build_official_scene_plan, validate_official_scene_plan)
from modules.platform.modules.scenarios.domain.authoring_document_v1 import to_snapshot, read_document
from modules.platform.modules.scenarios.contracts.scene_models import SceneSnapshot, ScenarioVersionRecord, validate_snapshot
from modules.platform.modules.scenarios.contracts.requests import ScenarioCreate, ScenarioUpdate, CaptureExistingScenarioRequest
from modules.platform.modules.scenarios.application.handlers import bind__validate_scene_assets, bind__new_version_record
from modules.platform.modules.scenarios.api.router import build_router
from modules.platform.modules.system.domain import authoring_access
from modules.platform.modules.resource_library.domain.actor_assets import ActorAssetRegistry, AssetError, create_actor_asset_router
from modules.platform.modules.resource_library.infrastructure.actor_asset_files import ActorAssetFileStore
from modules.platform.modules.resource_library.tests.test_actor_assets import asset as asset_fixture, glb
from modules.platform.modules.tasks.domain.authoring_execution import freeze_native_editor_plan, plan_hash
from modules.platform.modules.tasks.domain.exam_tasks import ExamTasks
from modules.platform.modules.tasks.api.exam import build_exam_router


ACTOR={"id":"operator","role":"operator"}
HEADERS={"X-AW-User":"operator"}


def source_fixture():
    blueprints=[{"id":"static.prop.test","tags":["static"],"attributes":[]},
                {"id":"vehicle.test","tags":["vehicle"],"attributes":[]}]
    return {"schemaVersion":"aw-hil.official-native-source/1","serverVersion":"1.0","worldId":"123",
        "mapName":"Carla/Maps/Town10HD_Opt","opendriveSha256":"a"*64,
        "blueprints":blueprints,"blueprintsSha256":official_hash(blueprints),"mapActors":[],
        "spawnPoints":[{"index":0,"poseENU":{"x":0.,"y":0.,"z":.7,"yawDeg":0.}}],
        "weather":{key:0. for key in ("precipitation","fog_density","sun_altitude_angle","sun_azimuth_angle","wetness","cloudiness","wind_intensity")}}


def document_fixture(source=None):
    source=source or source_fixture();catalog=native_asset_catalog(source)
    ref=next(row for row in catalog["assets"] if row["kind"]=="vehicle")
    actor={key:ref[key] for key in ("assetId","assetVersion","assetDigest","blueprintId","kind")}
    actor.update(id="ego",role="ego",name="原生主车",pose={"x":0.,"y":0.,"z":.7,"yawDeg":0.},speedMps=0.,
                 route=[],evaluationRefs=["safe"])
    npc={**deepcopy(actor),"id":"npc","role":"traffic","name":"原生前车","evaluationRefs":[],
         "route":[{"x":20.,"y":0.,"z":.7},{"x":40.,"y":0.,"z":.7}]}
    npc["pose"]["x"]=20.
    return SceneDocument.model_validate({"schemaVersion":"aw-hil.scene-document/1","name":"私有软件原生编辑链",
        "durationS":4,"road":{"source":"carla-map","mapName":source["mapName"],"roadMu":.8},
        "actors":[actor,npc],"environment":{"weather":"clear","nativeWeather":{"source":"native-readback",
            "targetCarlaVersion":"1.0","parameters":source["weather"]}},
        "provenance":{"source":EDITOR_SOURCE,"sourceSha256":catalog["sourceSha256"]},
        "script":{"schemaVersion":"aw-hil.scene-script/1","template":"custom","stopLines":[],
            "events":[{"id":"npc-brake","name":"NPC停速","actorId":"npc","trigger":{"type":"time","value":.1,"comparison":"at-least"},
                "action":{"type":"set-speed","speedMps":0,"accelerationMps2":3},"durationS":1}],
            "evaluations":[{"id":"safe","metric":"collision-count","actorId":"ego","comparison":"at-most","threshold":0,"required":True}]}}
        ).model_dump(mode="json",exclude_none=True)


def registry_fixture(tmp_path):
    return ActorAssetRegistry({},lambda *_:None,lambda _:[],ActorAssetFileStore(tmp_path/"files"))


def register_custom_lamp(registry):
    raw=glb();digest=hashlib.sha256(raw).hexdigest()
    config=asset_fixture(digest,asset_id="custom-lamp",kind="traffic-light")
    config["blueprintId"]=None
    frame={"schemaVersion":"aw-hil.actor-frame/1","glbSha256":digest,"unit":"m","handedness":"right",
        "glb":{"forward":[0,0,1],"left":[1,0,0],"up":[0,1,0],"origin":[0,0,0]},
        "collision":{"forward":[0,-1,0],"left":[1,0,0],"up":[0,0,1],"origin":[0,0,0]},
        "source":{"method":"manual-review","reference":"private software geometry fixture; no engine claim"},"engineVerified":False}
    registry.create(config,raw,frame=frame,recorder="operator")
    return {"id":"lamp","name":"未验证自制灯","kind":"traffic-light","role":"static","assetId":"custom-lamp",
        "assetVersion":1,"assetDigest":digest,"pose":{"x":5.,"y":5.,"z":0.,"yawDeg":0.},"speedMps":0.,"evaluationRefs":[]}


def scene_fixture(document):
    snapshot=to_snapshot(SceneDocument.model_validate(document));snapshot["sceneId"]="original-scene"
    return {"scenarioId":"original-scene","versionId":"original-version","snapshot":snapshot,"snapshotHash":plan_hash(snapshot)}


def app_fixture(tmp_path,registry=None):
    source=source_fixture();registry=registry or registry_fixture(tmp_path)
    runtime=NS(Request=Request,Query=Query,HTTPException=HTTPException,JSONResponse=JSONResponse,
        ScenarioCreate=ScenarioCreate,ScenarioUpdate=ScenarioUpdate,CaptureExistingScenarioRequest=CaptureExistingScenarioRequest,
        copy=NS(deepcopy=deepcopy),uuid=uuid,re=re,math=math,scenarios={},scenario_versions={},projects={},
        SceneSnapshot=SceneSnapshot,ScenarioVersionRecord=ScenarioVersionRecord,AssetError=AssetError,scenario_storage=NS(data_dir=tmp_path),
        is_native=lambda snapshot:False,parse_scene_snapshot=lambda raw:SceneSnapshot.model_validate(raw).model_dump(mode="json"),
        validate_scene_snapshot=validate_snapshot,validate_snapshot=validate_snapshot,
        _actor_asset_registry=registry,management_store=NS(base_dir=tmp_path),users={},
        gateway_client=NS(exam_native_source=AsyncMock(return_value=deepcopy(source)),exam_request=AsyncMock(return_value={"state":"accepted-software-fixture"})),
        _validate_scenario_assignment=lambda *_:None,_validate_resource_ids=lambda *_:None,
        _now=lambda:"2026-12-28T00:00:00Z",_derive_scenario_code=lambda _,sid:sid,
        _unique_scenario_code=lambda _,code:code,_audit=Mock(),SCENARIO_STATUSES=("draft","active","archived"),
        ok=lambda value:{"code":0,"data":value},err=lambda status,message,**_:JSONResponse(status_code=status,content={"code":status,"message":message}),
        _freeze_authoring_plan=Mock(side_effect=AssertionError("must not substitute the old custom closure")))
    for name in ("is_authored","require_authoring_match","check_authoring_fields","authoring_fields","require_explicit_author"):
        setattr(runtime,name,getattr(authoring_access,name))
    def principal(request,*_):
        user=request.headers.get("x-aw-user")
        return {"id":user,"role":request.headers.get("x-test-role","operator")} if user else None
    def require(request,action):
        actor=principal(request)
        if actor is None:raise HTTPException(401,"login required")
        if action=="write" and actor["role"] not in {"operator","admin"}:raise HTTPException(403,"write denied")
        return actor
    runtime.principal_from_request=principal;runtime._require_perm=require
    runtime._validate_scene_assets=bind__validate_scene_assets(runtime)
    runtime._new_version_record=bind__new_version_record(runtime)
    def persist(sid):
        (tmp_path/(sid+".json")).write_text(json.dumps({"scenario":runtime.scenarios[sid],"versions":runtime.scenario_versions[sid]},sort_keys=True),encoding="utf8")
    runtime._persist_scenario=persist
    store=ExamTasks(tmp_path/"exam");algorithm=Mock()
    algorithm.json.return_value={"id":"control","state":"ready","check":{"status":"ready"},"type":"control",
        "implementationVersion":"1","configurationHash":"b"*64,"deadlineMs":1000.,"outputMode":"control",
        "selectedInputs":[{"inputId":key,"frequencyHz":20.,"required":True} for key in ("ego_state","target_speed")]}
    app=FastAPI();app.include_router(build_router(runtime));app.include_router(build_exam_router(runtime,store=store,algorithm_endpoint=algorithm))
    app.include_router(create_actor_asset_router(registry,require,runtime._audit,gateway=runtime.gateway_client))
    return TestClient(app),runtime,store,algorithm


def save_publish(client,document):
    response=client.post("/api/v1/scenarios",json={"snapshot":to_snapshot(SceneDocument.model_validate(document))},headers=HEADERS)
    assert response.status_code==200,response.text
    saved=response.json()["data"];sid=saved["id"];digest=saved["snapshot"]["metadata"]["authoringDocument"]["sha256"]
    response=client.post(f"/api/v1/scenarios/{sid}/versions",json={},headers={**HEADERS,"If-Match":'"'+digest+'"'})
    assert response.status_code==200,response.text
    version=response.json()["data"]["versionRecord"]
    return saved,version


def task_body(sid,vid):
    return {"scenarioId":sid,"scenarioVersionId":vid,"algorithmIds":["control"],"mode":"single","frameCount":5,"seed":29001,
        "sensorConfig":{},"targetSpeedMps":1.,"route":[{"x":0.,"y":0.,"z":.7},{"x":40.,"y":0.,"z":.7}],"evaluation":{"contractVersion":"aw-hil.exam-criteria/1",
            "thresholds":{"control":{"response_rate":{"operator":">=","value":1.,"unit":"ratio"}}}}}


def test_editor_save_publish_freeze_start_is_original_identity_hash_route_and_script(tmp_path):
    client,runtime,store,algorithm=app_fixture(tmp_path);document=document_fixture()
    saved,version=save_publish(client,document);sid=saved["id"];vid=version["id"]
    original=deepcopy(runtime.scenario_versions[sid]);before=(tmp_path/(sid+".json")).read_bytes()
    ready=client.get(f"/api/v1/exam/scenarios/{sid}/versions/{vid}/preflight",headers=HEADERS)
    assert ready.status_code==200 and ready.json()["data"]["readyToFreeze"] is True,ready.text
    response=client.post("/api/v1/exam/tasks",json=task_body(sid,vid),headers=HEADERS)
    assert response.status_code==200,response.text
    task=response.json()["data"];plan=task["frozen"]["scenario"]["authoringPlan"]
    assert task["scene"]["sourceKind"]=="editor-carla-official"
    assert plan["scenarioId"]==sid and plan["scenarioVersionId"]==vid
    assert plan["document"]==version["snapshot"]["metadata"]["authoringDocument"]["document"]==document
    assert plan["documentSha256"]==version["snapshot"]["metadata"]["authoringDocument"]["sha256"]
    assert plan["document"]["actors"][1]["route"]==document["actors"][1]["route"]
    assert task["frozen"]["scenario"]["script"]==document["script"]
    assert any(row["sourceId"]=="script-trigger:npc-brake" for row in task["frozen"]["safetyObservation"]["expectedSources"])
    response=client.post(f"/api/v1/exam/tasks/{task['id']}/start",json={},headers=HEADERS)
    assert response.status_code==200,response.text
    assert runtime.gateway_client.exam_request.call_args.args[3]==task["frozen"]
    assert runtime.scenario_versions[sid]==original and (tmp_path/(sid+".json")).read_bytes()==before
    assert not (tmp_path/"exam"/"official-scenes").exists()
    runtime._freeze_authoring_plan.assert_not_called()
    assert task["productionAccepted"] is False


def test_mixed_complete_document_saves_publishes_then_rejects_real_custom_quality_at_freeze(tmp_path):
    registry=registry_fixture(tmp_path);lamp=register_custom_lamp(registry)
    client,runtime,store,algorithm=app_fixture(tmp_path,registry);document=document_fixture()
    document["actors"].append(lamp);document=SceneDocument.model_validate(document).model_dump(mode="json",exclude_none=True)
    saved,version=save_publish(client,document);sid=saved["id"];vid=version["id"]
    read=client.get(f"/api/v1/scenarios/{sid}/versions/{vid}")
    assert read.status_code==200 and read.json()["data"]["snapshot"]["metadata"]["authoringDocument"]["document"]==document
    ready=client.get(f"/api/v1/exam/scenarios/{sid}/versions/{vid}/preflight",headers=HEADERS)
    assert ready.status_code==200 and ready.json()["data"]["readyToFreeze"] is False
    assert ready.json()["data"]["checks"][0]["code"]=="quality_review_missing",ready.text
    response=client.post("/api/v1/exam/tasks",json=task_body(sid,vid),headers=HEADERS)
    assert response.status_code==422 and "quality_review_missing" in response.text
    assert "ego" not in response.text and "OpenDRIVE" not in response.text
    assert store.list(ACTOR)==[];algorithm.json.assert_not_called();runtime.gateway_client.exam_request.assert_not_called()


@pytest.mark.parametrize("field",["worldId","weather","spawnPoints","blueprints"])
def test_source_drift_blocks_save_publish_freeze_start_but_not_offline_historical_read(tmp_path,field):
    client,runtime,store,_=app_fixture(tmp_path);document=document_fixture();saved,version=save_publish(client,document)
    sid=saved["id"];vid=version["id"];body=task_body(sid,vid)
    response=client.post("/api/v1/exam/tasks",json=body,headers=HEADERS);assert response.status_code==200,response.text
    task=response.json()["data"];before=(tmp_path/(sid+".json")).read_bytes();frozen=store.get(task["id"],ACTOR)
    source=source_fixture()
    if field=="worldId":source[field]="124"
    elif field=="weather":source[field]["wetness"]=1.
    elif field=="spawnPoints":source[field][0]["poseENU"]["x"]=1.
    else:
        source[field][1]["tags"].append("changed");source["blueprintsSha256"]=official_hash(source[field])
    runtime.gateway_client.exam_native_source.return_value=source
    digest=saved["snapshot"]["metadata"]["authoringDocument"]["sha256"]
    for method,path,payload,headers in (
        ("POST","/api/v1/scenarios",{"snapshot":to_snapshot(SceneDocument.model_validate(document))},HEADERS),
        ("POST",f"/api/v1/scenarios/{sid}/versions",{}, {**HEADERS,"If-Match":'"'+digest+'"'}),
        ("POST","/api/v1/exam/tasks",body,HEADERS),
        ("POST",f"/api/v1/exam/tasks/{task['id']}/start",{},HEADERS)):
        result=client.request(method,path,json=payload,headers=headers)
        assert result.status_code in {409,422} and "native_source_changed" in result.text,result.text
    assert store.get(task["id"],ACTOR)==frozen and (tmp_path/(sid+".json")).read_bytes()==before
    runtime.gateway_client.exam_request.assert_not_called()
    runtime.gateway_client.exam_native_source.side_effect=ConnectionError("offline software fixture")
    count=runtime.gateway_client.exam_native_source.await_count
    for path in (f"/api/v1/scenarios/{sid}",f"/api/v1/scenarios/{sid}/versions",f"/api/v1/scenarios/{sid}/versions/{vid}"):
        assert client.get(path).status_code==200
    assert runtime.gateway_client.exam_native_source.await_count==count


@pytest.mark.parametrize("mutation",[
    lambda d:d["actors"][0].pop("assetDigest"),
    lambda d:d["actors"][0].update(assetDigest="b"*64),
    lambda d:d["actors"][0].update(assetId="official-similar-model"),
    lambda d:d["actors"][0].update(assetVersion=2),
    lambda d:d["provenance"].update(source="arbitrary-label"),
    lambda d:d["provenance"].pop("sourceSha256"),
])
def test_public_official_publish_cannot_launder_missing_digest_labels_or_source(tmp_path,mutation):
    client,runtime,_,_=app_fixture(tmp_path);document=document_fixture();mutation(document)
    result=client.post("/api/v1/exam/official-scenes",json={"document":document},headers=HEADERS)
    assert result.status_code==422,result.text
    runtime.gateway_client.exam_native_source.assert_not_awaited()
    assert not (tmp_path/"exam"/"official-scenes").exists()


def test_js_integer_request_normalizes_new_direct_publish_but_editor_hash_never_changes(tmp_path):
    client,runtime,_,_=app_fixture(tmp_path);document=document_fixture()
    document["durationS"]=4;document["actors"][0]["speedMps"]=0;document["script"]["evaluations"][0]["threshold"]=0
    document["actors"][0].pop("behaviors")
    response=client.post("/api/v1/exam/official-scenes",json={"document":document},headers=HEADERS)
    assert response.status_code==200,response.text
    plan=response.json()["data"]["plan"];assert plan["document"]["durationS"]==4.
    assert plan["document"]["actors"][0]["assetDigest"]==document["actors"][0]["assetDigest"]
    with pytest.raises(ValueError,match="native_editor_document"):
        build_editor_official_scene_plan("s","v",document,source_fixture())


def test_custom_identity_collision_and_native_registration_namespace_are_rejected(tmp_path):
    registry=registry_fixture(tmp_path);document=document_fixture();native_id=document["actors"][0]["assetId"]
    with pytest.raises(AssetError,match="原生"):
        registry.create(asset_fixture(hashlib.sha256(glb()).hexdigest(),asset_id=native_id),glb())
    # A historical custom record with a reserved spelling still cannot become native.
    registry.resources["historical"]={"type":"actor-asset","assetId":native_id,"status":"retired"}
    with pytest.raises(ValueError,match="native_asset_collision"):
        validate_native_editor_document(document,source_fixture(),custom_asset_ids=registry.registered_asset_ids())


def test_marking_dependency_has_specific_block_before_registry_or_road_fallback(tmp_path):
    registry=registry_fixture(tmp_path);document=document_fixture()
    document["actors"].append({"id":"zebra","name":"斑马线","role":"static","kind":"road-marking","assetId":"unregistered-marking",
        "assetVersion":1,"assetDigest":"d"*64,"pose":{"x":1.,"y":1.,"z":0.,"yawDeg":0.},"speedMps":0.,"evaluationRefs":[]})
    document=SceneDocument.model_validate(document).model_dump(mode="json",exclude_none=True)
    with pytest.raises(ValueError,match="road_marking_runtime_not_integrated"):
        freeze_native_editor_plan(scene_fixture(document),registry,source_fixture())


def test_manual_weather_is_preserved_in_editor_but_formal_change_is_explicitly_not_integrated(tmp_path):
    client,runtime,store,_=app_fixture(tmp_path);document=document_fixture()
    document["environment"]["nativeWeather"].update(source="manual")
    document["environment"]["nativeWeather"]["parameters"]["wetness"]=30.
    saved,version=save_publish(client,document)
    result=client.post("/api/v1/exam/tasks",json=task_body(saved["id"],version["id"]),headers=HEADERS)
    assert result.status_code==422 and "native_weather_edit_not_integrated" in result.text,result.text
    assert read_document(version["snapshot"]).environment.nativeWeather.parameters["wetness"]==30.
    assert store.list(ACTOR)==[]


def test_catalog_is_read_only_authenticated_exact_and_has_no_glb_claim(tmp_path):
    client,runtime,_,_=app_fixture(tmp_path)
    assert client.get("/api/v1/resources/actor-assets/native-source").status_code==401
    runtime.gateway_client.exam_native_source.assert_not_awaited()
    result=client.get("/api/v1/resources/actor-assets/native-source",headers={**HEADERS,"x-test-role":"viewer"})
    assert result.status_code==200,result.text
    assert result.json()["data"]==native_asset_catalog(source_fixture())
    assert not runtime._actor_asset_registry.resources
    assert all("originalUrl" not in row and "engineVerified" not in row for row in result.json()["data"]["assets"])


def test_published_document_and_source_read_race_cannot_overwrite_or_publish_newer_draft(tmp_path):
    client,runtime,_,_=app_fixture(tmp_path);document=document_fixture();saved,_=save_publish(client,document)
    sid=saved["id"];digest=saved["snapshot"]["metadata"]["authoringDocument"]["sha256"];count=len(runtime.scenario_versions[sid])
    async def concurrent_source():
        runtime.scenarios[sid]["updatedAt"]="concurrent-write"
        return source_fixture()
    runtime.gateway_client.exam_native_source.side_effect=concurrent_source
    response=client.post(f"/api/v1/scenarios/{sid}/versions",json={},headers={**HEADERS,"If-Match":'"'+digest+'"'})
    assert response.status_code==412,response.text
    assert len(runtime.scenario_versions[sid])==count


@pytest.mark.parametrize("concurrent_change",["delete","replace"])
@pytest.mark.parametrize("operation",["update","publish"])
def test_native_source_await_cannot_save_or_publish_detached_scene(tmp_path,concurrent_change,operation):
    client,runtime,_,_=app_fixture(tmp_path);document=document_fixture();saved,_=save_publish(client,document)
    sid=saved["id"];digest=saved["snapshot"]["metadata"]["authoringDocument"]["sha256"]
    versions=deepcopy(runtime.scenario_versions[sid]);before=(tmp_path/(sid+".json")).read_bytes()
    async def source_after_concurrent_change():
        original=runtime.scenarios.pop(sid)
        if concurrent_change=="replace":runtime.scenarios[sid]=deepcopy(original)
        return source_fixture()
    runtime.gateway_client.exam_native_source.side_effect=source_after_concurrent_change
    if operation=="publish":
        result=client.post(f"/api/v1/scenarios/{sid}/versions",json={},headers={**HEADERS,"If-Match":'"'+digest+'"'})
    else:
        result=client.put(f"/api/v1/scenarios/{sid}",json={"snapshot":to_snapshot(SceneDocument.model_validate(document))},headers={**HEADERS,"If-Match":'"'+digest+'"'})
    assert result.status_code==412,result.text
    assert runtime.scenario_versions[sid]==versions and (tmp_path/(sid+".json")).read_bytes()==before


def test_old_sealed_official_plan_read_remains_unchanged(tmp_path):
    source=source_fixture();document=document_fixture();document["provenance"]={"source":"legacy"}
    for actor in document["actors"]:actor["assetId"]="legacy-official-label";actor.pop("assetDigest")
    plan=build_official_scene_plan("legacy-scene","legacy-version",document,source)
    encoded=json.dumps(plan,sort_keys=True).encode()
    assert validate_official_scene_plan(plan)==plan
    assert json.dumps(plan,sort_keys=True).encode()==encoded


@pytest.mark.parametrize("provenance",["x",[1],1,True,None,{}])
def test_invalid_nested_provenance_is_422_before_native_access_or_publication(tmp_path,provenance):
    client,runtime,_,_=app_fixture(tmp_path);document=document_fixture();document["provenance"]=provenance
    result=client.post("/api/v1/exam/official-scenes",json={"document":document},headers=HEADERS)
    assert result.status_code==422,result.text
    runtime.gateway_client.exam_native_source.assert_not_awaited()
    assert not (tmp_path/"exam"/"official-scenes").exists()


@pytest.mark.parametrize("document",[None,[],1,"x",True])
def test_non_object_document_is_rejected_before_native_access(tmp_path,document):
    client,runtime,_,_=app_fixture(tmp_path)
    result=client.post("/api/v1/exam/official-scenes",json={"document":document},headers=HEADERS)
    assert result.status_code==422
    runtime.gateway_client.exam_native_source.assert_not_awaited()


def test_ego_actor_auto_route_has_specific_preflight_next_step_and_no_task(tmp_path):
    client,runtime,store,_=app_fixture(tmp_path);document=document_fixture()
    document["actors"][0]["route"]=[{"x":0.,"y":0.,"z":.7},{"x":40.,"y":0.,"z":.7}]
    saved,version=save_publish(client,document)
    result=client.get(f"/api/v1/exam/scenarios/{saved['id']}/versions/{version['id']}/preflight",headers=HEADERS)
    assert result.status_code==200,result.text
    data=result.json()["data"];assert data["readyToFreeze"] is False
    assert data["checks"][0]["code"]=="native_vut_double_control"
    assert "route" in data["checks"][0]["nextStep"] and store.list(ACTOR)==[]


@pytest.mark.parametrize("blueprint",["static.trigger.friction","static.prop.mesh","static.unclassified"])
def test_catalog_and_fresh_native_refs_reject_world_triggers_and_external_mesh_templates(tmp_path,blueprint):
    source=source_fixture();row={"id":blueprint,"tags":["static"],"attributes":[]}
    source["blueprints"].append(row);source["blueprints"].sort(key=lambda item:item["id"])
    source["blueprintsSha256"]=official_hash(source["blueprints"])
    catalog=native_asset_catalog(source)
    assert not any(item["blueprintId"]==blueprint for item in catalog["assets"])
    document=document_fixture(source)
    document["actors"].append({"id":"unsafe-template","name":"unsupported","role":"static","kind":"obstacle",
        "assetId":"carla-native-"+official_hash(row),"assetVersion":1,"assetDigest":official_hash(row),"blueprintId":blueprint,
        "pose":{"x":5.,"y":5.,"z":0.,"yawDeg":0.},"speedMps":0.,"evaluationRefs":[]})
    document=SceneDocument.model_validate(document).model_dump(mode="json",exclude_none=True)
    with pytest.raises(ValueError,match="native_asset_kind"):
        validate_native_editor_document(document,source,require_all_native=True)


@pytest.mark.parametrize("invalid_state",["file-missing","retired"])
def test_custom_original_and_status_are_not_skipped_in_mixed_freeze(tmp_path,invalid_state):
    registry=registry_fixture(tmp_path);lamp=register_custom_lamp(registry);document=document_fixture()
    document["actors"].append(lamp);document=SceneDocument.model_validate(document).model_dump(mode="json",exclude_none=True)
    scene=scene_fixture(document)
    if invalid_state=="file-missing":(registry.files.root/(lamp["assetDigest"]+".glb")).unlink()
    else:
        from modules.platform.modules.resource_library.domain.actor_assets import asset_resource_id
        registry.resources[asset_resource_id("custom-lamp")]["status"]="retired"
    with pytest.raises(ValueError,match="asset_file_missing|退役"):
        freeze_native_editor_plan(scene,registry,source_fixture())


def test_native_map_light_catalog_binds_exact_world_manifest_pose_and_timing(tmp_path):
    source=source_fixture()
    light={"nativeActorId":100,"blueprintId":"traffic.traffic_light","poseENU":{"x":5.,"y":6.,"z":1.,"yawDeg":0.},
        "boundingBox":{"location":{"x":0.,"y":0.,"z":1.},"extent":{"x":.2,"y":.2,"z":1.},"rotation":{"pitch":0.,"yaw":0.,"roll":0.}},
        "signalTiming":{"openDriveId":"100","poleIndex":0,"group":[{"nativeActorId":100,"openDriveId":"100","poleIndex":0,"timings":{"red":10.,"yellow":3.,"green":10.}}]}}
    source["mapActors"]=[light];catalog=native_asset_catalog(source);ref=next(row for row in catalog["assets"] if row["kind"]=="traffic-light")
    document=document_fixture(source)
    document["actors"].append({**{key:ref[key] for key in ("assetId","assetVersion","assetDigest","blueprintId","nativeBinding","kind")},
        "id":"signal","name":"native map light","role":"static","pose":light["poseENU"],"speedMps":0.,"evaluationRefs":[]})
    document=SceneDocument.model_validate(document).model_dump(mode="json",exclude_none=True)
    plan=freeze_native_editor_plan(scene_fixture(document),registry_fixture(tmp_path),source)
    assert plan["actors"][-1]["sourceKind"]=="map-actor" and plan["actors"][-1]["manifestSha256"]==official_hash(light)
    bad=deepcopy(document);bad["actors"][-1]["pose"]["x"]+=1.
    with pytest.raises(ValueError,match="pose differs"):
        validate_native_editor_document(bad,source)


@pytest.mark.parametrize("corruption",["envelope-hash","metadata-source","projection"])
def test_offline_native_read_rejects_corrupt_envelope_and_compatibility_projection(tmp_path,corruption):
    client,runtime,_,_=app_fixture(tmp_path);saved,version=save_publish(client,document_fixture())
    sid=saved["id"];vid=version["id"];snapshot=runtime.scenario_versions[sid][-1]["snapshot"]
    if corruption=="envelope-hash":snapshot["metadata"]["authoringDocument"]["sha256"]="b"*64
    elif corruption=="metadata-source":snapshot["metadata"]["source"]="tampered"
    else:snapshot["egoVehicle"]["pose"]["x"]+=1.
    runtime.gateway_client.exam_native_source.reset_mock()
    runtime.gateway_client.exam_native_source.side_effect=ConnectionError("offline fixture")
    result=client.get(f"/api/v1/scenarios/{sid}/versions/{vid}")
    assert result.status_code in {409,422},result.text
    runtime.gateway_client.exam_native_source.assert_not_awaited()


def test_legacy_custom_alias_remains_readable_but_cannot_freeze_or_start_new_execution(tmp_path):
    from modules.platform.modules.scenarios.api.official import OfficialScenes
    registry=registry_fixture(tmp_path);client,runtime,store,algorithm=app_fixture(tmp_path,registry)
    source=source_fixture();document=document_fixture();document["provenance"]={"source":"legacy-official"}
    for actor in document["actors"]:actor["assetId"]="custom-lamp"
    scenes=OfficialScenes(tmp_path/"exam"/"official-scenes")
    legacy=scenes.publish(document,source,ACTOR);sid=legacy["scenarioId"];vid=legacy["versionId"]
    # Freeze before a same-ID custom record exists; this also represents an
    # existing task that must stay readable after the identity is registered.
    response=client.post("/api/v1/exam/tasks",json=task_body(sid,vid),headers=HEADERS)
    assert response.status_code==200,response.text
    task=response.json()["data"];frozen=store.get(task["id"],ACTOR)
    register_custom_lamp(registry);before=(scenes.root/(sid+".json")).read_bytes()
    read=client.get(f"/api/v1/exam/official-scenes/{sid}/versions/{vid}",headers=HEADERS)
    assert read.status_code==200 and read.json()["data"]==legacy
    result=client.post("/api/v1/exam/tasks",json=task_body(sid,vid),headers=HEADERS)
    assert result.status_code==422 and "native_asset_collision" in result.text
    result=client.post(f"/api/v1/exam/tasks/{task['id']}/start",json={},headers=HEADERS)
    assert result.status_code==422 and "native_asset_collision" in result.text
    assert store.get(task["id"],ACTOR)==frozen and (scenes.root/(sid+".json")).read_bytes()==before
    runtime.gateway_client.exam_request.assert_not_called()
