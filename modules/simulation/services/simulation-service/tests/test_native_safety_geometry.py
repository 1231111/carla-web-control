from types import SimpleNamespace as NS

import pytest

from application.runtime.native_safety_geometry import (dual_path_collision_status,
    native_obb, obb_overlap_3d, validate_geometry_observation)


def vector(x=0., y=0., z=0.):
    return NS(x=x, y=y, z=z)


def rotation(pitch=0., yaw=0., roll=0.):
    return NS(pitch=pitch, yaw=yaw, roll=roll)


def actor(actor_id=11, x=0., y=0., z=0., yaw=0.):
    return NS(id=actor_id, get_transform=lambda: NS(location=vector(x, y, z),
                                                    rotation=rotation(yaw=yaw)))


def bbox(cx=0., cy=0., cz=0., ex=1., ey=1., ez=1., yaw=0.):
    return NS(location=vector(cx, cy, cz), extent=vector(ex, ey, ez),
              rotation=rotation(yaw=yaw))


def geometry_frame(overlaps, missing=(), complete=None):
    expected = [{"sourceId": "geometry:ego:" + str(index),
                 "egoActorId": "ego", "participantActorId": "p" + str(index)}
                for index in range(len(overlaps) + len(missing))]
    rows = []
    for index, overlap in enumerate(overlaps):
        rows.append({"sourceId": expected[index]["sourceId"], "status": "overlap" if overlap else "separated",
                     "overlap": overlap, "signedGapM": -1. if overlap else 1.,
                     "frameId": 10, "simTimeSec": .5, "source": "carla-native-snapshot.find"})
    return {"contractVersion": "aw-hil.safety-observation/2", "runId": "run",
        "vehicleId": "ego", "frameId": 10, "simTimeSec": .5,
        "source": "carla-native-snapshot.find", "complete": (not missing if complete is None else complete),
        "bboxPolicy": {"kind": "3d-obb-sat", "coordinate": "enu", "toleranceM": 1e-7},
        "expectedPairs": expected, "overlaps": rows,
        "missingSources": [expected[index]["sourceId"] for index in range(len(overlaps), len(expected))],
        "trafficLights": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True},
        "scriptTriggers": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True}}


def test_native_obb_composes_local_center_and_actor_yaw_in_enu():
    value = native_obb("ego", actor(x=10., y=4., yaw=90.),
                       bbox(cx=2., cy=1., cz=.5, ex=2., ey=1., ez=.5, yaw=30.),
                       frame_id=10, sim_time_sec=.5, world_id="17")
    assert value["source"] == "carla-native-snapshot.find"
    assert value["center"] == pytest.approx({"x": 9., "y": -6., "z": .5})
    assert value["halfExtents"] == {"x": 2., "y": 1., "z": .5}
    assert value["frameId"] == 10 and value["simTimeSec"] == .5


def test_obb_sat_rejects_pure_z_separation_and_accepts_rotated_penetration():
    first = native_obb("a", actor(), bbox(ex=1., ey=1., ez=1.),
                       frame_id=10, sim_time_sec=.5, world_id="17")
    separated = native_obb("b", actor(z=2.1), bbox(ex=1., ey=1., ez=1.),
                           frame_id=10, sim_time_sec=.5, world_id="17")
    assert obb_overlap_3d(first, separated)["overlap"] is False
    rotated = native_obb("c", actor(x=1., yaw=45.), bbox(ex=1., ey=1., ez=1.),
                         frame_id=10, sim_time_sec=.5, world_id="17")
    result = obb_overlap_3d(first, rotated)
    assert result["overlap"] is True and result["penetrationDepthM"] > 0


def test_geometry_missing_pair_is_explicit_and_never_inferred_from_received_rows():
    value = geometry_frame([False], missing=["geometry:ego:1"])
    validate_geometry_observation(value)
    assert value["complete"] is False
    assert value["missingSources"] == ["geometry:ego:1"]
    assert dual_path_collision_status(None, value)["status"] == "inconclusive"


def test_geometry_overlap_is_a_collision_observation_even_when_event_path_is_silent():
    value = geometry_frame([True])
    result = dual_path_collision_status(None, value)
    assert result["status"] == "collision-observed"
    assert result["geometryOverlapCount"] == 1 and result["eventCount"] == 0


def test_geometry_rejects_expected_source_inference_or_wrong_frame():
    value = geometry_frame([False])
    value["overlaps"][0]["sourceId"] = "geometry:unexpected"
    with pytest.raises(ValueError):
        validate_geometry_observation(value)
    value = geometry_frame([False])
    value["overlaps"][0]["frameId"] = 11
    with pytest.raises(ValueError):
        validate_geometry_observation(value)
