"""Public facade auth precedes bounded parsing and every service side effect."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from modules.platform.modules.tasks.api.exam import build_exam_router
from modules.platform.modules.tasks.api.hil import build_hil_router
from modules.platform.modules.tasks.api.exam_http import configuration_body
from modules.platform.modules.tasks.domain.exam_tasks import ExamTasks


def client_for(tmp_path,actor):
    endpoint=Mock()
    runtime=NS(principal_from_request=lambda request,users:actor,users={},management_store=NS(base_dir=tmp_path),ok=lambda value:{"code":0,"data":value})
    app=FastAPI(); app.include_router(build_exam_router(runtime,algorithm_endpoint=endpoint));app.include_router(build_hil_router(runtime,endpoint=endpoint))
    return TestClient(app),endpoint


@pytest.mark.parametrize('path',['/api/v1/hil/devices','/api/v1/hil/signal-maps','/api/v1/hil/sessions/session/emergency-stop','/api/v1/exam/algorithms','/api/v1/exam/tasks'])
def test_anonymous_malformed_body_cannot_parse_or_call_internal_service(tmp_path,path):
    client,endpoint=client_for(tmp_path,None)
    response=client.post(path,content=b'{bad-json',headers={'Content-Type':'application/json'})
    assert response.status_code==401
    endpoint.json.assert_not_called()


@pytest.mark.parametrize('path',['/api/v1/hil/devices','/api/v1/hil/signal-maps','/api/v1/exam/algorithms'])
def test_operator_cannot_register_execution_target_even_with_malformed_body(tmp_path,path):
    client,endpoint=client_for(tmp_path,{'id':'operator','role':'operator'})
    assert client.post(path,content=b'{bad-json',headers={'Content-Type':'application/json'}).status_code==403
    endpoint.json.assert_not_called()


def test_admin_configuration_rejects_duplicate_fields_oversize_and_wrong_media(tmp_path):
    client,endpoint=client_for(tmp_path,{'id':'admin','role':'admin'})
    for path in ('/api/v1/hil/devices','/api/v1/exam/algorithms'):
        assert client.post(path,content=b'{"a":1,"a":2}',headers={'Content-Type':'application/json'}).status_code==422
        assert client.post(path,content=b'a'*262145,headers={'Content-Type':'application/json'}).status_code==413
        assert client.post(path,content=b'{}',headers={'Content-Type':'text/plain'}).status_code==415
    endpoint.json.assert_not_called()


def test_bad_algorithm_selection_rejected_before_scene_resolution_or_network(tmp_path):
    client,endpoint=client_for(tmp_path,{'id':'operator','role':'operator'})
    for identities in (None,'abc',[{}],['a','a']):
        assert client.post('/api/v1/exam/tasks',json={'scenarioId':'s','scenarioVersionId':'v','algorithmIds':identities}).status_code==422
    assert client.post('/api/v1/exam/algorithms/%3F/check',json={}).status_code==422
    assert client.post('/api/v1/hil/devices/%3F/check',json={}).status_code==422
    endpoint.json.assert_not_called()


def test_slow_configuration_body_has_a_finite_read_deadline():
    class Slow:
        headers=Headers({'content-type':'application/json'})
        async def stream(self):
            await asyncio.sleep(.03)
            yield b'{}'
    with pytest.raises(HTTPException) as raised:asyncio.run(configuration_body(Slow(),timeout=.001))
    assert raised.value.status_code==408


def test_shadow_request_checks_run_ownership_and_freezes_registered_candidate(tmp_path):
    store=ExamTasks(tmp_path/'exam');store._publish('runs','run-1',{'id':'run-1','ownerId':'owner'})
    gateway=NS(exam_request=Mock())
    async def exchange(method,run,action,payload):return {'shadowId':'shadow-1','state':'warming','frozen':payload}
    gateway.exam_request=Mock(side_effect=exchange)
    endpoint=Mock();endpoint.json.return_value={'id':'candidate','type':'control','outputMode':'control','state':'ready','check':{'status':'ready'},'configurationHash':'c'*64}
    actor={'id':'other','role':'operator'}
    runtime=NS(principal_from_request=lambda request,users:actor,users={},management_store=NS(base_dir=tmp_path),gateway_client=gateway,ok=lambda value:{'code':0,'data':value})
    app=FastAPI();app.include_router(build_exam_router(runtime,store=store,algorithm_endpoint=endpoint));client=TestClient(app)
    payload={'vehicleId':'ego','algorithmId':'candidate','stableFrames':3,'maxControlDelta':{'throttle':.1,'brake':.1,'steer':.1}}
    assert client.post('/api/v1/exam/runs/run-1/shadow',json=payload).status_code==403
    endpoint.json.assert_not_called();gateway.exam_request.assert_not_called()
    actor['id']='owner'
    response=client.post('/api/v1/exam/runs/run-1/shadow',json=payload)
    assert response.status_code==200
    assert response.json()['data']['frozen']['configurationHash']=='c'*64
    assert gateway.exam_request.call_args.args==('POST','run-1','shadow',{**payload,'configurationHash':'c'*64})
    assert client.post('/api/v1/exam/runs/run-1/shadow-activate',json={'shadowId':'shadow-1'}).status_code==200
    assert gateway.exam_request.call_args.args==('POST','run-1','shadow-activate',{'shadowId':'shadow-1'})


def test_comparison_checks_both_owners_before_reading_either_archive(tmp_path):
    store=ExamTasks(tmp_path/'exam')
    for identity,owner in (('run-1','owner'),('run-2','other')):
        store._publish('runs',identity,{'id':identity,'ownerId':owner})
    port=Mock(); actor={'id':'owner','role':'operator'}
    runtime=NS(principal_from_request=lambda request,users:actor,users={},
               management_store=NS(base_dir=tmp_path),ok=lambda value:{'code':0,'data':value})
    app=FastAPI();app.include_router(build_exam_router(runtime,store=store,archive_endpoint=port))
    client=TestClient(app)
    assert client.get('/api/v1/exam/runs/run-1/comparison/run-2').status_code==403
    port.json.assert_not_called()
    actor.clear()
    runtime.principal_from_request=lambda request,users:None
    assert client.get('/api/v1/exam/runs/run-1/comparison/run-2').status_code==401
    port.json.assert_not_called()
