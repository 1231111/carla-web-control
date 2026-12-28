"""Official scene configuration has its own budget; algorithm frames remain bounded."""
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from cluster_runtime.exam_contracts import MAX_FRAME_BYTES, canonical_hash
from modules.platform.modules.scenarios.api.official import OfficialScenes
from modules.platform.modules.scenarios.contracts.official_scene_contract import official_hash, native_asset_catalog, EDITOR_SOURCE
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import SceneDocument
from modules.platform.modules.tasks.api.exam import build_exam_router, OFFICIAL_DOCUMENT_BYTES, OFFICIAL_PUBLISH_BYTES


def encode(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')


def app_client(tmp_path, actor=None):
    gateway=NS(exam_native_source=AsyncMock(return_value=large_official_document()[1]))
    runtime=NS(principal_from_request=lambda *_:actor,users={},management_store=NS(base_dir=tmp_path),
               gateway_client=gateway,ok=lambda value:{'code':0,'data':value},
               _actor_asset_registry=NS(registered_asset_ids=lambda:set()))
    algorithm=Mock()
    app=FastAPI();app.include_router(build_exam_router(runtime,algorithm_endpoint=algorithm))
    return TestClient(app),gateway,algorithm


def large_official_document():
    blueprints=[{'id':'vehicle.fixture','tags':['vehicle'],'attributes':[]}]
    weather={key:0. for key in ('precipitation','fog_density','sun_altitude_angle','sun_azimuth_angle',
        'wetness','cloudiness','wind_intensity')}
    source={'schemaVersion':'aw-hil.official-native-source/1','serverVersion':'1.0','worldId':'123',
        'mapName':'Town10HD_Opt','opendriveSha256':'1'*64,'blueprints':blueprints,
        'blueprintsSha256':official_hash(blueprints),'mapActors':[],'spawnPoints':[],'weather':weather}
    route=[{'x':index+.1234567890123,'y':.987654321012345,'z':.123456789012345} for index in range(4096)]
    document={'schemaVersion':'aw-hil.scene-document/1','name':'合法长路线发布软件回归','durationS':10.,
        'road':{'source':'carla-map','mapName':'Town10HD_Opt','roadMu':.8},
        'actors':[{'id':'ego','role':'ego','kind':'vehicle','name':'软件测试车辆','assetId':'official-fixture',
            'assetVersion':1,'blueprintId':'vehicle.fixture','pose':{'x':0.,'y':0.,'z':0.,'yawDeg':0.},
            'speedMps':0.,'route':route}],
        'environment':{'weather':'clear','nativeWeather':{'source':'software-fixture',
            'targetCarlaVersion':'1.0','parameters':weather}},'provenance':{'source':'software-fixture'}}
    catalog=native_asset_catalog(source);ref=catalog['assets'][0]
    document['actors'][0].update({key:ref[key] for key in ('assetId','assetVersion','assetDigest')})
    document['provenance']={'source':EDITOR_SOURCE,'sourceSha256':catalog['sourceSha256']}
    return SceneDocument.model_validate(document).model_dump(mode='json',exclude_none=True),source


def test_valid_official_document_above_frame_budget_publishes_and_reads_exact_version(tmp_path):
    document,source=large_official_document()
    assert MAX_FRAME_BYTES < len(encode(document)) < OFFICIAL_DOCUMENT_BYTES
    client,gateway,algorithm=app_client(tmp_path,{'id':'operator','role':'operator'})
    gateway.exam_native_source.return_value=source
    response=client.post('/api/v1/exam/official-scenes',content=encode({'document':document}),
                         headers={'Content-Type':'application/json'})
    assert response.status_code==200,response.text
    record=response.json()['data']
    assert record['sourceKind']=='carla-official' and record['ownerId']=='operator'
    assert record['plan']['document']['actors'][0]['route']==document['actors'][0]['route']
    assert record['productionAccepted'] is False
    read=client.get(f"/api/v1/exam/official-scenes/{record['id']}/versions/{record['versionId']}")
    assert read.status_code==200 and read.json()['data']==record
    with pytest.raises(ValueError,match='frame_too_large'):canonical_hash(document)
    algorithm.json.assert_not_called();gateway.exam_native_source.assert_awaited_once()


@pytest.mark.parametrize('size_delta,expected',[(0,200),(1,413)])
def test_document_serialized_boundary_enforced_before_native_source(tmp_path, monkeypatch, size_delta, expected):
    # An explicit transport fixture isolates this byte boundary from semantic validation.
    padding=OFFICIAL_DOCUMENT_BYTES-len(encode({'padding':''}))+size_delta
    document={'padding':'x'*padding}
    assert len(encode(document))==OFFICIAL_DOCUMENT_BYTES+size_delta
    publish=Mock(return_value={'id':'fixture','productionAccepted':False})
    monkeypatch.setattr(OfficialScenes,'publish',publish)
    monkeypatch.setattr('modules.platform.modules.scenarios.contracts.official_scene_contract.validate_native_editor_document',Mock())
    client,gateway,_=app_client(tmp_path,{'id':'operator','role':'operator'})
    response=client.post('/api/v1/exam/official-scenes',content=encode({'document':document}),
                         headers={'Content-Type':'application/json'})
    assert response.status_code==expected
    if expected==200:
        assert publish.call_args.args[0]==document
        gateway.exam_native_source.assert_awaited_once()
    else:
        gateway.exam_native_source.assert_not_awaited();publish.assert_not_called()
        assert not (tmp_path/'exam'/'official-scenes').exists()


def test_official_envelope_has_finite_limit_and_other_configuration_routes_stay_256k(tmp_path, monkeypatch):
    publish=Mock(return_value={'id':'fixture'})
    monkeypatch.setattr(OfficialScenes,'publish',publish)
    monkeypatch.setattr('modules.platform.modules.scenarios.contracts.official_scene_contract.validate_native_editor_document',Mock())
    client,gateway,algorithm=app_client(tmp_path,{'id':'admin','role':'admin'})
    compact=encode({'document':{}})
    exact=compact+b' '*(OFFICIAL_PUBLISH_BYTES-len(compact))
    assert client.post('/api/v1/exam/official-scenes',content=exact,headers={'Content-Type':'application/json'}).status_code==200
    gateway.exam_native_source.reset_mock();publish.reset_mock()
    assert client.post('/api/v1/exam/official-scenes',content=exact+b' ',headers={'Content-Type':'application/json'}).status_code==413
    gateway.exam_native_source.assert_not_awaited();publish.assert_not_called()
    for path in ('/api/v1/exam/algorithms','/api/v1/exam/tasks'):
        assert client.post(path,content=b' '*262145,headers={'Content-Type':'application/json'}).status_code==413
    algorithm.json.assert_not_called()


@pytest.mark.parametrize('actor,expected',[(None,401),({'id':'viewer','role':'viewer'},403)])
def test_official_oversize_still_authorizes_before_reading_body_or_native_source(tmp_path, actor, expected):
    client,gateway,algorithm=app_client(tmp_path,actor)
    response=client.post('/api/v1/exam/official-scenes',content=b'x'*(OFFICIAL_PUBLISH_BYTES+1),
                         headers={'Content-Type':'application/json'})
    assert response.status_code==expected
    gateway.exam_native_source.assert_not_awaited();algorithm.json.assert_not_called()


@pytest.mark.parametrize('payload',[
    b'{"document":{},"document":{}}',b'{"document":{"x":NaN}}',b'{"document":[]}',
    b'{"document":{},"nativeSource":{}}',
])
def test_new_budget_preserves_json_shape_and_native_source_authority(tmp_path, payload):
    client,gateway,_=app_client(tmp_path,{'id':'operator','role':'operator'})
    assert client.post('/api/v1/exam/official-scenes',content=payload,headers={'Content-Type':'application/json'}).status_code==422
    gateway.exam_native_source.assert_not_awaited()
