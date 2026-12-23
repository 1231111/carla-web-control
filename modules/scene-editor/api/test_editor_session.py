"""Session boundary tests with a fixed HTTP transport, no listeners or real users."""
import json

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.editor_session import (BASE, COOKIE, CONTRACT, EditorSessions, EditorSessionMiddleware, MAX_SESSIONS, TTL)

ORIGIN = 'http://127.0.0.1:8010'
TOKEN = 'a' * 43
ASSETS = '/api/v1/scene-editor/assets'


def setup(*, role='operator', clock=None, changed=None, public_origin=''):
    calls = []
    def handler(request):
        calls.append(request)
        if changed:
            result = changed(request)
            if result is not None:
                return result
        if request.url.path.endswith('/identity/verify'):
            if request.headers.get('authorization') != 'Bearer ' + TOKEN or request.headers.get('x-aw-user') != 'fixture':
                return httpx.Response(401, json={'detail': 'invalid'})
            return httpx.Response(200, json={'code': 0, 'contract': CONTRACT, 'data': {
                'userId': 'fixture', 'name': '测试用户', 'role': role}})
        return httpx.Response(200, json={'code': 0, 'contract': 'aw-hil.actor-assets/1', 'data': {'assets': [], 'total': 0}})
    options = {'clock': clock} if clock else {}
    authority = EditorSessions('http://127.0.0.1:8000', 1, lambda: httpx.MockTransport(handler), public_origin=public_origin, **options)
    app = FastAPI()
    app.add_middleware(EditorSessionMiddleware, authority=authority)
    app.include_router(authority.router())
    @app.api_route(ASSETS, methods=['GET', 'POST', 'DELETE'])
    @app.api_route('/api/v1/scene-export/esmini', methods=['GET', 'POST'])
    @app.api_route('/api/v1/scene-import/validate', methods=['GET', 'POST'])
    async def assets(request: Request):
        return {'user': request.headers.get('x-aw-user'), 'hasProof': request.headers.get('authorization') == 'Bearer ' + TOKEN}
    return TestClient(app, base_url=ORIGIN, headers={'X-AW-Scene-User': 'fixture'}), authority, calls


@pytest.mark.parametrize('path', ['/api/v1/scene-export/esmini', '/api/v1/scene-import/validate'])
def test_import_export_cookie_identity_and_permissions_share_the_editor_boundary(path):
    client, _, _ = setup(role='viewer')
    with client:
        assert login(client).status_code == 200
        assert client.get(path).json() == {'user': 'fixture', 'hasProof': True}
        assert client.post(path, headers={'Origin': ORIGIN}).status_code == 403
        assert client.get(path, headers={'X-AW-Scene-User': 'other'}).status_code == 409
        client.cookies.clear()
        assert client.post(path, headers={'Origin': ORIGIN}).status_code == 401


def login(client, user='fixture', token=TOKEN, origin=ORIGIN):
    return client.post(BASE, headers={'Origin': origin}, json={'userId': user, 'credential': token})


def test_explicit_login_injects_identity_and_logout_revokes_cookie():
    client, authority, calls = setup()
    with client:
        assert client.get(BASE).json()['data'] == {'authenticated': False}
        assert client.get(ASSETS).status_code == 401
        result = login(client)
        assert result.status_code == 200, result.text
        cookie = result.headers['set-cookie'].lower()
        assert 'httponly' in cookie and 'samesite=strict' in cookie and 'path=/api/v1' in cookie and 'max-age=900' in cookie
        assert TOKEN not in cookie and TOKEN not in result.text
        assert client.get(ASSETS).json() == {'user': 'fixture', 'hasProof': True}
        assert client.post(ASSETS, headers={'Origin': ORIGIN}).status_code == 200
        assert client.delete(ASSETS, headers={'Origin': ORIGIN}).status_code == 403
        assert client.get(BASE).json()['data']['userId'] == 'fixture'
        assert client.delete(BASE, headers={'Origin': ORIGIN}).status_code == 200
        assert authority.sessions == {}
        assert client.get(BASE).json()['data']['authenticated'] is False
    assert all(request.url.host == '127.0.0.1' for request in calls)
    assert TOKEN not in repr(authority.sessions)


def test_short_configured_password_login_retains_random_cookie_and_reverification():
    password = 'fixture-password'
    def changed(request):
        if request.url.path.endswith('/identity/verify'):
            if request.headers.get('authorization') != 'Bearer ' + password:
                return httpx.Response(401)
            return httpx.Response(200, json={'code': 0, 'contract': CONTRACT, 'data': {
                'userId': 'fixture', 'name': '测试用户', 'role': 'operator'}})
    client, authority, calls = setup(changed=changed)
    with client:
        assert login(client, token='wrong').status_code == 401
        result = login(client, token=password)
        assert result.status_code == 200
        cookie = client.cookies.get(COOKIE)
        assert len(cookie) >= 43 and password not in cookie + result.text
        assert client.get(BASE).json()['data']['authenticated'] is True
        assert len(calls) == 3
        assert client.delete(BASE, headers={'Origin': ORIGIN}).status_code == 200
        assert not authority.sessions


def test_short_password_cannot_be_used_as_a_session_cookie():
    client, _, calls = setup()
    with client:
        result = client.get(BASE, headers={'Cookie': COOKIE + '=short'})
    assert result.status_code == 401 and calls == []


@pytest.mark.parametrize('headers', [
    {}, {'Origin': 'http://attacker.invalid'}, {'Origin': 'null'},
    [('Origin', ORIGIN), ('Origin', ORIGIN)],
    {'Origin': ORIGIN, 'Sec-Fetch-Site': 'cross-site'},
    {'Origin': ORIGIN, 'X-AW-User': 'admin'},
    {'Origin': ORIGIN, 'Authorization': 'Bearer ' + TOKEN},
])
def test_login_rejects_wrong_source_or_mixed_headers_without_verifying(headers):
    client, authority, calls = setup()
    with client:
        result = client.post(BASE, headers=headers, json={'userId': 'fixture', 'credential': TOKEN})
    assert result.status_code in (401, 403)
    assert not authority.sessions and not calls and TOKEN not in result.text


def test_cookie_requests_reverify_and_revoke_on_permission_change():
    state = {'deny': False}
    def changed(request):
        if state['deny']:
            return httpx.Response(401, json={'detail': TOKEN})
    client, authority, calls = setup(changed=changed)
    with client:
        assert login(client).status_code == 200
        assert client.get(ASSETS).status_code == 200
        assert len(calls) == 2
        state['deny'] = True
        result = client.get(ASSETS)
        assert result.status_code == 401 and TOKEN not in result.text
        assert not authority.sessions


def test_viewer_reads_but_never_writes_and_bad_source_cannot_use_cookie():
    client, _, _ = setup(role='viewer')
    with client:
        assert login(client).status_code == 200
        assert client.get(ASSETS).status_code == 200
        assert client.post(ASSETS, headers={'Origin': ORIGIN}).status_code == 403
        assert client.post(ASSETS).status_code == 403
        assert client.get(ASSETS, headers={'Origin': 'https://attacker.invalid'}).status_code == 403
        assert client.get(ASSETS, headers={'X-AW-User': 'admin'}).status_code == 401
        cookie = client.cookies.get(COOKIE)
        client.cookies.clear()
        assert client.get(ASSETS, headers={'Cookie': f'{COOKIE}={cookie}; {COOKIE}={cookie}'}).status_code == 401


def test_expiry_and_restart_fail_closed_without_losing_trusted_proxy_mode():
    clock = [10]
    client, authority, calls = setup(clock=lambda: clock[0])
    with client:
        assert login(client).status_code == 200
        clock[0] += TTL + 1
        assert client.get(ASSETS).status_code == 401
        assert not authority.sessions
        client.cookies.clear()
        result = client.get(BASE, headers={'X-AW-User': 'fixture'})
        assert result.status_code == 200 and result.json()['data']['mode'] == 'trusted-proxy'
        assert client.get(ASSETS, headers={'X-AW-User': 'fixture'}).json()['user'] == 'fixture'
        assert login(client).status_code == 200
        authority.sessions.clear()
        assert client.get(ASSETS).status_code == 401


@pytest.mark.parametrize('status,reason', [(401,'identity-invalid'), (503,'identity-policy-unavailable'), (404,'identity-route-unavailable'), (302,'identity-upstream-invalid')])
def test_platform_errors_are_bounded_and_never_expose_proof(status, reason):
    client, authority, _ = setup(changed=lambda _: httpx.Response(status, json={'detail': TOKEN}))
    with client:
        result = login(client)
        assert result.json()['reason'] == reason
        assert TOKEN not in result.text and not authority.sessions


def test_request_json_duplicates_rate_limit_and_session_capacity():
    client, authority, _ = setup()
    with client:
        result = client.post(BASE, headers={'Origin': ORIGIN, 'Content-Type': 'application/json'},
            content=json.dumps({'credential': TOKEN})[:-1] + ',"userId":"fixture","userId":"fixture"}')
        assert result.status_code == 400
        for _ in range(9):
            assert login(client, token='b'*43).status_code == 401
        assert login(client).status_code == 429
        authority.attempts.clear()
        from app.editor_session import Session
        for index in range(MAX_SESSIONS):
            authority.sessions[str(index)] = Session('fixture', TOKEN, authority.clock() + TTL)
        assert login(client).json()['reason'] == 'session-capacity'


def test_https_public_origin_sets_secure_cookie_and_http_remote_platform_cannot_receive_proof():
    client, authority, calls = setup(public_origin='https://editor.example')
    with client:
        result = login(client, origin='https://editor.example')
        assert result.status_code == 200 and 'Secure' in result.headers['set-cookie']
        authority.platform_url = 'http://platform.example'
        calls.clear()
        assert login(client, origin='https://editor.example').json()['reason'] == 'identity-transport-insecure'
        assert calls == []


def test_shared_cookie_user_change_never_rebinds_another_tabs_draft():
    def changed(request):
        if request.headers.get('x-aw-user') == 'other':
            assert request.headers.get('authorization') == 'Bearer ' + 'b' * 43
            return httpx.Response(200, json={'code': 0, 'contract': CONTRACT, 'data': {
                'userId': 'other', 'name': '另一用户', 'role': 'operator'}})
    client, authority, _ = setup(changed=changed)
    with client:
        assert login(client).status_code == 200
        first_cookie = client.cookies.get(COOKIE)
        # A second tab replaces the shared cookie with a different valid user.
        assert login(client, user='other', token='b' * 43).status_code == 200
        assert client.cookies.get(COOKIE) != first_cookie
        for method in ('GET', 'POST'):
            result = client.request(method, ASSETS, headers={'Origin': ORIGIN})
            assert result.status_code == 409
            assert result.json()['reason'] == 'identity-changed'
            assert result.json()['outcomeUnknown'] is False
            assert 'a' * 43 not in result.text and 'b' * 43 not in result.text
        # A newly mounted tab can assert its own verified user.
        assert client.get(ASSETS, headers={'X-AW-Scene-User': 'other'}).json()['user'] == 'other'
        client.headers.pop('X-AW-Scene-User')
        assert client.get(ASSETS).status_code == 409
        duplicate = client.post(ASSETS, headers=[('Origin', ORIGIN), ('X-AW-Scene-User', 'other'), ('X-AW-Scene-User', 'other')])
        assert duplicate.status_code == 409 and duplicate.json()['outcomeUnknown'] is False


def test_another_tab_logout_cannot_fall_back_to_anonymous_legacy_proxy():
    client, _, calls = setup()
    with client:
        assert login(client).status_code == 200
        client.cookies.clear()  # browser-wide logout in another tab
        calls.clear()
        for method in ('GET', 'POST'):
            result = client.request(method, ASSETS, headers={'Origin': ORIGIN})
            assert result.status_code == 401 and result.json()['outcomeUnknown'] is False
        assert calls == []
        # An existing trusted proxy still supplies its separately verified identity.
        assert client.get(ASSETS, headers={'X-AW-User': 'fixture'}).json()['user'] == 'fixture'
