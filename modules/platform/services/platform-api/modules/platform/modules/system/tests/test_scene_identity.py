"""Existing policy authentication only; no platform state or engine is started."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_scene_identity.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import hashlib
import json
import asyncio

from fastapi import FastAPI

from app.scene_identity import CONTRACT, create_scene_identity_router

PATH = '/api/v1/scene-editor/identity/verify'
TOKEN = 'a' * 43


def client(monkeypatch, role='operator', user_role='admin'):
    monkeypatch.setenv('AW_HIL_RUN_IDENTITIES', json.dumps({'fixture': {
        'sha256': hashlib.sha256(TOKEN.encode()).hexdigest(), 'role': role}}))
    app = FastAPI()
    users = {'fixture': {'id': 'fixture', 'name': '测试用户', 'role': user_role}}
    app.include_router(create_scene_identity_router(lambda: users))
    return app, users


def post(app, headers):
    async def send():
        pairs = list(headers.items()) if isinstance(headers, dict) else headers
        outgoing = []
        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}
        async def emit(message):
            outgoing.append(message)
        await app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
            'method': 'POST', 'scheme': 'http', 'path': PATH, 'raw_path': PATH.encode(),
            'query_string': b'', 'client': ('fixture', 1), 'server': ('fixture', 80),
            'headers': [(key.lower().encode(), value.encode()) for key, value in pairs]}, receive, emit)
        from types import SimpleNamespace
        raw = b''.join(message.get('body', b'') for message in outgoing)
        return SimpleNamespace(status_code=outgoing[0]['status'], text=raw.decode(),
            headers={key.decode(): value.decode() for key, value in outgoing[0]['headers']},
            json=lambda: json.loads(raw))
    return asyncio.run(send())


def test_proves_existing_user_and_caps_role_without_exposing_proof(monkeypatch):
    app, users = client(monkeypatch)
    result = post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + TOKEN})
    assert result.status_code == 200
    assert result.json() == {'code': 0, 'contract': CONTRACT, 'data': {
        'userId': 'fixture', 'name': '测试用户', 'role': 'operator'}}
    assert result.headers['cache-control'] == 'no-store'
    users['fixture']['role'] = 'viewer'
    assert post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + TOKEN}).json()['data']['role'] == 'viewer'
    del users['fixture']
    assert post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + TOKEN}).status_code == 401
    assert TOKEN not in result.text


def test_rejects_missing_duplicate_unknown_wrong_and_missing_policy(monkeypatch):
    app, _ = client(monkeypatch)
    for headers in ({}, {'X-AW-User': 'fixture'},
                {'X-AW-User': 'unknown', 'Authorization': 'Bearer ' + TOKEN},
                {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + 'b' * 43},
                [('X-AW-User', 'fixture'), ('X-AW-User', 'fixture'), ('Authorization', 'Bearer ' + TOKEN)],
                [('X-AW-User', 'fixture'), ('Authorization', 'Bearer ' + TOKEN), ('Authorization', 'Bearer ' + TOKEN)]):
        result = post(app, headers)
        assert result.status_code == 401
        assert TOKEN not in result.text
    monkeypatch.delenv('AW_HIL_RUN_IDENTITIES')
    assert post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + TOKEN}).status_code == 503


def test_explicit_short_password_requires_matching_user_and_configured_digest(monkeypatch):
    app, _ = client(monkeypatch)
    password = 'fixture-password'
    monkeypatch.setenv('AW_HIL_RUN_IDENTITIES', json.dumps({'fixture': {
        'sha256': hashlib.sha256(password.encode()).hexdigest(), 'role': 'operator'}}))
    accepted = post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + password})
    assert accepted.status_code == 200 and password not in accepted.text
    assert post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer wrong'}).status_code == 401
    assert post(app, {'X-AW-User': 'other', 'Authorization': 'Bearer ' + password}).status_code == 401
    assert post(app, {'X-AW-User': 'fixture', 'Authorization': 'Bearer ' + TOKEN}).status_code == 401
