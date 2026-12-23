"""Read-only package gate: real contract bytes, mocked runner only for HTTP logic."""
import hashlib, tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.authoring_export_routes import create_authoring_export_router
from app.schemas import ActorAsset
from app.authoring_export import verify_package
from test_authoring_export import scene,standard_definition
from test_export_readiness import handler,registered,HEADERS,REF
from test_asset_routes import RAW as GLB
from test_road_routes import RAW as ROAD_RAW

BASE='/api/v1/scene-editor/exports/package'


def successful_validation(xosc_bytes, road, duration_s, **kwargs):
    """Synthetic engine seam with reparsable 0.01s evidence, never live data."""
    from app.authoring_export import _name
    from app.esmini_runner import _csv_evidence
    document = __import__('app.schemas', fromlist=['SceneDocument']).SceneDocument.model_validate(payload()['document'])
    headers = ['Index [-]', 'TimeStamp [s]']
    for index, actor in enumerate(document.actors):
        headers.extend([f'#{index} Entity_Name [-]', f'#{index} Current_Speed [m/s]',
                        f'#{index} World_Position_X [m]', f'#{index} World_Position_Y [m]',
                        f'#{index} World_Position_Z [m]', f'#{index} World_Heading_Angle [rad]'])
    lines = [','.join(headers)]
    for frame in range(round(duration_s * 100) + 2):
        values = [str(frame), f'{frame / 100:.2f}']
        for actor in document.actors:
            values.extend([_name(actor.id), str(actor.speedMps), str(actor.pose.x), str(actor.pose.y),
                           str(actor.pose.z), str(__import__('math').radians(actor.pose.yawDeg))])
        lines.append(','.join(values))
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / 'trajectory.csv'; source.write_text('\n'.join(lines), encoding='utf8')
        evidence = _csv_evidence(source, [_name(a.id) for a in document.actors], duration_s)
    return {'passed': True, 'status': 'passed', 'processSucceeded': True, 'durationS': duration_s,
            'xoscSha256': hashlib.sha256(xosc_bytes).hexdigest(), 'xodrSha256': hashlib.sha256(road).hexdigest(),
            **evidence}


def payload():
    document=scene();document.actors[0].assetId='fixture';document.actors[0].dynamicsProfile=__import__('app.schemas',fromlist=['VehicleDynamicsReference']).VehicleDynamicsReference.model_validate(REF)
    document.road.fileSha256=document.road.sourceFileId=hashlib.sha256(ROAD_RAW).hexdigest()
    return {'document':document.model_dump(mode='json',exclude_none=True)}


def test_export_package_is_gated_by_real_runner_result_and_includes_metadata():
    row=registered();definition=standard_definition();definition.update(modelSha256=hashlib.sha256(GLB).hexdigest(),modelToVehicle={'translationM':{'x':0,'y':0,'z':0},'rotationDeg':{'x':0,'y':0,'z':0},'rotationOrder':'XYZ'})
    row['standardDefinition']=definition
    upstream=handler([])
    def complete(request):
        if request.url.path=='/api/v1/resources/actor-assets/fixture':
            return httpx.Response(200,json={'code':0,'contract':'aw-hil.actor-assets/1','data':row})
        return upstream(request)
    app=FastAPI();app.include_router(create_authoring_export_router('http://platform.invalid',5,lambda:httpx.MockTransport(complete)))
    with patch('app.authoring_export_routes.inspect_xodr',return_value=({'passed':True},{})),patch('app.authoring_export_routes.run_esmini',return_value={'passed':False,'detail':'missing full clock'}) as runner:
        with TestClient(app) as client:
            result=client.post(BASE,headers=HEADERS,json=payload())
    assert result.status_code==422 and 'missing full clock' in result.json()['message']
    assert runner.call_args.args[2]==20
    with patch('app.authoring_export_routes.inspect_xodr',return_value=({'passed':True},{})),patch('app.authoring_export_routes.run_esmini',side_effect=successful_validation):
        with TestClient(app) as client:
            result=client.post(BASE,headers=HEADERS,json=payload())
    assert result.status_code==200,result.text[:500]
    assert result.headers['content-type']=='application/zip'
    back=verify_package(result.content)
    assert back['manifest']['validated'] is True
    assert 'assets/fixture@1.json' in back['manifest']['files']
    assert 'dynamics/dyn-1@1.json' in back['manifest']['files']
    assert result.headers['X-Engine-Verified']=='false'


def test_export_does_not_bypass_asset_hash_and_identity_checks():
    calls=[]
    app=FastAPI();app.include_router(create_authoring_export_router('http://platform.invalid',3,lambda:httpx.MockTransport(handler(calls,changed=lambda row:row.update(version=2)))))
    with patch('app.authoring_export_routes.inspect_xodr',return_value=({'passed':True},{})),patch('app.authoring_export_routes.run_esmini',side_effect=AssertionError('must not execute')):
        with TestClient(app) as client:
            result=client.post(BASE,headers=HEADERS,json=payload())
    assert result.status_code==409
    assert all(call.method=='GET' for call in calls)


def test_export_rejects_invalid_authorization_header_before_forwarding():
    calls = []
    app = FastAPI()
    app.include_router(create_authoring_export_router('http://platform.invalid', 3,
                       lambda: httpx.MockTransport(handler(calls))))
    with TestClient(app) as client:
        result = client.post(BASE, headers={**HEADERS, 'Authorization': 'Bearer hidden\x01token'}, json=payload())
    assert result.status_code == 401
    assert calls == []
    assert 'hidden' not in result.text


def test_unexpected_export_failure_never_exposes_internal_exception_contents():
    app = FastAPI()
    app.include_router(create_authoring_export_router('http://platform.invalid', 3,
                       lambda: httpx.MockTransport(handler([]))))
    with patch('app.authoring_export_routes.inspect_xodr', side_effect=RuntimeError('private-path-and-credentials')):
        with TestClient(app) as client:
            result = client.post(BASE, headers=HEADERS, json=payload())
    assert result.status_code == 422
    assert 'private-path' not in result.text
    assert result.json()['outcomeUnknown'] is False
