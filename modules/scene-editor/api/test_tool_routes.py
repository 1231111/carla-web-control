"""Tool inventory and retirement boundaries; native lifecycle is exercised through the audited authoring router."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import struct
import threading
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import tool_routes as tools
from test_blender_routes import BASE as AUTHORING_BASE, HEADERS, RAW, configured


def glb(document=None):
    document = document or {"asset": {"version": "2.0"}, "meshes": [{"primitives": []}]}
    raw = json.dumps(document, separators=(',', ':')).encode()
    raw += b' ' * (-len(raw) % 4)
    return b'glTF' + struct.pack('<II', 2, 20 + len(raw)) + struct.pack('<II', len(raw), 0x4e4f534a) + raw


@pytest.fixture
def client():
    app = FastAPI(); app.include_router(tools.create_tool_router())
    with TestClient(app) as c:
        yield c


def test_tool_inventory_never_claims_missing_external_tools_ready(client, monkeypatch):
    for key in ('SCENE_EDITOR_BLENDER', 'SCENE_EDITOR_ROADGEN_HOME', 'ESMINI_BIN'):
        monkeypatch.delenv(key, raising=False)
    with patch.object(tools.blender_pipeline, 'run_process', new_callable=AsyncMock) as spawn:
        response = client.get('/api/v1/scene-editor/tools')
    spawn.assert_not_awaited()
    rows = {row['id']: row for row in response.json()['data']['tools']}
    assert set(rows) == {'roadgen', 'blender', 'scenariogeneration', 'esmini'}
    assert all(rows[k]['status'] == 'not-configured' for k in ('roadgen', 'blender', 'esmini'))


def test_blender_inventory_checks_pinned_executable_and_actual_version(client, monkeypatch, tmp_path):
    executable = tmp_path / 'blender.exe'; executable.write_bytes(b'not executed')
    monkeypatch.setenv('SCENE_EDITOR_BLENDER', str(executable))
    monkeypatch.delenv('SCENE_EDITOR_ROADGEN_HOME', raising=False)
    monkeypatch.setattr(tools.blender_pipeline, '_SLOT', threading.BoundedSemaphore(1))
    probe = {'status': 'ran', 'exitCode': 0, 'cleanupConfirmed': True,
             'stdout': 'Blender 4.5.18 LTS\n build hash: 4b433dc91dcc\n build platform: Windows\n build type: Release\n', 'stderr': ''}
    with patch.object(tools.blender_pipeline, 'blender_executable', return_value=executable) as pinned:
        with patch.object(tools.blender_pipeline, 'run_process', new_callable=AsyncMock, return_value=probe) as spawn:
            row = next(r for r in client.get('/api/v1/scene-editor/tools').json()['data']['tools'] if r['id'] == 'blender')
            assert row['status'] == 'ready' and '审核配置' in row['detail']
            pinned.assert_called_once()
            assert spawn.await_args.args[0] == [str(executable), '--version']
        with patch.object(tools.blender_pipeline, 'run_process', new_callable=AsyncMock, return_value={**probe, 'stdout': 'Blender 4.5.18 LTS\n'}):
            assert next(r for r in client.get('/api/v1/scene-editor/tools').json()['data']['tools'] if r['id'] == 'blender')['status'] == 'unavailable'
    with patch.object(tools.blender_pipeline, 'blender_executable', side_effect=tools.blender_pipeline.BlenderUnavailable('摘要不符')):
        with patch.object(tools.blender_pipeline, 'run_process', new_callable=AsyncMock) as spawn:
            assert next(r for r in client.get('/api/v1/scene-editor/tools').json()['data']['tools'] if r['id'] == 'blender')['status'] == 'unavailable'
            spawn.assert_not_awaited()


def test_blender_inventory_busy_or_cleanup_unknown_does_not_start_another_probe(monkeypatch):
    monkeypatch.setenv('SCENE_EDITOR_BLENDER', 'nominal-path-not-opened-while-busy')
    slot = threading.BoundedSemaphore(1); slot.acquire(blocking=False)
    monkeypatch.setattr(tools.blender_pipeline, '_SLOT', slot)
    with patch.object(tools.blender_pipeline, 'run_process', new_callable=AsyncMock) as spawn:
        row = tools._blender_status()
        assert row['status'] == 'unavailable' and '槽' in row['detail']
        spawn.assert_not_awaited()


def test_blender_inventory_cannot_publish_unconfirmed_ready(monkeypatch):
    monkeypatch.setenv('SCENE_EDITOR_BLENDER', 'nominal-protocol-fixture')
    with patch.object(tools.blender_pipeline, 'blender_status', new_callable=AsyncMock,
                      return_value={'status': 'ready', 'cleanupConfirmed': False}):
        assert tools._blender_status()['status'] == 'unavailable'


@pytest.mark.parametrize('change', [
    {'buffers': [{'uri': 'file:///etc/passwd'}]},
    {'images': [{'uri': 'https://external.invalid/texture.png'}]},
    {'asset': []},
    {'meshes': []},
])
def test_glb_external_resources_and_invalid_document_are_rejected(change):
    document = {'asset': {'version': '2.0'}, 'meshes': [{'primitives': []}], **change}
    with pytest.raises(ValueError):
        tools.validate_glb(glb(document))


@pytest.mark.parametrize('query,media,body', [
    ('?source=C:/private/model.glb', 'model/gltf-binary', b'ignored'),
    ('?kind=script', 'model/gltf-binary', b'ignored'),
    ('?kind=obstacle', 'application/json', b'{}'),
    ('?kind=vehicle', 'model/gltf-binary', b'invalid'),
    ('?kind=pedestrian', 'model/gltf-binary', b''),
    ('?kind=traffic-light', 'model/gltf-binary', glb()),
])
def test_old_conversion_is_explicitly_unsupported_and_points_to_audited_workflow(client, query, media, body):
    with patch.object(tools.blender_pipeline, 'export', side_effect=AssertionError('Retired conversion must never execute')):
        response = client.post('/api/v1/scene-editor/tools/blender/convert' + query, content=body, headers={'content-type': media})
    result = response.json()
    assert response.status_code == result['code'] == 410 and result['status'] == 'unsupported'
    assert result['data'] is None and result['engineVerified'] is False and result['productionAccepted'] is False
    assert result['workflow'] == {
        'profiles': AUTHORING_BASE + '/profiles',
        'process': AUTHORING_BASE + '/process',
        'assets': '/api/v1/scene-editor/assets',
    }


def test_retired_conversion_never_buffers_body_or_allocates_native_resources():
    app = FastAPI(); app.include_router(tools.create_tool_router())
    async def run():
        sent = []
        async def receive(): raise AssertionError('Retired endpoint must not read request bytes')
        async def send(message): sent.append(message)
        scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST',
                 'scheme': 'http', 'path': '/api/v1/scene-editor/tools/blender/convert',
                 'raw_path': b'/api/v1/scene-editor/tools/blender/convert', 'query_string': b'',
                 'headers': [(b'content-type', b'model/gltf-binary'), (b'content-length', b'999999999')]}
        await app(scope, receive, send)
        assert next(m['status'] for m in sent if m['type'] == 'http.response.start') == 410
    with patch.object(tools.blender_pipeline, 'export', side_effect=AssertionError('No worker')):
        asyncio.run(run())


def test_rejected_old_endpoint_leaves_audited_workflow_available_and_cleans_files(monkeypatch, tmp_path):
    app, _, directories, _ = configured(monkeypatch, tmp_path)
    app.include_router(tools.create_tool_router())
    with TestClient(app) as client:
        old = client.post('/api/v1/scene-editor/tools/blender/convert', content=RAW)
        assert old.status_code == 410
        current = client.post(AUTHORING_BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert current.status_code == 200 and current.headers['content-type'] == 'application/zip'
    assert directories and all(not path.exists() for path in directories)
