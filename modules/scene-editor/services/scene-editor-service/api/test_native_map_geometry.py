"""Read-only native map samples are not imported or persisted as authored roads."""
from copy import deepcopy

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from app.native_map_geometry import create_native_map_router


def preview():
    return {'contractVersion': 'aw-hil.native-map-preview/1', 'sourceSha256': 'a' * 64,
            'worldId': '12', 'mapName': 'Town10', 'opendriveSha256': 'b' * 64,
            'coordinateSystem': 'ENU', 'sampleDistanceM': 2, 'lanes': [
                {'roadId': '1', 'sectionId': 0, 'laneId': -1, 'laneType': 'Driving',
                 'marking': {'left': ['Solid'], 'right': ['Broken']}, 'centerline': [[0., 0., 3.]],
                 'leftEdge': [[0., 2., 3.]], 'rightEdge': [[0., -2., 3.]]}],
            'engineVerified': False, 'productionAccepted': False}


def client(handler):
    app = FastAPI(); app.include_router(create_native_map_router('http://platform.invalid', 1,
        lambda: httpx.MockTransport(handler)))
    return TestClient(app)


def test_proxy_preserves_exact_source_and_only_forwards_authenticated_get():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={'code': 0, 'data': preview()})
    with client(handler) as session:
        path = '/api/v1/scene-editor/roads/native-map-geometry'
        assert session.get(path).status_code == 401
        auth = {'X-AW-User': 'viewer', 'Authorization': 'Bearer test-only'}
        assert session.get(path + '?worldId=1', headers=auth).status_code == 422
        assert calls == []
        response = session.get(path, headers=auth)
        assert response.status_code == 200 and response.json()['data'] == preview()
        assert response.headers['cache-control'] == 'no-store'
        assert session.post(path, headers=auth).status_code == 405
    assert len(calls) == 1 and calls[0].method == 'GET'
    assert calls[0].url.path == '/api/v1/scene-assets/native-map-geometry'
    assert calls[0].headers['authorization'] == auth['Authorization']


@pytest.mark.parametrize('kind', ['coordinates', 'source', 'extra', 'production'])
def test_invalid_upstream_never_becomes_geometry(kind):
    value = deepcopy(preview())
    if kind == 'coordinates': value['lanes'][0]['centerline'] = [[1., 2.]]
    elif kind == 'source': value['sourceSha256'] = 'invalid'
    elif kind == 'extra': value['persisted'] = True
    else: value['productionAccepted'] = True
    with client(lambda _: httpx.Response(200, json={'code': 0, 'data': value})) as session:
        result = session.get('/api/v1/scene-editor/roads/native-map-geometry', headers={'X-AW-User': 'viewer'})
        assert result.status_code == 502


@pytest.mark.parametrize('status', [401, 403, 503])
def test_upstream_authentication_and_offline_failures_remain_visible(status):
    with client(lambda _: httpx.Response(status, json={'detail': 'rejected'})) as session:
        result = session.get('/api/v1/scene-editor/roads/native-map-geometry', headers={'X-AW-User': 'viewer'})
        assert result.status_code == status and result.json()['data'] is None


def test_published_wire_contract_is_exact_and_independent_editor_import_is_local():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / 'tools/publish-contract.py'
    spec = importlib.util.spec_from_file_location('map_publisher_fixture', path)
    publisher = importlib.util.module_from_spec(spec); spec.loader.exec_module(publisher)
    assert publisher.publish_native_map(check=True)['contract'] == 'aw-hil.native-map-preview/1'
    endpoint = Path(__file__).parent / 'app/native_map_geometry.py'
    assert 'from .native_map_contract import' in endpoint.read_text(encoding='utf-8')
    assert 'cluster_runtime' not in endpoint.read_text(encoding='utf-8')
