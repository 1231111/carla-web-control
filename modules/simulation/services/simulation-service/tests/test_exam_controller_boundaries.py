import asyncio
from unittest.mock import Mock,patch

import pytest
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from interfaces.http.exam_controller import create_exam_router


def app(factory,enabled=True):
    application=FastAPI();application.include_router(create_exam_router(factory,execution_key='deployment-execution-key',enabled=enabled));return application


def test_invalid_json_is_422_without_factory_side_effect_and_auth_still_first():
    factory=Mock()
    client=TestClient(app(factory))
    for payload in (b'{',b'{"runId":"r","runId":"other"}',b'{"runId":"r","value":NaN}'):
        assert client.post('/api/engine/exam/runs/r/start',content=payload,headers={'x-aistar-execution-key':'deployment-execution-key'}).status_code==422
    assert client.post('/api/engine/exam/runs/r/start',content=b'{').status_code==401
    disabled=TestClient(app(factory,False))
    assert disabled.post('/api/engine/exam/runs/r/start',content=b'{',headers={'x-aistar-execution-key':'deployment-execution-key'}).status_code==503
    factory.assert_not_called()


def test_slow_plan_read_times_out_before_creating_a_runtime():
    factory=Mock();router=create_exam_router(factory,execution_key='deployment-execution-key',enabled=True)
    start=next(route.endpoint for route in router.routes if route.path.endswith('/start'))
    async def receive():
        await asyncio.sleep(.03)
        return {'type':'http.request','body':b'{}','more_body':False}
    request=Request({'type':'http','headers':[(b'x-aistar-execution-key',b'deployment-execution-key')],'method':'POST','path':'/','scheme':'http','server':('test',80),'client':('test',1),'query_string':b''},receive)
    timeout=asyncio.timeout
    with patch('interfaces.http.exam_controller.asyncio.timeout',side_effect=lambda seconds:timeout(.001)):
        with pytest.raises(HTTPException)as raised:asyncio.run(start('r',request))
    assert raised.value.status_code==408
    factory.assert_not_called()


def test_readiness_authenticates_before_reading_and_never_creates_a_run():
    factory=Mock();probe=Mock(return_value={"contractVersion":"aw-hil.exam-readiness/1","ready":True,"worldId":"17"})
    application=FastAPI();application.include_router(create_exam_router(factory,execution_key='deployment-execution-key',enabled=True,readiness=probe))
    client=TestClient(application)
    assert client.get('/api/engine/exam/readiness').status_code==401
    probe.assert_not_called()
    reply=client.get('/api/engine/exam/readiness',headers={'x-aistar-execution-key':'deployment-execution-key'})
    assert reply.status_code==200 and reply.json()['worldId']=='17'
    factory.assert_not_called()
    probe.side_effect=RuntimeError('archive unavailable')
    assert client.get('/api/engine/exam/readiness',headers={'x-aistar-execution-key':'deployment-execution-key'}).status_code==503
