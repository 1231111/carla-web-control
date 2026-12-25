"""Sole-platform integration boundaries; transports are isolated, never production."""
import asyncio
import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import zipfile

import httpx
import pytest
from starlette.datastructures import Headers

from app.modeling_platform import ModelingPlatform, PlatformFailure, IDENTITY_CONTRACT

AUTH = {"X-AW-User": "fixture", "Authorization": "Bearer " + "a" * 43}


def run(awaitable):
    return asyncio.run(awaitable)


def test_identity_verifies_fixed_platform_and_caps_viewer():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 0, "contract": IDENTITY_CONTRACT,
            "data": {"userId": "fixture", "name": "隔离用户", "role": "viewer"}})
    platform = ModelingPlatform("http://127.0.0.1:8000", 1, httpx.MockTransport(handler))
    assert run(platform.verify(AUTH))["role"] == "viewer"
    for action in ("write", "review", "publish", "bind"):
        with pytest.raises(PlatformFailure) as error:
            run(platform.verify(AUTH, action))
        assert error.value.status == 403 and error.value.outcome_unknown is False
    assert all(request.method == "POST" and request.url.path == "/api/v1/scene-editor/identity/verify" for request in calls)
    assert all(request.url.host == "127.0.0.1" for request in calls)


@pytest.mark.parametrize("headers", [{}, {"X-AW-User": "admin"},
    Headers(raw=[(b'x-aw-user', b'fixture'), (b'x-aw-user', b'admin'), (b'authorization', b'Bearer ' + b'a' * 43)]),
    {**AUTH, "Authorization": "Bearer bad!"}])
def test_missing_or_ambiguous_identity_never_contacts_platform(headers):
    def forbidden(_):
        raise AssertionError("must not send")
    platform = ModelingPlatform("http://127.0.0.1:8000", 1, httpx.MockTransport(forbidden))
    with pytest.raises(PlatformFailure) as error:
        run(platform.verify(headers, "write"))
    assert error.value.status == 401 and error.value.outcome_unknown is False


@pytest.mark.parametrize("status", [401, 403, 404, 503])
def test_identity_failures_are_not_plaintext_echoes(status):
    platform = ModelingPlatform("http://127.0.0.1:8000", 1, httpx.MockTransport(
        lambda _: httpx.Response(status, json={"detail": AUTH['Authorization']})))
    with pytest.raises(PlatformFailure) as error:
        run(platform.verify(AUTH))
    assert AUTH['Authorization'] not in str(error.value)
    assert error.value.outcome_unknown is False


def test_write_connection_loss_is_unknown_but_explicit_prewrite_rejection_is_known():
    calls = []
    def lost(request):
        calls.append(request)
        raise httpx.ReadTimeout("private token", request=request)
    platform = ModelingPlatform("http://127.0.0.1:8000", 1, httpx.MockTransport(lost))
    with pytest.raises(PlatformFailure) as error:
        run(platform.json_request(AUTH, "POST", "/api/v1/resources/actor-assets", payload={}, writing=True, operation_id="operation-1"))
    assert len(calls) == 1 and error.value.outcome_unknown is True and error.value.operation_id == "operation-1"
    assert "private" not in str(error.value)
    platform.transport = httpx.MockTransport(lambda _: httpx.Response(409, json={"code":409,"outcomeUnknown":False}))
    with pytest.raises(PlatformFailure) as error:
        run(platform.json_request(AUTH, "POST", "/api/v1/resources/actor-assets", payload={}, writing=True))
    assert error.value.outcome_unknown is False


def platform_modules():
    package='_isolated_modeling_platform'
    if package not in sys.modules:
        root=Path(__file__).resolve().parents[5]/'modules/platform/services/platform-api/app'
        spec=importlib.util.spec_from_file_location(package,root/'__init__.py',submodule_search_locations=[str(root)])
        module=importlib.util.module_from_spec(spec);sys.modules[package]=module;spec.loader.exec_module(module)
    return {name:importlib.import_module(package+'.'+name) for name in ('actor_assets','actor_asset_files','actor_asset_bundles','authoring_schema_v1','modeling_binding')}


def delivery(tmp_path):
    """Explicit synthetic transport fixture, not native tool or engine evidence."""
    from test_asset_routes import RAW
    def sha(raw):return hashlib.sha256(raw).hexdigest()
    report={'dimensions':[2.,1.,1.], 'collisionBounds':{'min':[-1.,-.5,0.],'max':[1.,.5,1.]},
        'exportReadback':{'passed':True,'formats':{'glb':{'passed':True},'fbx':{'passed':True}}}}
    manifest={'contract':'aw-hil.modeling/1','modelId':'mdl-test-fixture','draftId':'mdl-test-fixture','version':1,
        'type':'obstacle','params':{},'units':'meter','forwardAxis':'+X','upAxis':'+Z',
        'license':{'id':'synthetic-test-only','source':'isolated protocol fixture','verified':True},
        'engineBlueprintId':None,'engineVerified':False,'productionAccepted':False,'blenderVersion':'fixture'}
    members={'source.blend':b'BLENDER-fixture-only','model.glb':RAW,'model.fbx':b'Kaydara FBX Binary  \x00\x1a\x00fixture',
        'report.json':json.dumps(report).encode(),'parametric.json':b'{"type":"obstacle","params":{}}',
        'validation.json':json.dumps({'passed':True,'checks':[{'passed':True}],'report':report}).encode()}
    manifest['hashes']={name:sha(raw) for name,raw in members.items()}
    members['manifest.json']=json.dumps(manifest).encode()
    blob=io.BytesIO()
    with zipfile.ZipFile(blob,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,raw in members.items():archive.writestr(name,raw)
    root=tmp_path/'delivery';root.mkdir();(root/'package.zip').write_bytes(blob.getvalue());(root/'manifest.json').write_bytes(members['manifest.json'])
    receipt={'files':{name:sha(raw) for name,raw in members.items()},'packageSha256':sha(blob.getvalue()),'inputIdentity':{}}
    receipt['deliverySha256']=sha(json.dumps(receipt,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
    (root/'delivery.json').write_text(json.dumps(receipt))
    return root,{'modelId':'mdl-test-fixture','type':'obstacle','name':'隔离障碍物','review':{'deliverySha256':receipt['deliverySha256']}}


def real_registry(tmp_path):
    from fastapi import FastAPI
    modules=platform_modules();resources={};audits=[]
    files=modules['actor_asset_files'].ActorAssetFileStore(tmp_path/'files')
    bundles=modules['actor_asset_bundles'].ActorAssetBundleStore(tmp_path/'bundles')
    registry=modules['actor_assets'].ActorAssetRegistry(resources,lambda row,previous:None,lambda _:[],files,bundles)
    app=FastAPI()
    app.include_router(modules['actor_assets'].create_actor_asset_router(registry,
        lambda req,action:{'id':'fixture','name':'隔离用户','role':'operator'},lambda *args,**kwargs:audits.append(args)))
    @app.post('/api/v1/scene-editor/identity/verify')
    async def verify():
        return {'code':0,'contract':IDENTITY_CONTRACT,'data':{'userId':'fixture','name':'隔离用户','role':'operator'}}
    return app,registry,resources,audits


def test_publish_registers_real_sole_registry_and_exact_files_then_replays_readonly(tmp_path):
    root,draft=delivery(tmp_path);app,registry,resources,audits=real_registry(tmp_path)
    platform=ModelingPlatform('http://127.0.0.1:8000',3,httpx.ASGITransport(app=app))
    first=run(platform.publish(AUTH,draft=draft,root=root,operation_id='publish-1'))
    assert first['version']==1 and first['platformStored'] is True and first['blueprintId'] is None
    assert len(resources)==1 and first['resourceId'] in resources
    row=registry.get(first['assetId'],1)
    assert row['config']['blueprintId'] is None and row.get('engineAssetBinding') is None
    assert row['productionBundle']['sha256']==first['packageSha256']
    count=len(audits)
    assert run(platform.publish(AUTH,draft=draft,root=root,operation_id='publish-1'))==first
    assert len(audits)==count
    public=registry.public(row)
    assert public['placementReady'] is True and public['formalReviewReady'] is False
    assert public['productionBundle']['contract']=='aw-hil.modeling/1'
    observed=run(platform.read_asset(AUTH,first))
    assert observed['asset']['assetId']==first['assetId'] and observed['packageManifest']['version']==1
    bad={**first,'sourceSha256':'f'*64}
    with pytest.raises(PlatformFailure):run(platform.read_asset(AUTH,bad))


def test_incomplete_collision_or_unverified_license_never_writes_platform(tmp_path):
    root,draft=delivery(tmp_path);calls=[]
    def only_verify(request):
        calls.append(request)
        return httpx.Response(200,json={'code':0,'contract':IDENTITY_CONTRACT,
            'data':{'userId':'fixture','name':'隔离用户','role':'operator'}})
    platform=ModelingPlatform('http://127.0.0.1:8000',1,httpx.MockTransport(only_verify))
    (root/'manifest.json').write_bytes(b'changed')
    with pytest.raises(PlatformFailure):run(platform.publish(AUTH,draft=draft,root=root,operation_id='publish-1'))
    assert len(calls)==1 and calls[0].url.path.endswith('/identity/verify')


def test_persistent_binding_updates_real_scene_and_draft_task_then_blocks_run(tmp_path, monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from app.schemas import SceneDocument
    from app.documents import to_snapshot, canonical_sha256
    from test_documents import example, asset as vehicle_asset
    from test_asset_routes import RAW
    modules=platform_modules()
    root,draft=delivery(tmp_path);app,registry,resources,_=real_registry(tmp_path)
    platform=ModelingPlatform('http://127.0.0.1:8000',3,httpx.ASGITransport(app=app))
    reference=run(platform.publish(AUTH,draft=draft,root=root,operation_id='publish-1'))
    vehicle=vehicle_asset();vehicle['assetId']='vehicle-fixture';vehicle['source']['sha256']=hashlib.sha256(RAW).hexdigest()
    frame={'schemaVersion':'aw-hil.actor-frame/1','glbSha256':vehicle['source']['sha256'],'unit':'m','handedness':'right',
        'glb':{'forward':[1,0,0],'left':[0,0,-1],'up':[0,1,0],'origin':[0,0,0]},
        'collision':{'forward':[1,0,0],'left':[0,1,0],'up':[0,0,1],'origin':[0,0,0]},
        'source':{'method':'manual-review','reference':'isolated fixture'},'engineVerified':False}
    registry.create(vehicle,raw=RAW,frame=frame,recorder='fixture')
    document=example();document['actors']=document['actors'][:1]+[{
        'id':'obstacle-actor','role':'static','kind':'obstacle','name':'已有障碍物','assetId':'old-obstacle','assetVersion':1,
        'blueprintId':'static.old','pose':{'x':10,'y':5,'z':0,'yawDeg':0},'speedMps':0}]
    document=SceneDocument.model_validate(document)
    scene={'id':'scene-1','projectId':'project-1','snapshot':to_snapshot(document,'scene-1'),'currentVersionId':'version-old'}
    versions={};tasks={'task-1':{'id':'task-1','projectId':'project-1','status':'draft','updatedAt':'time-old','runIds':[],
        'scenarioVersionId':'version-old','executionConfig':{},'evaluationConfig':{}}}
    persisted={};seen=[]
    def content_hash(value):
        return hashlib.sha256(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    def freeze_task(task):
        version=versions[task['scenarioVersionId']]
        binding={'scenarioId':'scene-1','versionId':version['id'],'snapshot':version['snapshot'],'snapshotHash':content_hash(version['snapshot'])}
        return {'pendingAuthoringAssets':modules['modeling_binding'].freeze_candidates(binding,registry)}
    provider=SimpleNamespace(users={'fixture':{'id':'fixture','name':'隔离用户','role':'operator'}},test_tasks=tasks,
        _task_derived_status=lambda task:task['status'],_task_view=deepcopy,_now=lambda:'time-new',
        _resolve_scenario_version=lambda identity:(scene,versions[identity]),_freeze_task_inputs=freeze_task,
        _audit=lambda *args,**kwargs:None,management_store=SimpleNamespace(save=lambda kind,record:persisted.update({record['id']:deepcopy(record)})),
        ok=lambda data:JSONResponse({'code':0,'data':data}))
    monkeypatch.setenv('AW_HIL_RUN_IDENTITIES',json.dumps({'fixture':{'role':'operator','sha256':hashlib.sha256(('a'*43).encode()).hexdigest()}}))
    app.include_router(modules['modeling_binding'].create_modeling_binding_router(lambda:provider))
    @app.get('/api/v1/scenarios/scene-1')
    async def get_scene():return {'code':0,'data':scene}
    @app.put('/api/v1/scenarios/scene-1')
    async def put_scene(request:Request):
        seen.append('scene-put');payload=await request.json()
        assert request.headers['if-match']=='"'+scene['snapshot']['metadata']['authoringDocument']['sha256']+'"'
        registry.validate_scene(payload['snapshot'],require_frame=True,verify_files=True)
        scene['snapshot']=payload['snapshot'];return {'code':0,'data':scene}
    @app.post('/api/v1/scenarios/scene-1/versions')
    async def publish_scene():
        seen.append('scene-publish');version={'id':'version-new','scenarioId':'scene-1','snapshot':deepcopy(scene['snapshot'])}
        versions['version-new']=version;return {'code':0,'data':{'versionRecord':version}}
    @app.get('/api/v1/scenarios/scene-1/versions/version-new')
    async def get_version():return {'code':0,'data':versions['version-new']}
    @app.get('/api/v1/test-tasks/task-1')
    async def get_task():return {'code':0,'data':tasks['task-1']}
    phases=[];data={'scenarioId':'scene-1','actorId':'obstacle-actor','expectedDocumentSha256':canonical_sha256(document),
        'taskId':'task-1','expectedTaskUpdatedAt':'time-old'}
    result=run(platform.bind(AUTH,reference=reference,data=data,operation_id='bind-1',checkpoint=lambda state:phases.append(deepcopy(state))))
    assert result['phase']=='SUCCEEDED' and result['executable'] is False
    assert seen==['scene-put','scene-publish']
    assert tasks['task-1']['scenarioVersionId']=='version-new' and 'task-1' in persisted
    frozen=persisted['task-1']['frozenInputs']['pendingAuthoringAssets']
    assert frozen['executable'] is False and frozen['assets'][1]['config']['blueprintId'] is None
    assert frozen['assets'][1]['productionBundle']['sha256']==reference['packageSha256']
    before=list(seen)
    reconciled=run(platform.bind(AUTH,reference=reference,data=data,operation_id='bind-1',checkpoint=lambda state:None,state=phases[-1],reconcile_only=True))
    assert reconciled['outcomeUnknown'] is False and reconciled['phase']=='SUCCEEDED' and seen==before

    # A missing destination or non-draft task is rejected before scene mutation.
    for task_status in ('submitted','completed'):
        tasks['task-1']['status']=task_status
        data['expectedDocumentSha256']=scene['snapshot']['metadata']['authoringDocument']['sha256']
        data['expectedTaskUpdatedAt']=tasks['task-1']['updatedAt']
        with pytest.raises(PlatformFailure) as failure:
            run(platform.bind(AUTH,reference=reference,data=data,operation_id='invalid-'+task_status,checkpoint=lambda state:None))
        assert failure.value.status==409 and seen==before


def test_publish_checkpoint_failure_precedes_every_platform_write(tmp_path):
    root,draft=delivery(tmp_path);calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={'code':0,'contract':IDENTITY_CONTRACT,
            'data':{'userId':'fixture','name':'隔离用户','role':'operator'}})
    platform=ModelingPlatform('http://127.0.0.1:8000',1,httpx.MockTransport(handler))
    def failed_checkpoint(state):
        assert state['phase']=='PREPARED' and state['assetRef']['version']==1
        assert len(state['assetRef']['packageSha256'])==64
        raise OSError('isolated ledger failure')
    with pytest.raises(OSError):run(platform.publish(AUTH,draft=draft,root=root,operation_id='publish-1',checkpoint=failed_checkpoint))
    assert len(calls)==1 and calls[0].url.path.endswith('/identity/verify')


def test_null_blueprint_allowed_only_for_authored_snapshot_and_formal_gate_rejects_it():
    modules=platform_modules()
    scene_models=importlib.import_module('_isolated_modeling_platform.scene_models')
    reviews=importlib.import_module('_isolated_modeling_platform.actor_asset_reviews')
    from app.schemas import SceneDocument
    from app.documents import to_snapshot
    from test_documents import example
    value=example();value['actors']=value['actors'][:1];value['actors'][0]['blueprintId']=None
    snapshot=to_snapshot(SceneDocument.model_validate(value),'scene-1')
    assert scene_models.validate_snapshot(snapshot)==[]
    legacy=json.loads(json.dumps(snapshot));legacy['metadata'].pop('authoringDocument');legacy['metadata']['source']='legacy'
    assert scene_models.validate_snapshot(legacy)
    with pytest.raises(ValueError,match='engine_blueprint_missing'):
        reviews.validate_engine_binding(None,{'blueprintId':None})
