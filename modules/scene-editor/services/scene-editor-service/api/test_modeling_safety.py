"""Safety regressions with owned-process doubles, never Blender/CARLA/production.

GUI process doubles verify refusal and tree ownership protocols only. Real GUI
readiness and real exports have separate evidence; these do not replace them.
"""
import copy
import asyncio
import io
import json
from pathlib import Path
import threading
from types import SimpleNamespace
import uuid

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import modeling_gui as gui
from app import modeling_jobs as job_module
from app import modeling_routes as routes
from app.modeling import ModelingError, ModelingStore, canonical_sha
from app.modeling_jobs import ModelingJobs

BASE = '/api/v1/scene-editor/modeling'
AUTH = {'X-AW-User': 'safety-maker', 'Authorization': 'Bearer ' + 's' * 43}


def identity_transport(request):
    assert request.url.path == '/api/v1/scene-editor/identity/verify'
    return httpx.Response(200, json={'code': 0, 'contract': 'aw-hil.scene-editor-session/1',
        'data': {'userId': request.headers['x-aw-user'], 'name': 'Safety fixture', 'role': 'operator'}})


@pytest.fixture
def http_fixture(tmp_path, monkeypatch):
    monkeypatch.setenv('SCENE_EDITOR_MODELING_HOME', str(tmp_path))
    store = ModelingStore(tmp_path)
    app = FastAPI()
    app.include_router(routes.create_modeling_router(15, 'http://127.0.0.1:8000', httpx.MockTransport(identity_transport)))
    with TestClient(app) as client:
        yield client, store


class WindowsEnvironment(dict):
    """Reproduces Windows lookup with uppercase iteration, even on POSIX CI."""
    def __contains__(self, key):
        return super().__contains__(key.upper())

    def __getitem__(self, key):
        return super().__getitem__(key.upper())

    def get(self, key, default=None):
        return super().get(key.upper(), default)


def test_gui_route_preserves_systemroot_with_uppercase_windows_iteration(http_fixture, monkeypatch):
    client, store = http_fixture
    draft = store.create_draft(name='Environment fixture', kind='vehicle', route='blender', params={}, author='safety-maker')
    # Existing source avoids any native/headless call. This is not a real asset.
    (store.draft_dir(draft['id']) / 'source.blend').write_bytes(b'BLENDER-fixture')
    captured = {}

    async def ready(_exe, _blend, _addon, env, _session):
        captured.update(env)
        return {'pid': 12345, 'status': 'READY'}

    fixture_env = WindowsEnvironment({'SYSTEMROOT': r'C:\Windows', 'WINDIR': r'C:\Windows',
        'PATH': r'C:\Windows\System32', 'TEMP': r'C:\Temp', 'APPDATA': r'C:\Fixture\Roaming',
        'LOCALAPPDATA': r'C:\Fixture\Local', 'USERPROFILE': r'C:\Fixture',
        'MESHY_API_KEY': 'must-never-reach-gui'})
    monkeypatch.setattr(routes, 'os', SimpleNamespace(environ=fixture_env))
    monkeypatch.setattr(routes, 'blender_executable', lambda: Path('owned-fixture-only.exe'))
    monkeypatch.setattr(gui, 'launch_gui', ready)
    response = client.post(BASE + f"/drafts/{draft['id']}/blender-session", headers={**AUTH, 'Idempotency-Key': 'env-case'},
                           json={'expectedRevision': draft['revision'], 'referenceGuide': False})
    assert response.status_code == 200, response.text
    by_uppercase = {key.upper(): value for key, value in captured.items()}
    assert by_uppercase['SYSTEMROOT'] == by_uppercase['WINDIR'] == r'C:\Windows'
    assert by_uppercase['USERPROFILE'] == r'C:\Fixture'
    assert 'MESHY_API_KEY' not in by_uppercase
    assert captured['AWHIL_MODELING_TOKEN'] == AUTH['Authorization'][7:]


class ImmediateThread:
    def __init__(self, target, **_kwargs): self.target = target
    def start(self): self.target()


class FakeProcess:
    pid = 12345
    def __init__(self, output=b'', exited=False):
        self.stdout = io.BytesIO(output)
        self.returncode = 1 if exited else None
        self.killed = False
        self.waited = False
    def poll(self): return self.returncode
    def wait(self, timeout=None):
        self.waited = True
        assert self.returncode is not None, 'fixture process must be terminated before wait'
        return self.returncode
    def kill(self):
        self.killed = True
        self.returncode = -1


@pytest.mark.parametrize('mode,cleanup', [('timeout', True), ('driver-crash', True), ('exited', True), ('timeout', False)])
def test_gui_without_ui_handshake_never_succeeds_and_preserves_owned_tree(tmp_path, monkeypatch, mode, cleanup):
    process = FakeProcess(b'EXCEPTION_ACCESS_VIOLATION nvoglv64.dll\n' if mode == 'driver-crash' else b'', mode == 'exited')

    class Group:
        creation_options = {'creationflags': 4} if gui.os.name == 'nt' else {'start_new_session': True}
        def __init__(self): self.assigned = self.resumed = self.terminated = self.closed = False
        def assign(self, child):
            assert child is process
            self.assigned = True
        def resume(self, child):
            assert self.assigned and child is process
            self.resumed = True
        def active(self): return not self.terminated or not cleanup
        def terminate(self):
            self.terminated = True
            if cleanup: process.kill()
        def close(self): self.closed = True

    group = Group()
    monkeypatch.setattr(gui, '_WindowsJob' if gui.os.name == 'nt' else '_PosixGroup', lambda: group)
    monkeypatch.setattr(gui, 'threading', SimpleNamespace(Thread=ImmediateThread, Event=threading.Event))
    monkeypatch.setattr(gui, 'subprocess', SimpleNamespace(Popen=lambda *_args, **_kwargs: process, PIPE=-1, STDOUT=-2))
    if mode == 'timeout':
        ticks = iter(range(0, 1000, 16))
        monkeypatch.setattr(gui, 'time', SimpleNamespace(monotonic=lambda: next(ticks)))
    with pytest.raises(ModelingError) as raised:
        asyncio.run(gui.launch_gui(Path('fixture.exe'), tmp_path/'source.blend', Path('fixture-addon.py'),
                                   {'AWHIL_MODELING_DRAFT': 'mdl-fixture'}, tmp_path))
    assert raised.value.status == 503
    assert raised.value.cleanup_confirmed is cleanup
    assert raised.value.outcome_unknown is (not cleanup)
    assert group.assigned and group.terminated
    if gui.os.name == 'nt': assert group.resumed
    assert group.closed is cleanup
    assert process.waited is cleanup
    state = json.loads((tmp_path/'session.json').read_text(encoding='utf-8'))
    assert state['status'] == ('FAILED' if cleanup else 'UNKNOWN')
    assert state['cleanupConfirmed'] is cleanup
    assert not (tmp_path/'ready.json').exists()


def test_gui_request_cancellation_keeps_supervisor_until_owned_cleanup(tmp_path, monkeypatch):
    process = FakeProcess()

    class Group:
        creation_options = {}
        def __init__(self): self.terminated = self.closed = False
        def assign(self, _child): pass
        def resume(self, _child): pass
        def active(self): return not self.terminated
        def terminate(self):
            self.terminated = True
            process.kill()
        def close(self): self.closed = True

    group = Group()
    monkeypatch.setattr(gui, '_WindowsJob' if gui.os.name == 'nt' else '_PosixGroup', lambda: group)
    monkeypatch.setattr(gui, 'threading', SimpleNamespace(Thread=ImmediateThread, Event=threading.Event))
    monkeypatch.setattr(gui, 'subprocess', SimpleNamespace(Popen=lambda *_args, **_kwargs: process, PIPE=-1, STDOUT=-2))

    async def cancel_pending():
        task = asyncio.create_task(gui.launch_gui(Path('fixture.exe'), tmp_path/'source.blend', Path('fixture-addon.py'),
                                   {'AWHIL_MODELING_DRAFT': 'mdl-fixture'}, tmp_path))
        await asyncio.sleep(.01)
        assert json.loads((tmp_path/'session.json').read_text(encoding='utf-8'))['status'] == 'STARTING'
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        supervisors = list(gui._SUPERVISORS)
        assert len(supervisors) == 1 and not supervisors[0].done()
        assert not group.terminated, 'HTTP cancellation must not abandon or falsely complete startup'
        # The independent owner observes the child exit and finishes cleanup.
        process.returncode = 1
        results = await asyncio.wait_for(asyncio.gather(*supervisors, return_exceptions=True), 1)
        assert isinstance(results[0], ModelingError)

    asyncio.run(cancel_pending())
    assert group.terminated and group.closed and process.waited
    state = json.loads((tmp_path/'session.json').read_text(encoding='utf-8'))
    assert state['status'] == 'FAILED' and state['cleanupConfirmed'] is True


@pytest.mark.parametrize('state,expected', [('READY', 'SUCCEEDED'), ('FAILED', 'FAILED'), ('UNKNOWN', 'PENDING')])
def test_cancelled_gui_request_reconciles_exact_session_only(http_fixture, state, expected):
    client, store = http_fixture
    jobs = ModelingJobs(store, None)
    draft = store.create_draft(name='Session receipt fixture', kind='vehicle', route='blender', params={}, author='safety-maker')
    key = 'gui-lost-response'
    jobs.begin('safety-maker', key, 'blender-session', {'draftId': draft['id'], 'expectedRevision': 1})
    session = store.root / 'sessions' / uuid.uuid4().hex
    session.mkdir(parents=True)
    (session/'session.json').write_text(json.dumps({'draftId': draft['id'], 'operationId': key,
        'pid': 12345, 'revision': 2, 'status': state, 'reason': 'fixture-process-exited'}), encoding='utf-8')
    response = client.get(BASE + '/operations/' + key, headers=AUTH)
    assert response.status_code == 200, response.text
    receipt = response.json()['data']
    assert receipt['status'] == expected
    if expected == 'SUCCEEDED':
        assert receipt['result']['pid'] == 12345 and receipt['result']['guiStatus'] == 'READY'
    elif expected == 'FAILED':
        assert receipt['error']['status'] == 503
    else:
        assert receipt['result'] is None


def frozen_job(tmp_path, *, state='QUEUED'):
    store = ModelingStore(tmp_path)
    jobs = ModelingJobs(store, None)
    draft = store.create_draft(name='Job safety fixture', kind='obstacle', route='parametric', params={}, author='safety-maker')
    key = 'safety-' + uuid.uuid4().hex
    jobs.begin('safety-maker', key, 'submit', {'draftId': draft['id'], 'expectedRevision': 1})
    row = {'jobId': 'job-' + uuid.uuid4().hex, 'draftId': draft['id'], 'owner': 'safety-maker',
           'operationId': key, 'status': state, 'inputRevision': draft['revision'], 'inputSourceSha256': None,
           'parameters': copy.deepcopy({name: draft.get(name) for name in ('name', 'type', 'route', 'params', 'dynamics', 'aiSpec')}),
           'cleanupConfirmed': state != 'RUNNING'}
    row['inputSha256'] = canonical_sha({name: row[name] for name in
        ('draftId', 'inputRevision', 'inputSourceSha256', 'parameters')})
    frozen = copy.deepcopy(draft)
    frozen['inputIdentity'] = {name: row[name] for name in
        ('jobId', 'inputRevision', 'inputSourceSha256', 'inputSha256')}
    jobs.work_store(row).save(frozen)
    draft.update(status='submitted', job=row)
    store.save(draft)
    jobs.save(row)
    jobs.cancelled[row['jobId']] = threading.Event()
    return store, jobs, draft, row


@pytest.mark.parametrize('cleanup', [True, False])
def test_busy_and_unknown_cleanup_have_distinct_admission_effects(tmp_path, monkeypatch, cleanup):
    store, jobs, draft, row = frozen_job(tmp_path)
    def rejected(*_args, **_kwargs):
        raise ModelingError(503, 'fixture busy' if cleanup else 'fixture lost cleanup', cleanup_confirmed=cleanup)
    monkeypatch.setattr(job_module, 'run_blender_job', rejected)
    jobs._run(row)
    failed = jobs.load(row['jobId'])
    assert failed['status'] == 'FAILED'
    assert failed['cleanupConfirmed'] is cleanup
    assert jobs.blocked is (not cleanup)
    assert jobs.operation('safety-maker', row['operationId'])['status'] == 'FAILED'
    # Unknown native ownership remains blocked across a second service start.
    assert ModelingJobs(store, None).blocked is (not cleanup)


@pytest.mark.parametrize('state', ['QUEUED', 'RUNNING'])
def test_restart_updates_original_operation_without_reexecution(tmp_path, monkeypatch, state):
    store, jobs, draft, row = frozen_job(tmp_path, state=state)
    original_input = (jobs.work_store(row).draft_dir(draft['id'])/'draft.json').read_bytes()
    monkeypatch.setattr(job_module, 'run_blender_job', lambda *_args, **_kwargs: pytest.fail('must never rerun on restart'))
    recovered = ModelingJobs(store, None)
    failed = recovered.load(row['jobId'])
    operation = recovered.operation('safety-maker', row['operationId'])
    assert failed['status'] == operation['status'] == 'FAILED'
    assert failed['cleanupConfirmed'] is (state == 'QUEUED')
    assert store.load(draft['id'])['status'] == 'validation_failed'
    assert operation['result']['jobId'] == row['jobId']
    assert (jobs.work_store(row).draft_dir(draft['id'])/'draft.json').read_bytes() == original_input


def test_missing_frozen_input_is_failed_without_native_execution(tmp_path, monkeypatch):
    store, jobs, draft, row = frozen_job(tmp_path)
    (jobs.work_store(row).draft_dir(draft['id'])/'draft.json').unlink()
    monkeypatch.setattr(job_module, 'run_blender_job', lambda *_args, **_kwargs: pytest.fail('missing input must never execute'))
    jobs._run(row)
    assert jobs.load(row['jobId'])['status'] == 'FAILED'
    assert jobs.operation('safety-maker', row['operationId'])['status'] == 'FAILED'
    assert not jobs.blocked


def test_tampered_frozen_parameters_fail_before_process_execution(tmp_path, monkeypatch):
    store, jobs, draft, row = frozen_job(tmp_path)
    work = jobs.work_store(row)
    frozen = work.load(draft['id'])
    frozen['params']['length'] += 1
    work.save(frozen)
    monkeypatch.setattr(job_module, 'run_blender_job', lambda *_args, **_kwargs: pytest.fail('tampered input must never execute'))
    jobs._run(row)
    failed = jobs.load(row['jobId'])
    assert failed['status'] == 'FAILED' and failed['cleanupConfirmed'] is True
    assert failed['error']['status'] == 409
    assert 'Frozen job inputs changed' in failed['error']['message']
    assert jobs.operation('safety-maker', row['operationId'])['status'] == 'FAILED'
    assert store.load(draft['id'])['status'] == 'validation_failed'
    assert not jobs.blocked


def test_committed_create_is_reconciled_without_creating_again(http_fixture):
    client, store = http_fixture
    jobs = ModelingJobs(store, None)
    key = 'lost-create-response'
    jobs.begin('safety-maker', key, 'create', {'name': 'Crash fixture'})
    draft = store.create_draft(name='Crash fixture', kind='obstacle', route='parametric', params={}, author='safety-maker')
    draft['creationRequestId'] = key
    store.save(draft)
    for _ in range(2):
        response = client.get(BASE + '/operations/' + key, headers=AUTH)
        assert response.status_code == 200, response.text
        receipt = response.json()['data']
        assert receipt['status'] == 'SUCCEEDED'
        assert receipt['result']['id'] == draft['id']
        assert 'owner' not in receipt
    assert len(store.list_drafts()) == 1
    other = client.get(BASE + '/operations/' + key, headers={**AUTH, 'X-AW-User': 'other'})
    assert other.status_code == 404
