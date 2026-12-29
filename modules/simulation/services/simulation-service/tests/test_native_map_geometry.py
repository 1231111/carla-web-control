"""Native map readback never mutates a CARLA world."""
from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from application.runtime.native_map_geometry import capture_map_geometry
from cluster_runtime.native_map_geometry import MAX_POINTS, validate_map_geometry
from interfaces.http.exam_controller import create_exam_router


def runtime():
    xodr = '<OpenDRIVE><header revMajor="1" revMinor="4" /></OpenDRIVE>'
    source = {"serverVersion": "1.0", "worldId": "12", "mapName": "/Game/Town10", "opendriveSha256": sha256(xodr.encode()).hexdigest()}
    def waypoint(s):
        transform = NS(location=NS(x=s, y=-2., z=3.), get_right_vector=lambda: NS(x=0., y=1., z=0.))
        return NS(road_id=1, section_id=0, lane_id=-1, s=s, lane_type='Driving', lane_width=4.,
                  transform=transform, left_lane_marking=NS(type='Solid'), right_lane_marking=NS(type='Broken'))
    native_map = NS(name=source["mapName"], to_opendrive=Mock(return_value=xodr),
                    generate_waypoints=Mock(return_value=[waypoint(2.), waypoint(0.)]))
    world = NS(id=12, get_map=Mock(return_value=native_map))
    return NS(world=world, native_source=Mock(return_value=source)), source


def test_exact_readback_binds_original_xodr_and_complete_source_without_world_writes():
    native, source = runtime()
    result = capture_map_geometry(native)
    assert validate_map_geometry(result) == result
    assert result["sourceSha256"] == sha256(json.dumps(source, sort_keys=True,
        separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    assert result["worldId"] == source["worldId"] and result["mapName"] == source["mapName"]
    assert result["engineVerified"] is False and result["productionAccepted"] is False
    assert native.native_source.call_count == 2
    assert vars(native.world).keys() == {"id", "get_map"}
    lane = result['lanes'][0]
    assert lane['centerline'] == [[0., 2., 3.], [2., 2., 3.]]
    assert lane['leftEdge'][0] == [0., 4., 3.] and lane['rightEdge'][0] == [0., 0., 3.]
    assert lane['marking'] == {'left': ['Solid', 'Solid'], 'right': ['Broken', 'Broken']}
    native.world.get_map().generate_waypoints.assert_called_once_with(2.0)


@pytest.mark.parametrize("kind", ["version", "world", "source", "map", "hash", "oversize"])
def test_drift_mismatch_and_oversize_fail_closed(kind):
    native, source = runtime()
    if kind == "version": source['serverVersion'] = '0.9.16'
    elif kind == "world": native.world.id = 13
    elif kind == "source": native.native_source.side_effect = [source, {**source, "weather": {"rain": 1}}]
    elif kind == "map": native.world.get_map().name = "OtherTown"
    elif kind == "hash": native.world.get_map().to_opendrive.return_value = '<OpenDRIVE />'
    else: native.world.get_map().generate_waypoints.return_value *= (MAX_POINTS // 2 + 1)
    with pytest.raises(ValueError): capture_map_geometry(native)


def test_wire_validation_rejects_tampered_identity_flags_and_extra_fields():
    native, _ = runtime()
    value = capture_map_geometry(native)
    for patch in ({"opendriveSha256": "invalid"}, {"worldId": "unknown"}, {"engineVerified": True},
                  {"productionAccepted": True}, {"unexpected": True}):
        with pytest.raises(ValueError): validate_map_geometry({**deepcopy(value), **patch})
    invalid = deepcopy(value); invalid['lanes'][0]['centerline'][0][0] = float('nan')
    with pytest.raises(ValueError): validate_map_geometry(invalid)


def test_http_readback_requires_deployment_identity_and_rejects_client_overrides():
    native, _ = runtime()
    factory = Mock(return_value=native)
    app = FastAPI(); app.include_router(create_exam_router(factory, execution_key="fixture", enabled=True))
    with TestClient(app) as client:
        path = '/api/engine/exam/map-geometry/readback'
        assert client.get(path).status_code == 401
        assert client.get(path + '?worldId=13', headers={'x-aistar-execution-key': 'fixture'}).status_code == 422
        factory.assert_not_called()
        response = client.get(path, headers={'x-aistar-execution-key': 'fixture'})
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        assert validate_map_geometry(response.json())
        assert client.post(path).status_code == 405
