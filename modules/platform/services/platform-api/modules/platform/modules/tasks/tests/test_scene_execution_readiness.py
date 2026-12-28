"""Published authored scene preflight and freeze guard; no engine or live data."""
from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.platform.modules.tasks.api.exam import build_exam_router
from modules.platform.modules.tasks.domain.authoring_execution import authoring_blocker


def app_client(tmp_path, freeze):
    runtime=NS(principal_from_request=lambda *_:{"id":"operator","role":"operator"},users={},
        management_store=NS(base_dir=tmp_path),ok=lambda value:{"code":0,"data":value},
        scenario_versions={"scene":[{"id":"v1","snapshot":{"sceneId":"scene"}}]},
        _freeze_authoring_plan=freeze,
        _actor_asset_registry=NS(registered_asset_ids=lambda:set()),
        gateway_client=NS(preparation_source=AsyncMock(),exam_native_source=AsyncMock(),exam_request=AsyncMock()))
    endpoint=Mock()
    app=FastAPI();app.include_router(build_exam_router(runtime,algorithm_endpoint=endpoint))
    return TestClient(app),runtime,endpoint


def test_unverified_authored_asset_reports_exact_next_step_without_task_or_algorithm_call(tmp_path):
    freeze=Mock(side_effect=ValueError("engine_asset_binding_missing：资产精确版本缺少原生模型审核绑定，未接入"))
    client,runtime,algorithm=app_client(tmp_path,freeze)
    response=client.get('/api/v1/exam/scenarios/scene/versions/v1/preflight')
    assert response.status_code==200
    result=response.json()['data']
    assert result['readyToFreeze'] is False and result['productionAccepted'] is False
    issue=result['checks'][0]
    assert issue['code']=='engine_asset_binding_missing' and issue['blocking'] is True
    assert '同一资产 ID、精确版本及原件' in issue['nextStep'] and '官方相似模型' in issue['nextStep']
    assert not (tmp_path/'exam'/'tasks').exists() and not (tmp_path/'exam'/'runs').exists()
    algorithm.json.assert_not_called();runtime.gateway_client.preparation_source.assert_not_called()


def test_direct_freeze_does_not_accept_an_old_successful_preflight_or_client_engine_claim(tmp_path):
    closure={'schemaVersion':'aw-hil.authoring-plan/1','document':{'actors':[]}}
    freeze=Mock(side_effect=[closure,ValueError('engine_asset_content_missing：同一版本缺原生内容回执')])
    client,runtime,algorithm=app_client(tmp_path,freeze)
    first=client.get('/api/v1/exam/scenarios/scene/versions/v1/preflight')
    assert first.status_code==200 and first.json()['data']['readyToFreeze'] is True
    response=client.post('/api/v1/exam/tasks',json={'scenarioId':'scene','scenarioVersionId':'v1',
        'algorithmIds':['candidate'],'engineVerified':True,'seed':7})
    assert response.status_code==422 and 'engine_asset_content_missing' in response.json()['detail']
    assert '下一步' in response.json()['detail']
    assert freeze.call_count==2
    algorithm.json.assert_not_called();runtime.gateway_client.preparation_source.assert_not_called()
    assert not (tmp_path/'exam'/'tasks').exists()


def test_readiness_is_exact_to_version_not_a_saved_or_latest_scene(tmp_path):
    freeze=Mock(return_value={'document':{'actors':[{'id':'ego'}]}})
    client,_,_=app_client(tmp_path,freeze)
    passed=client.get('/api/v1/exam/scenarios/scene/versions/v1/preflight')
    assert passed.json()['data']['scenarioVersionId']=='v1'
    assert passed.json()['data']['actorCount']==1
    assert client.get('/api/v1/exam/scenarios/scene/versions/v2/preflight').status_code==404
    assert freeze.call_count==1


def test_road_marking_blocker_explains_dependent_rule_cannot_be_ignored():
    issue=authoring_blocker(ValueError('road_marking_runtime_not_integrated：对象crosswalk路面标线原生语义未接入'))
    assert issue['field']=='document.actors.kind'
    assert '依赖它的判定' in issue['nextStep'] and '禁止静默忽略' in issue['nextStep']


def test_anonymous_preflight_cannot_read_scenes_or_engine_qualifications(tmp_path):
    freeze=Mock()
    client,runtime,_=app_client(tmp_path,freeze)
    runtime.principal_from_request=lambda *_:None
    assert client.get('/api/v1/exam/scenarios/scene/versions/v1/preflight').status_code==401
    freeze.assert_not_called()


def test_missing_or_invalid_seed_is_rejected_before_scene_or_independent_service_reads(tmp_path):
    freeze=Mock();client,runtime,algorithm=app_client(tmp_path,freeze)
    for seed in (None,True,-1,2**32,'7'):
        payload={'scenarioId':'scene','scenarioVersionId':'v1','algorithmIds':['candidate']}
        if seed is not None:payload['seed']=seed
        response=client.post('/api/v1/exam/tasks',json=payload)
        assert response.status_code==422 and '随机种子' in response.json()['detail']
    freeze.assert_not_called();algorithm.json.assert_not_called()
    runtime.gateway_client.preparation_source.assert_not_called()
    runtime.gateway_client.exam_native_source.assert_not_called()


def test_invalid_event_grace_is_rejected_before_scene_or_independent_service_reads(tmp_path):
    freeze=Mock();client,runtime,algorithm=app_client(tmp_path,freeze)
    for grace in (None,0,61,True,'2'):
        payload={'scenarioId':'scene','scenarioVersionId':'v1','algorithmIds':['candidate'],'seed':7,'eventGraceFrames':grace}
        response=client.post('/api/v1/exam/tasks',json=payload)
        assert response.status_code==422 and '事件交付宽限' in response.json()['detail']
    freeze.assert_not_called();algorithm.json.assert_not_called()
    runtime.gateway_client.preparation_source.assert_not_called()
    runtime.gateway_client.exam_native_source.assert_not_called()


def test_published_official_plan_larger_than_frame_budget_can_be_preflighted(tmp_path):
    """A full valid native directory is configuration, not an algorithm frame."""
    from cluster_runtime.exam_contracts import MAX_FRAME_BYTES, canonical_hash
    from modules.platform.modules.scenarios.api.official import OfficialScenes
    from modules.platform.modules.scenarios.contracts.official_scene_contract import official_hash
    blueprints=[{'id':f'vehicle.fixture{i:02d}','tags':['vehicle'],'attributes':[{
        'id':'role_name','type':'String','value':'x'*60_000,'isModifiable':True,'recommendedValues':[]}]} for i in range(5)]
    weather={key:0. for key in ('precipitation','fog_density','sun_altitude_angle','sun_azimuth_angle',
        'wetness','cloudiness','wind_intensity')}
    source={'schemaVersion':'aw-hil.official-native-source/1','serverVersion':'1.0','worldId':'123',
        'mapName':'Town10HD_Opt','opendriveSha256':'1'*64,'blueprints':blueprints,
        'blueprintsSha256':official_hash(blueprints),'mapActors':[],'spawnPoints':[],'weather':weather}
    document={'schemaVersion':'aw-hil.scene-document/1','name':'大目录预检回归','durationS':10,
        'road':{'source':'carla-map','mapName':'Town10HD_Opt','roadMu':.8},
        'actors':[{'id':'ego','role':'ego','kind':'vehicle','name':'测试车辆','assetId':'official-fixture',
            'assetVersion':1,'blueprintId':blueprints[0]['id'],'pose':{'x':0,'y':0,'z':0,'yawDeg':0},'speedMps':0}],
        'environment':{'weather':'clear','nativeWeather':{'source':'software-fixture',
            'targetCarlaVersion':'1.0','parameters':weather}},'provenance':{'source':'software-fixture'}}
    published=OfficialScenes(tmp_path/'exam'/'official-scenes').publish(document,source,{'id':'operator','role':'operator'})
    closure=published['plan']
    expected_bytes=json.dumps(closure,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    assert len(expected_bytes)>MAX_FRAME_BYTES
    with pytest.raises(ValueError,match='frame_too_large'):
        canonical_hash(closure)
    client,runtime,algorithm=app_client(tmp_path,Mock())
    response=client.get(f"/api/v1/exam/scenarios/{published['scenarioId']}/versions/{published['versionId']}/preflight")
    assert response.status_code==200
    result=response.json()['data']
    assert result['readyToFreeze'] is True and result['sourceKind']=='carla-official'
    assert result['closureSha256']==sha256(expected_bytes).hexdigest()
    assert result['productionAccepted'] is False
    runtime._freeze_authoring_plan.assert_not_called();algorithm.json.assert_not_called()
    assert not (tmp_path/'exam'/'tasks').exists()
