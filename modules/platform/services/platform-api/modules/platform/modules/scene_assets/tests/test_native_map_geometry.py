"""Authenticated original map forwarding does not create records or qualifications."""
from hashlib import sha256
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from cluster_runtime.native_map_geometry import CONTRACT
from modules.platform.modules.scene_assets.api.native_map_geometry import build_native_map_router


def geometry():
    return {'contractVersion': CONTRACT, 'sourceSha256': 'a' * 64, 'worldId': '12', 'mapName': 'Town10',
            'opendriveSha256': 'b' * 64, 'coordinateSystem': 'ENU', 'sampleDistanceM': 2,
            'lanes': [{'roadId': '1', 'sectionId': 0, 'laneId': -1, 'laneType': 'Driving',
                       'marking': {'left': ['Solid'], 'right': ['Broken']},
                       'centerline': [[0., 0., 3.]], 'leftEdge': [[0., 2., 3.]], 'rightEdge': [[0., -2., 3.]]}],
            'engineVerified': False, 'productionAccepted': False}


def test_authentication_and_parameters_precede_read_and_only_get_is_exposed():
    read = AsyncMock(return_value=geometry()); principal = {'actor': None}
    app = FastAPI(); app.include_router(build_native_map_router(read, lambda _: principal['actor']))
    with TestClient(app) as client:
        path = '/api/v1/scene-assets/native-map-geometry'
        assert client.get(path).status_code == 401
        principal['actor'] = {'id': 'reader', 'role': 'unknown'}
        assert client.get(path).status_code == 403
        principal['actor']['role'] = 'viewer'
        assert client.get(path + '?worldId=12').status_code == 422
        read.assert_not_awaited()
        response = client.get(path)
        assert response.status_code == 200 and response.json()['data'] == geometry()
        assert response.headers['cache-control'] == 'no-store'
        assert client.post(path).status_code == 405
    read.assert_awaited_once_with()


@pytest.mark.parametrize('patch', [{'lanes': []}, {'productionAccepted': True}, {'worldId': None}])
def test_invalid_gateway_readback_never_becomes_a_preview(patch):
    read = AsyncMock(return_value={**geometry(), **patch})
    app = FastAPI(); app.include_router(build_native_map_router(read, lambda _: {'id': 'reader', 'role': 'operator'}))
    with TestClient(app) as client:
        assert client.get('/api/v1/scene-assets/native-map-geometry').status_code == 502
