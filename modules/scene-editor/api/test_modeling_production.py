"""Real Blender + isolated HTTP workflow. Fixtures never enter production stores."""
import hashlib
import json
import os
from pathlib import Path
import time
import uuid

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modeling import ModelingStore, _sha
from app.modeling_jobs import ModelingJobs
from app.modeling_routes import create_modeling_router, _prepare_ai_submit

BLENDER = Path(os.environ.get('SCENE_EDITOR_MODELING_BLENDER',
    'C:/Users/Administrator/.codex/tools/scene-editor/blender-4.5.18/blender.exe'))
AUTH = {'X-AW-User': 'maker', 'Authorization': 'Bearer ' + 'a' * 43}


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('SCENE_EDITOR_MODELING_HOME', str(tmp_path))
    monkeypatch.setenv('SCENE_EDITOR_MODELING_BLENDER', str(BLENDER))
    def identity(request):
        if request.url.path != '/api/v1/scene-editor/identity/verify':
            return httpx.Response(503, json={'code': 503, 'outcomeUnknown': False})
        user = request.headers.get('x-aw-user')
        if user == 'unknown':
            return httpx.Response(401, json={'code': 401})
        return httpx.Response(200, json={'code': 0, 'contract': 'aw-hil.scene-editor-session/1',
            'data': {'userId': user, 'name': user, 'role': 'viewer' if user == 'viewer' else 'operator'}})
    app = FastAPI()
    app.include_router(create_modeling_router(15, 'http://127.0.0.1:8000', httpx.MockTransport(identity)))
    return TestClient(app), ModelingStore(tmp_path)


def write(client, method, path, data, *, key=None, user=None):
    headers = {**AUTH, 'Idempotency-Key': key or uuid.uuid4().hex}
    if user: headers['X-AW-User'] = user
    return client.request(method, '/api/v1/scene-editor/modeling' + path, headers=headers, json=data)


def create(client, kind='vehicle'):
    response = write(client, 'POST', '/drafts', {'name': 'Isolated ' + kind, 'type': kind, 'route': 'parametric', 'params': {}})
    assert response.status_code == 201, response.text
    return response.json()['data']


def generated(client, draft):
    key = uuid.uuid4().hex
    result = write(client, 'POST', f"/drafts/{draft['id']}/submit", {'expectedRevision': draft['revision']}, key=key)
    assert result.status_code == 202, result.text
    first = result.json()['data']
    replay = write(client, 'POST', f"/drafts/{draft['id']}/submit", {'expectedRevision': draft['revision']}, key=key)
    assert replay.status_code == 202
    assert replay.json()['data']['job']['jobId'] == first['job']['jobId']
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        row = client.get('/api/v1/scene-editor/modeling/drafts/' + draft['id'], headers=AUTH).json()['data']
        if row['status'] in ('ready_for_review', 'validation_failed'):
            assert row['status'] == 'ready_for_review', row.get('job')
            return row
        time.sleep(.05)
    pytest.fail('Bounded generation did not finish')


def test_real_identity_ownership_and_stable_creation(isolated):
    client, store = isolated
    base = '/api/v1/scene-editor/modeling'
    assert client.get(base + '/drafts', headers={'X-AW-User': 'invented'}).status_code == 401
    assert write(client, 'POST', '/drafts', {}, user='viewer').status_code == 403
    assert write(client, 'POST', '/drafts', {}, user='unknown').status_code == 401
    key = uuid.uuid4().hex
    data = {'name': 'One candidate', 'type': 'obstacle', 'params': {}}
    one = write(client, 'POST', '/drafts', data, key=key).json()['data']
    two = write(client, 'POST', '/drafts', data, key=key).json()['data']
    assert one['id'] == two['id'] and len(store.list_drafts()) == 1
    assert write(client, 'POST', '/drafts', {**data, 'name': 'different'}, key=key).status_code == 409
    assert client.get(base + '/drafts/' + one['id'], headers={**AUTH, 'X-AW-User': 'other'}).status_code == 403
    assert client.get(base + '/drafts/' + one['id'] + '/package', headers={**AUTH, 'X-AW-User': 'other'}).status_code == 403


@pytest.mark.skipif(not BLENDER.is_file(), reason='Approved Blender unavailable; not engine evidence')
@pytest.mark.parametrize('kind', ['vehicle', 'person', 'traffic-light'])
def test_real_delivery_review_tampering_and_source_freeze(isolated, kind):
    client, store = isolated
    row = generated(client, create(client, kind))
    assert row['validation']['report']['exportReadback']['passed'] is True
    artifact = row['generated']
    url = f"/api/v1/scene-editor/modeling/drafts/{row['id']}/model.glb"
    assert client.get(url, headers=AUTH).status_code == 409
    preview = client.get(url + '?jobId=' + artifact['jobId'], headers=AUTH)
    assert preview.status_code == 200 and preview.content[:4] == b'glTF'
    assert hashlib.sha256(preview.content).hexdigest() == artifact['modelSha256']
    approved = write(client, 'POST', f"/drafts/{row['id']}/review", {
        'expectedRevision': row['revision'], 'deliverySha256': artifact['deliverySha256'],
        'decision': 'approved', 'note': 'Isolated automated integrity verification; not human visual signoff'})
    assert approved.status_code == 200, approved.text
    row = approved.json()['data']
    source = store.draft_dir(row['id']) / 'source.blend'
    old = source.read_bytes()
    source.write_bytes(b'changed after approval')
    assert write(client, 'POST', f"/drafts/{row['id']}/publish", {'expectedRevision': row['revision']}).status_code == 409
    source.write_bytes(old)
    work = store.root / 'jobs' / artifact['jobId'] / 'work/drafts' / row['id']
    (work / 'build/model.glb').unlink()
    assert write(client, 'POST', f"/drafts/{row['id']}/publish", {'expectedRevision': row['revision']}).status_code == 409


def test_restart_marks_queued_and_running_work_failed_without_reexecution(tmp_path):
    from app.modeling import _atomic_json
    store = ModelingStore(tmp_path)
    for status in ('QUEUED', 'RUNNING'):
        draft = store.create_draft(name=status, kind='obstacle', route='parametric', params={}, author='maker')
        job = {'jobId': 'job-' + uuid.uuid4().hex, 'draftId': draft['id'], 'owner': 'maker', 'status': status}
        draft.update(status='validating', job=job)
        store.save(draft)
        _atomic_json(tmp_path / 'jobs' / job['jobId'] / 'job.json', job)
    recovered = ModelingJobs(store, _prepare_ai_submit)
    assert recovered.blocked is True
    for draft in store.list_drafts():
        assert draft['status'] == 'validation_failed'
        assert draft['job']['status'] == 'FAILED'
