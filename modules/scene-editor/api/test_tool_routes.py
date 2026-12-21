"""Offline tool HTTP boundaries. Importer processes are replaced only in boundary tests."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from pathlib import Path
import struct
import threading
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import tool_routes as tools


def glb(document=None):
    document = document or {"asset":{"version":"2.0"},"meshes":[{"primitives":[]}]}
    raw = json.dumps(document,separators=(',',':')).encode()
    raw += b' ' * (-len(raw) % 4)
    return b'glTF'+struct.pack('<II',2,20+len(raw))+struct.pack('<II',len(raw),0x4e4f534a)+raw


@pytest.fixture
def client():
    app=FastAPI(); app.include_router(tools.create_tool_router())
    with TestClient(app) as c:
        yield c


def test_tool_inventory_never_claims_missing_external_tools_ready(client,monkeypatch):
    for key in ('SCENE_EDITOR_BLENDER','SCENE_EDITOR_ROADGEN_HOME','ESMINI_BIN'):
        monkeypatch.delenv(key,raising=False)
    with patch.object(tools.subprocess,'run',side_effect=AssertionError('No tools configured')):
        response=client.get('/api/v1/scene-editor/tools')
    rows={row['id']:row for row in response.json()['data']['tools']}
    assert set(rows)=={'roadgen','blender','scenariogeneration','esmini'}
    assert all(rows[k]['status']=='not-configured' for k in ('roadgen','blender','esmini'))


def test_blender_inventory_checks_actual_version(client,monkeypatch,tmp_path):
    executable=tmp_path/'blender.exe'; executable.write_bytes(b'not executed')
    monkeypatch.setenv('SCENE_EDITOR_BLENDER',str(executable))
    with patch.object(tools,'_version',return_value='Blender 4.5.18 LTS'):
        assert next(r for r in client.get('/api/v1/scene-editor/tools').json()['data']['tools'] if r['id']=='blender')['status']=='ready'
    with patch.object(tools,'_version',return_value='Blender 4.4.0'):
        assert next(r for r in client.get('/api/v1/scene-editor/tools').json()['data']['tools'] if r['id']=='blender')['status']=='unavailable'


@pytest.mark.parametrize('change',[
    {'buffers':[{'uri':'file:///etc/passwd'}]},
    {'images':[{'uri':'https://external.invalid/texture.png'}]},
    {'asset':[]},
    {'meshes':[]},
])
def test_glb_external_resources_and_invalid_document_are_rejected(change):
    document={'asset':{'version':'2.0'},'meshes':[{'primitives':[]}],**change}
    with pytest.raises(ValueError):tools.validate_glb(glb(document))


def test_conversion_requires_supported_payload_and_never_accepts_paths(client):
    for query,media,body,status in [
        ('?source=C:/private/model.glb','model/gltf-binary',glb(),400),
        ('?kind=script','model/gltf-binary',glb(),400),
        ('','application/json',b'{}',415),
        ('','model/gltf-binary',b'invalid',422),
    ]:
        response=client.post('/api/v1/scene-editor/tools/blender/convert'+query,content=body,headers={'content-type':media})
        assert response.status_code==status
        assert response.json()['code']==status


def test_conversion_missing_blender_is_explicit_and_size_is_bounded(client,monkeypatch):
    monkeypatch.delenv('SCENE_EDITOR_BLENDER',raising=False)
    response=client.post('/api/v1/scene-editor/tools/blender/convert',content=glb(),headers={'content-type':'model/gltf-binary'})
    assert response.status_code==501 and response.json()['data'] is None
    monkeypatch.setattr(tools,'MAX_SOURCE_BYTES',20)
    response=client.post('/api/v1/scene-editor/tools/blender/convert',content=glb(),headers={'content-type':'model/gltf-binary'})
    assert response.status_code==413


def test_conversion_returns_only_verified_candidate_and_cleans_temp_files(client):
    raw=glb(); exported=glb({'asset':{'version':'2.0'},'meshes':[{'primitives':[]}],'extras':{'source':'offline test fixture'}})
    directories=[]
    def export(kind,source,output,report):
        source,output,report=map(Path,(source,output,report))
        directories.append(source.parent)
        assert source.read_bytes()==raw
        output.write_bytes(exported)
        dimensions={'lengthM':4.,'widthM':2.,'heightM':1.5}
        report.write_text(json.dumps({'kind':kind,'source':str(source),'output':str(output),
            'sourceSha256':hashlib.sha256(raw).hexdigest(),'outputSha256':hashlib.sha256(exported).hexdigest(),
            'dimensions':dimensions,'collision':{'shape':'box','dimensions':dimensions,'center':{'x':0.,'y':0.,'z':0.75},'source':'fixture'},
            'meshCount':1,'materials':[],'blender':'4.5.18 LTS','productionAccepted':False,'engineVerified':False}),encoding='utf8')
    with patch.object(tools.blender_pipeline,'export',side_effect=export):
        response=client.post('/api/v1/scene-editor/tools/blender/convert?kind=obstacle',content=raw,headers={'content-type':'model/gltf-binary'})
    assert response.status_code==200,response.text
    result=response.json()['data']
    assert base64.b64decode(result['glbBase64'])==exported
    assert result['sha256']==hashlib.sha256(exported).hexdigest()
    assert result['report']['dimensions']=={'lengthM':4.,'widthM':2.,'heightM':1.5}
    assert result['report']['productionAccepted'] is False and result['report']['engineVerified'] is False
    assert 'output' not in result['report'] and 'source' not in result['report']
    assert all(not folder.exists() for folder in directories)


def test_busy_converter_refuses_another_request_without_buffering(client):
    tools._CONVERSION_SLOT.acquire()
    try:
        response=client.post('/api/v1/scene-editor/tools/blender/convert',content=glb(),headers={'content-type':'model/gltf-binary'})
        assert response.status_code==503
    finally:tools._CONVERSION_SLOT.release()


def test_failed_native_worker_releases_slot():
    # A failed worker releases its single physical admission slot.
    app=FastAPI();app.include_router(tools.create_tool_router())
    with patch.object(tools,'convert_glb',side_effect=TimeoutError('fixture')):
        with TestClient(app) as client:
            response=client.post('/api/v1/scene-editor/tools/blender/convert',content=glb(),headers={'content-type':'model/gltf-binary'})
    assert response.status_code==504
    assert tools._CONVERSION_SLOT.acquire(blocking=False)
    tools._CONVERSION_SLOT.release()


def test_cancelled_http_request_does_not_release_running_native_worker():
    async def scenario():
        from starlette.requests import Request
        started=asyncio.Event();release=threading.Event();loop=asyncio.get_running_loop()
        def work(*_):
            loop.call_soon_threadsafe(started.set)
            if not release.wait(2):raise TimeoutError('test worker was not released')
            return {}
        async def receive():
            return {'type':'http.request','body':glb(),'more_body':False}
        request=Request({'type':'http','method':'POST','path':'/api/v1/scene-editor/tools/blender/convert',
                         'query_string':b'','headers':[(b'content-type',b'model/gltf-binary')]},receive)
        router=tools.create_tool_router()
        endpoint=next(route.endpoint for route in router.routes if route.path.endswith('/convert'))
        with patch.object(tools,'convert_glb',side_effect=work):
            task=asyncio.create_task(endpoint(request,'obstacle'))
            try:
                await asyncio.wait_for(started.wait(),1)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):await task
                assert not tools._CONVERSION_SLOT.acquire(blocking=False)
            finally:release.set()
            async with asyncio.timeout(2):
                while not tools._CONVERSION_SLOT.acquire(blocking=False):await asyncio.sleep(.001)
            tools._CONVERSION_SLOT.release()
    asyncio.run(scenario())
