"""Header-token scene SSO boundary tests with an isolated mocked platform."""
import json

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.editor_session import BASE, CLIENT, SSO, TTL, EditorSessions, EditorSessionMiddleware

ORIGIN = 'http://127.0.0.1:8010'
CREDENTIAL = 'a' * 43
SESSION_TOKEN = 'b' * 43
SSO_CODE = 'c' * 43
ASSETS = '/api/v1/scene-editor/assets'


def setup(*, role='operator', changed=None, public_origin=''):
    calls, revoked = [], set()
    def response(data=None, status=200):
        return httpx.Response(status, json={'code': 0, 'data': data or {}})
    def handler(request):
        calls.append(request)
        if changed:
            result = changed(request)
            if result is not None:
                return result
        body = json.loads(request.content) if request.content else {}
        auth = request.headers.get('authorization')
        if request.url.path.endswith('/auth/sso-login'):
            if body != {'client': CLIENT, 'userId': 'fixture', 'credential': CREDENTIAL}:
                return httpx.Response(401, json={'reason': 'identity-invalid'})
            return response({'token': SESSION_TOKEN,
                'user': {'id': 'fixture', 'name': '测试用户', 'role': role},
                'expiresInSeconds': TTL})
        if request.url.path.endswith('/auth/sso-redeem'):
            if body != {'client': CLIENT, 'code': SSO_CODE}:
                return httpx.Response(401, json={'reason': 'sso-code-invalid'})
            return response({'token': SESSION_TOKEN,
                'user': {'id': 'fixture', 'name': '测试用户', 'role': role},
                'expiresInSeconds': TTL})
        if request.url.path.endswith('/auth/session/resolve'):
            if (request.method != 'GET' or auth != 'Bearer ' + SESSION_TOKEN or SESSION_TOKEN in revoked
                    or request.headers.get('x-aw-service-client') != CLIENT):
                return httpx.Response(401, json={'reason': 'session-expired'})
            expected = request.headers.get('x-aw-user')
            if expected is not None and expected != 'fixture':
                return httpx.Response(401, json={'reason': 'session-identity-mismatch'})
            return response({'authenticated': True,
                'user': {'id': 'fixture', 'name': '测试用户', 'role': role},
                'expiresInSeconds': TTL})
        if request.url.path.endswith('/auth/sso-revoke'):
            if auth != 'Bearer ' + SESSION_TOKEN or body != {'client': CLIENT}:
                return httpx.Response(401, json={'reason': 'session-expired'})
            revoked.add(SESSION_TOKEN)
            return response({'revoked': True})
        return httpx.Response(404, json={'detail': 'not found'})
    authority = EditorSessions('http://127.0.0.1:8000', 1,
        lambda: httpx.MockTransport(handler), public_origin=public_origin)
    app = FastAPI()
    app.add_middleware(EditorSessionMiddleware, authority=authority)
    app.include_router(authority.router())
    @app.api_route(ASSETS, methods=['GET', 'POST', 'DELETE'])
    @app.api_route('/api/v1/scene-export/esmini', methods=['GET', 'POST'])
    @app.api_route('/api/v1/scene-import/validate', methods=['GET', 'POST'])
    async def assets(request: Request):
        return {'user': request.headers.get('x-aw-user'),
                'hasToken': request.headers.get('authorization') == 'Bearer ' + SESSION_TOKEN,
                'client': request.headers.get('x-aw-service-client')}
    return TestClient(app, base_url=ORIGIN), authority, calls, revoked


def login(client, *, user='fixture', credential=CREDENTIAL, origin=ORIGIN):
    return client.post(BASE, headers={'Origin': origin}, json={'userId': user, 'credential': credential})


def headers(*, token=SESSION_TOKEN, user='fixture', write=False):
    result = {'Authorization': 'Bearer ' + token, 'X-AW-Scene-User': user}
    if write:
        result['Origin'] = ORIGIN
    return result


def test_login_returns_token_without_cookie_and_each_request_must_send_header():
    client, authority, calls, revoked = setup()
    with client:
        assert client.get(BASE).status_code == 401
        assert client.get(ASSETS).status_code == 401
        result = login(client)
        assert result.status_code == 200, result.text
        assert result.json()['data']['token'] == SESSION_TOKEN
        assert result.json()['data']['expiresInSeconds'] == TTL
        assert 'set-cookie' not in result.headers and CREDENTIAL not in result.text
        assert client.get(ASSETS).status_code == 401
        assert client.get(ASSETS, headers=headers()).json() == {'user': 'fixture', 'hasToken': True, 'client': CLIENT}
        assert client.post(ASSETS, headers=headers(write=True)).status_code == 200
        assert client.get(BASE, headers={'Authorization': 'Bearer ' + SESSION_TOKEN}).json()['data']['userId'] == 'fixture'
        assert client.delete(BASE, headers=headers(write=True)).status_code == 200
        assert SESSION_TOKEN in revoked
        assert client.get(ASSETS, headers=headers()).status_code == 401
    assert all(item.url.host == '127.0.0.1' for item in calls)
    assert not hasattr(authority, 'sessions') and not hasattr(authority, 'attempts')


@pytest.mark.parametrize('path', [ASSETS, '/api/v1/scene-export/esmini', '/api/v1/scene-import/validate'])
def test_every_business_api_rejects_missing_bad_duplicate_and_cookie_tokens(path):
    client, _, _, _ = setup()
    with client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers={'Cookie': 'aw_scene_session=' + SESSION_TOKEN}).status_code == 401
        assert client.get(path, headers=headers(token='bad')).status_code == 401
        assert client.get(path, headers=[('Authorization', 'Bearer ' + SESSION_TOKEN),
            ('Authorization', 'Bearer ' + SESSION_TOKEN), ('X-AW-Scene-User', 'fixture')]).status_code == 401
        assert client.get(path, headers=headers()).status_code == 200


def test_sso_code_is_exchanged_server_side_and_returns_only_child_token():
    client, _, calls, _ = setup()
    with client:
        result = client.post(SSO, headers={'Origin': ORIGIN}, json={'code': SSO_CODE})
        assert result.status_code == 200
        data = result.json()['data']
        assert data['token'] == SESSION_TOKEN and data['mode'] == 'sso'
        assert SSO_CODE not in result.text and CREDENTIAL not in result.text
        assert 'set-cookie' not in result.headers
        exchange = next(item for item in calls if item.url.path.endswith('/auth/sso-redeem'))
        assert json.loads(exchange.content) == {'client': CLIENT, 'code': SSO_CODE}
        assert not exchange.headers.get('cookie')


@pytest.mark.parametrize('request_headers', [{}, {'Origin': 'http://attacker.invalid'}, {'Origin': 'null'},
    [('Origin', ORIGIN), ('Origin', ORIGIN)], {'Origin': ORIGIN, 'Sec-Fetch-Site': 'cross-site'},
    {'Origin': ORIGIN, 'Authorization': 'Bearer ' + SESSION_TOKEN}])
def test_login_rejects_bad_source_or_mixed_existing_tokens_without_upstream(request_headers):
    client, _, calls, _ = setup()
    with client:
        result = client.post(BASE, headers=request_headers, json={'userId': 'fixture', 'credential': CREDENTIAL})
    assert result.status_code in (401, 403) and calls == []
    assert CREDENTIAL not in result.text


def test_sso_rejects_bad_code_or_origin_before_upstream():
    client, _, calls, _ = setup()
    with client:
        assert client.post(SSO, json={'code': SSO_CODE}).status_code == 403
        assert client.post(SSO, headers={'Origin': ORIGIN}, json={'code': 'bad'}).status_code == 400
    assert calls == []


def test_redis_revalidation_and_revocation_happen_for_every_request():
    state = {'deny': False}
    def changed(request):
        if state['deny'] and request.url.path.endswith('/auth/session/resolve'):
            return httpx.Response(401, json={'detail': SESSION_TOKEN})
    client, _, calls, _ = setup(changed=changed)
    with client:
        assert client.get(ASSETS, headers=headers()).status_code == 200
        assert client.get(ASSETS, headers=headers()).status_code == 200
        assert sum(item.url.path.endswith('/auth/session/resolve') for item in calls) == 2
        state['deny'] = True
        denied = client.get(ASSETS, headers=headers())
        assert denied.status_code == 401 and SESSION_TOKEN not in denied.text


def test_viewer_read_only_and_user_binding_cannot_be_forged():
    client, _, _, _ = setup(role='viewer')
    with client:
        assert client.get(ASSETS, headers=headers()).status_code == 200
        assert client.post(ASSETS, headers=headers(write=True)).status_code == 403
        assert client.get(ASSETS, headers=headers(user='other')).status_code == 401
        assert client.get(ASSETS, headers={'Authorization': 'Bearer ' + SESSION_TOKEN}).status_code == 401
        assert client.post(ASSETS, headers=headers()).status_code == 403
        wrong_origin = {**headers(), 'Origin': 'https://attacker.invalid'}
        assert client.get(ASSETS, headers=wrong_origin).status_code == 403


@pytest.mark.parametrize('status,reason', [(401, 'identity-invalid'), (503, 'identity-store-unavailable'),
    (404, 'identity-route-unavailable'), (302, 'identity-upstream-invalid')])
def test_platform_errors_never_expose_tokens_or_credentials(status, reason):
    client, _, _, _ = setup(changed=lambda _: httpx.Response(status, json={'detail': CREDENTIAL}))
    with client:
        denied = login(client)
        assert denied.json()['reason'] == reason
        assert CREDENTIAL not in denied.text and SESSION_TOKEN not in denied.text


def test_duplicate_json_and_insecure_remote_platform_are_rejected():
    client, authority, calls, _ = setup()
    with client:
        duplicate = '{"userId":"fixture","userId":"fixture","credential":"' + CREDENTIAL + '"}'
        assert client.post(BASE, headers={'Origin': ORIGIN, 'Content-Type': 'application/json'}, content=duplicate).status_code == 400
        authority.platform_url = 'http://platform.example'
        calls.clear()
        assert login(client).json()['reason'] == 'identity-transport-insecure'
        assert calls == []


def test_actual_editor_proxy_forwards_header_token_and_service_audience_for_scenarios_and_assets():
    from app import main
    calls = []
    def handler(request):
        calls.append(request)
        assert request.headers.get('authorization') == 'Bearer ' + SESSION_TOKEN
        assert request.headers.get('x-aw-service-client') == CLIENT
        if request.url.path.endswith('/auth/session/resolve'):
            return httpx.Response(200, json={'code': 0, 'data': {'authenticated': True,
                'user': {'id': 'fixture', 'name': '测试用户', 'role': 'operator'}, 'expiresInSeconds': TTL}})
        assert request.headers.get('x-aw-user') == 'fixture'
        if request.url.path == '/api/v1/scenarios':
            return httpx.Response(200, json={'code': 0, 'data': {'scenarios': []}})
        if request.url.path == '/api/v1/resources/actor-assets':
            return httpx.Response(200, json={'code': 0, 'contract': 'aw-hil.actor-assets/1',
                'data': {'assets': [], 'total': 0}})
        return httpx.Response(404, json={'detail': 'not found'})
    main.set_transport(httpx.MockTransport(handler))
    try:
        with TestClient(main.app, base_url=ORIGIN) as client:
            assert client.get('/api/v1/scenarios', headers=headers()).status_code == 200
            assert client.get('/api/v1/scene-editor/assets', headers=headers()).status_code == 200
        assert {request.url.path for request in calls} >= {
            '/api/v1/scenarios', '/api/v1/resources/actor-assets', '/api/v1/auth/session/resolve'}
    finally:
        main.set_transport(None)
