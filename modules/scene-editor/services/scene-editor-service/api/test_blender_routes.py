"""Authorisation, real ASGI disconnect, worker ownership and delivery failures."""
import asyncio
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import shutil
import zipfile

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app import blender_pipeline as pipeline
from app import blender_routes as routes
from test_asset_routes import RAW
from test_blender_pipeline import package_fixture

BASE = '/api/v1/scene-editor/blender'
SHA = hashlib.sha256(RAW).hexdigest()
HEADERS = {'X-AW-User': 'operator', 'Authorization': 'Bearer trusted',
           'X-Asset-Filename': 'source.glb', 'X-Asset-Sha256': SHA}


def configured(monkeypatch, tmp_path, *, auth_status=200, auth_payload=None, worker=None, timeout=1):
    fixture = package_fixture(tmp_path / 'configured')
    monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    monkeypatch.setattr(routes, 'profile_path', lambda _: fixture['profile'])
    async def ready(): return {'status': 'ready', 'version': 'protocol fixture', 'cleanupConfirmed': True}
    monkeypatch.setattr(routes, 'blender_status', ready)
    calls, directories = [], []
    original_temporary = tempfile.TemporaryDirectory
    def temporary(*args, **kwargs):
        result = original_temporary(*args, **kwargs)
        if kwargs.get('prefix') == 'awhil-blender-http-': directories.append(Path(result.name))
        return result
    monkeypatch.setattr(routes.tempfile, 'TemporaryDirectory', temporary)
    def authorise(request):
        calls.append(request)
        assert request.url.path == '/api/v1/resources/actor-assets/authoring-access'
        assert request.headers['x-aw-user'] == 'operator'
        assert request.headers['authorization'] == 'Bearer trusted'
        payload = auth_payload if auth_payload is not None else {
            'code': 0 if auth_status == 200 else auth_status, 'contract': 'aw-hil.actor-assets/1',
            'data': {'canAuthor': True} if auth_status == 200 else None, 'outcomeUnknown': False}
        return httpx.Response(auth_status, json=payload)
    def valid_protocol_worker(kind, source, output, report, **kwargs):
        package_fixture(Path(output).parent, kind=kind)
    monkeypatch.setattr(routes, 'export', worker or valid_protocol_worker)
    app = FastAPI(); app.include_router(routes.create_blender_router('http://platform.invalid', timeout,
                                                                    lambda: httpx.MockTransport(authorise)))
    return app, calls, directories, fixture


def test_authorised_candidate_has_verified_four_member_delivery_and_cleans(monkeypatch, tmp_path):
    app, calls, directories, _ = configured(monkeypatch, tmp_path)
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'application/zip'
    assert response.headers['x-asset-sha256'] == hashlib.sha256(response.content).hexdigest()
    assert response.headers['x-asset-contract'] == 'aw-hil.blender-assets/1'
    with zipfile.ZipFile(io.BytesIO(response.content)) as package:
        assert package.namelist() == ['candidate.glb', 'candidate.fbx', 'candidate.manifest.json', 'report.json']
        assert package.testzip() is None
        report = json.loads(package.read('report.json'))
        for artifact in report['artifacts'].values():
            raw = package.read(artifact['fileName'])
            assert artifact['bytes'] == len(raw) and artifact['sha256'] == hashlib.sha256(raw).hexdigest()
    assert len(calls) == 1 and directories and all(not path.exists() for path in directories)


@pytest.mark.parametrize('status', [401, 403])
def test_platform_permission_rejection_precedes_upload_and_worker(monkeypatch, tmp_path, status):
    def forbidden(*args, **kwargs): pytest.fail('Unauthorised worker must never start')
    app, calls, directories, _ = configured(monkeypatch, tmp_path, auth_status=status, worker=forbidden)
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert response.status_code == status and directories == [] and len(calls) == 1


@pytest.mark.parametrize('payload', [
    {'code': 0, 'contract': 'wrong/1', 'data': {'canAuthor': True}},
    {'code': 0, 'contract': 'aw-hil.actor-assets/1', 'data': {'canAuthor': 1}},
    {'code': 0, 'contract': 'aw-hil.actor-assets/1', 'data': {'canAuthor': False}},
    {'code': 200, 'contract': 'aw-hil.actor-assets/1', 'data': {'canAuthor': True}},
])
def test_invalid_permission_receipt_fails_closed(monkeypatch, tmp_path, payload):
    app, _, directories, _ = configured(monkeypatch, tmp_path, auth_payload=payload)
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert response.status_code == 502 and directories == []


def test_duplicate_identity_and_authorization_are_rejected_locally(monkeypatch, tmp_path):
    app, calls, directories, _ = configured(monkeypatch, tmp_path)
    with TestClient(app) as client:
        for headers in ([('X-AW-User', 'operator'), ('X-AW-User', 'admin')],
                        [('X-AW-User', 'operator'), ('Authorization', 'one'), ('Authorization', 'two')]):
            assert client.post(BASE + '/process?profileId=traffic-light', headers=headers, content=RAW).status_code == 401
    assert calls == [] and directories == []


@pytest.mark.parametrize('mode', ['name-path', 'missing-hash', 'bad-hash', 'empty', 'oversize'])
def test_invalid_upload_leaves_no_confirmed_files(monkeypatch, tmp_path, mode):
    app, _, directories, _ = configured(monkeypatch, tmp_path)
    headers, body = dict(HEADERS), RAW
    if mode == 'name-path': headers['X-Asset-Filename'] = '../file.glb'
    if mode == 'missing-hash': headers.pop('X-Asset-Sha256')
    if mode == 'bad-hash': headers['X-Asset-Sha256'] = '0' * 64
    if mode == 'empty': body = b''
    if mode == 'oversize': monkeypatch.setattr(routes, 'MAX_SOURCE_BYTES', len(RAW) - 1)
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=headers, content=body)
    assert response.status_code in (413, 422)
    assert all(not path.exists() for path in directories)


def test_missing_tool_profiles_are_explicitly_unavailable(monkeypatch, tmp_path):
    app, _, _, _ = configured(monkeypatch, tmp_path)
    async def missing(): return {'status': 'unavailable', 'cleanupConfirmed': True, 'detail': 'Blender 未安装'}
    monkeypatch.setattr(routes, 'blender_status', missing)
    with TestClient(app) as client: response = client.get(BASE + '/profiles', headers=HEADERS)
    assert response.status_code == 200
    assert all(row['available'] is False and '未安装' in row['reason'] for row in response.json()['data']['profiles'])


def test_profiles_cannot_claim_available_without_confirmed_actual_probe(monkeypatch, tmp_path):
    app, _, _, _ = configured(monkeypatch, tmp_path)
    async def unconfirmed(): return {'status': 'ready', 'cleanupConfirmed': False}
    monkeypatch.setattr(routes, 'blender_status', unconfirmed)
    with TestClient(app) as client: response = client.get(BASE + '/profiles', headers=HEADERS)
    assert response.status_code == 200
    assert all(row['available'] is False and row['reason'] for row in response.json()['data']['profiles'])


def test_unknown_native_cleanup_keeps_http_originals_and_admission(monkeypatch, tmp_path):
    def worker(*args, **kwargs):
        raise pipeline.BlenderCleanupUnknown('进程树清理未确认')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
        again = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert response.status_code == 503 and response.json()['cleanupConfirmed'] is False
    assert again.status_code == 503 and len(directories) == 1
    import gc
    gc.collect()
    assert (directories[0] / 'source.glb').read_bytes() == RAW
    # No native worker was started by this fault fixture.
    shutil.rmtree(directories[0])


def test_deferred_completion_cannot_delete_unknown_native_inputs(monkeypatch, tmp_path):
    started, allow_finish = threading.Event(), threading.Event()
    def worker(*args, **kwargs):
        started.set(); assert allow_finish.wait(2)
        raise pipeline.BlenderCleanupUnknown('延迟清理仍未知')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    monkeypatch.setattr(routes, 'TIMEOUT_S', .02)
    async def no_drain(_): return False
    monkeypatch.setattr(routes, 'drain_worker', no_drain)
    async def run():
        first = True
        async def receive():
            nonlocal first
            if first: first = False; return {'type': 'http.request', 'body': RAW, 'more_body': False}
            await asyncio.Event().wait()
        sent = await invoke(app, receive)
        assert started.is_set() and next(m['status'] for m in sent if m['type'] == 'http.response.start') == 504
        allow_finish.set()
        for _ in range(100):
            await asyncio.sleep(.01)
            if not [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]: break
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://local') as client:
            assert (await client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)).status_code == 503
    asyncio.run(run())
    assert len(directories) == 1 and (directories[0] / 'source.glb').read_bytes() == RAW
    shutil.rmtree(directories[0])


async def invoke(app, receive, *, send=None):
    sent = []
    async def collect(message): sent.append(message)
    headers = [(k.lower().encode(), v.encode()) for k, v in HEADERS.items()]
    scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'}, 'http_version': '1.1',
             'method': 'POST', 'scheme': 'http', 'path': BASE + '/process', 'raw_path': (BASE + '/process').encode(),
             'query_string': b'profileId=traffic-light', 'headers': headers,
             'client': ('fixture', 1), 'server': ('fixture', 80)}
    await asyncio.wait_for(app(scope, receive, send or collect), timeout=5)
    return sent


def test_ordinary_http_disconnect_cancels_worker_before_deleting_inputs(monkeypatch, tmp_path):
    started, stopped = threading.Event(), threading.Event(); observed = []
    def worker(kind, source, output, report, *, cancelled, **kwargs):
        started.set()
        if not cancelled.wait(2): raise RuntimeError('Test disconnect did not cancel the worker')
        observed.append(Path(source).exists())
        stopped.set()
        raise RuntimeError('Cancelled fixture worker')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    async def run():
        first = True
        async def receive():
            nonlocal first
            if first:
                first = False; return {'type': 'http.request', 'body': RAW, 'more_body': False}
            assert await asyncio.to_thread(started.wait, 2)
            return {'type': 'http.disconnect'}
        sent = await invoke(app, receive)
        assert next(m['status'] for m in sent if m['type'] == 'http.response.start') == 499
    asyncio.run(run())
    assert stopped.is_set() and observed == [True]
    assert directories and all(not path.exists() for path in directories)


def test_response_send_failure_always_cleans_directory_and_releases_slot(tmp_path):
    directory = tempfile.TemporaryDirectory(prefix='awhil-response-failure-')
    root = Path(directory.name); archive = root / 'candidate.zip'; archive.write_bytes(b'zip-response-fixture')
    released = []
    response = routes.TemporaryFileResponse(archive, directory=directory, release=lambda: released.append(True))
    async def run():
        async def receive(): await asyncio.Event().wait()
        async def send(message):
            if message['type'] == 'http.response.body': raise OSError('Client closed connection')
        scope = {'type': 'http', 'method': 'GET', 'headers': [], 'asgi': {'version': '3.0', 'spec_version': '2.4'}}
        with pytest.raises(OSError): await response(scope, receive, send)
    asyncio.run(run())
    assert not root.exists() and released == [True]


def test_failed_package_validation_returns_failure_and_cleans(monkeypatch, tmp_path):
    def worker(kind, source, output, report, **kwargs):
        package_fixture(Path(output).parent, kind=kind)
        Path(output).with_suffix('.manifest.json').write_bytes(b'{}')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert response.status_code == 500 and response.json()['productionAccepted'] is False
    assert directories and all(not path.exists() for path in directories)


def test_job_total_timeout_cancels_worker_and_releases_admission(monkeypatch, tmp_path):
    observed = []
    def worker(kind, source, output, report, *, cancelled, **kwargs):
        assert cancelled.wait(2)
        observed.append(Path(source).exists())
        raise RuntimeError('Timed out fixture')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    monkeypatch.setattr(routes, 'TIMEOUT_S', .03)
    with TestClient(app) as client:
        first = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
        second = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert first.status_code == second.status_code == 504
    assert observed == [True, True] and len(directories) == 2
    assert all(not path.exists() for path in directories)


def test_repeated_task_cancellation_never_deletes_a_live_workers_directory(monkeypatch, tmp_path):
    started, stop_allowed, observed = threading.Event(), threading.Event(), []
    def worker(kind, source, output, report, *, cancelled, **kwargs):
        started.set()
        assert cancelled.wait(2)
        assert stop_allowed.wait(2)
        observed.append(Path(source).exists())
        raise RuntimeError('Cancelled fixture has now released files')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    async def run():
        first = True
        async def receive():
            nonlocal first
            if first: first = False; return {'type': 'http.request', 'body': RAW, 'more_body': False}
            await asyncio.Event().wait()
        task = asyncio.create_task(invoke(app, receive))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        assert directories and directories[0].exists()
        stop_allowed.set()
        with pytest.raises(asyncio.CancelledError): await task
    asyncio.run(run())
    assert observed == [True] and all(not path.exists() for path in directories)


def test_authorisation_response_headers_have_a_total_deadline(monkeypatch):
    calls = []
    async def unavailable(request):
        calls.append(request)
        await asyncio.Event().wait()
    app = FastAPI(); app.include_router(routes.create_blender_router('http://platform.invalid', .02,
                                                                     lambda: httpx.MockTransport(unavailable)))
    with TestClient(app) as client:
        response = client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
    assert response.status_code == 502 and len(calls) == 1


def test_concurrent_upload_is_rejected_before_creating_another_directory(monkeypatch, tmp_path):
    started = threading.Event()
    def worker(kind, source, output, report, *, cancelled, **kwargs):
        started.set(); assert cancelled.wait(2); raise RuntimeError('Cancelled fixture')
    app, _, directories, _ = configured(monkeypatch, tmp_path, worker=worker)
    async def run():
        disconnect, first = asyncio.Event(), True
        async def receive():
            nonlocal first
            if first: first = False; return {'type': 'http.request', 'body': RAW, 'more_body': False}
            await disconnect.wait()
            return {'type': 'http.disconnect'}
        running = asyncio.create_task(invoke(app, receive))
        assert await asyncio.to_thread(started.wait, 2)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://local') as client:
            response = await client.post(BASE + '/process?profileId=traffic-light', headers=HEADERS, content=RAW)
        assert response.status_code == 503 and len(directories) == 1
        disconnect.set(); await running
    asyncio.run(run())
    assert all(not path.exists() for path in directories)
