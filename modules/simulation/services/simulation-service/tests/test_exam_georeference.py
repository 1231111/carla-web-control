"""Map projection inputs are native static metadata, never actor ground truth."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace as NS

import pytest

from application.runtime.exam_frames import FrameUnavailable
from application.runtime.exam_runtime import ExamRuntime
from cluster_runtime.input_catalog import validate_input_value


class NativeMap:
    name = "TownFixture"

    def __init__(self):
        self.calls = []
        self.road = "fixture-road"

    def to_opendrive(self):
        return self.road

    def transform_to_geolocation(self, location):
        self.calls.append((location.x, location.y, location.z))
        return NS(latitude=49. + location.x * 1e-7 - location.y * 9e-6,
                  longitude=8. + location.x * 1.4e-5 + location.y * 2e-7, altitude=42. + location.z)


def fixture():
    native_map = NativeMap()
    world = NS(id=17, get_map=lambda: native_map)
    carla = NS(Location=lambda **kwargs: NS(**kwargs))
    runtime = ExamRuntime(world, carla, None, None, None)
    plan = {"scenario": {"versionId": "scenario-v1", "map": native_map.name,
                          "mapSha256": sha256(native_map.road.encode()).hexdigest(), "route": []},
            "objects": [{"selectedInputs": [{"inputId": "map_lanes"}]}]}
    snapshot = NS(frame=7, timestamp=NS(elapsed_seconds=.35))
    # This actor exposes no pose or native-state getter.
    return runtime, plan, snapshot, NS(), native_map


def test_native_projection_samples_static_enu_axes_and_is_cached_without_actor_data():
    runtime, plan, snapshot, ego, native_map = fixture()
    inputs = {}
    runtime._native_context(inputs, plan, snapshot, ego)
    observation = inputs["map_lanes"]
    validate_input_value("map_lanes", observation, {"frameId": 7, "simTimeSec": .35})
    geo = observation["data"]["georeference"]
    assert native_map.calls == [(0., 0., 0.), (100., 0., 0.), (0., -100., 0.)]
    assert geo["latitudeDeg"] == 49. and geo["longitudeDeg"] == 8. and geo["altitudeM"] == 42.
    assert geo["latitudePerMeterEast"] == pytest.approx(1e-7)
    assert geo["latitudePerMeterNorth"] == pytest.approx(9e-6)
    assert geo["longitudePerMeterEast"] == pytest.approx(1.4e-5)
    assert geo["longitudePerMeterNorth"] == pytest.approx(-2e-7)
    # A consumer cannot mutate the cached origin or the next frame's metadata.
    geo["altitudeM"] = -1.
    again = {}
    runtime._native_context(again, plan, snapshot, ego)
    assert again["map_lanes"]["data"]["georeference"]["altitudeM"] == 42.
    assert len(native_map.calls) == 3


def test_unselected_map_does_not_require_or_query_a_native_projection():
    runtime, plan, snapshot, ego, native_map = fixture()
    plan["objects"][0]["selectedInputs"] = [{"inputId": "target_speed"}]
    inputs = {}
    runtime._native_context(inputs, plan, snapshot, ego)
    assert "georeference" not in inputs["map_lanes"]["data"]
    assert native_map.calls == []


@pytest.mark.parametrize("bad_source", ["name", "road"])
def test_projection_rejects_frozen_native_map_source_drift_before_sampling(bad_source):
    runtime, plan, snapshot, ego, native_map = fixture()
    setattr(native_map, bad_source, "different")
    with pytest.raises(FrameUnavailable, match="source differs"):
        runtime._native_context({}, plan, snapshot, ego)
    assert native_map.calls == []


@pytest.mark.parametrize("projection", [
    lambda location: NS(latitude=49., longitude=8., altitude=42.),
    lambda location: NS(latitude=float("nan"), longitude=8., altitude=42.),
    lambda location: NS(latitude=49., longitude=181., altitude=42.),
])
def test_invalid_or_degenerate_native_projection_cannot_be_a_healthy_input(projection):
    runtime, plan, snapshot, ego, native_map = fixture()
    native_map.transform_to_geolocation = projection
    with pytest.raises(FrameUnavailable, match="georeference unavailable"):
        runtime._native_context({}, plan, snapshot, ego)
    assert runtime._map_georeference_cache == {}


def test_a_new_frozen_map_hash_gets_its_own_native_projection_samples():
    runtime, plan, _, _, native_map = fixture()
    first = runtime._map_georeference(plan)
    native_map.road = "updated-road"
    changed = deepcopy(plan)
    changed["scenario"]["mapSha256"] = sha256(native_map.road.encode()).hexdigest()
    assert runtime._map_georeference(changed) == first
    assert len(native_map.calls) == 6
