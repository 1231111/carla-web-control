"""Offline pure preparation checks; no bootstrap, CARLA or server imports."""
from __future__ import annotations

from copy import deepcopy
import inspect
import json
import unittest

from backend.application.runtime.scene_preparation import compile_existing_scene


def snapshot():
    return {"schemaVersion": "1.0", "sceneId": "scene-1", "map": {"mapId": "Town03", "name": "Town 03"},
        "coordinateSystem": {"type": "ENU", "unit": "m", "yawConvention": "ccw-from-east", "origin": {"x": 0, "y": 0, "z": 0}},
        "egoVehicle": {"id": "ego", "role": "ego", "model": "vehicle.tesla.model3", "pose": {"x": 10., "y": -20., "z": 1., "yaw": -90.},
            "speedMps": 0., "dynamics": {"massKg": 1500., "wheelbaseM": 2.8}, "behavior": "idle", "routeId": None, "color": "17,37,103"},
        "traffic": [], "obstacles": [], "routes": [], "events": [], "sensors": [],
        "environment": {"rain": .3, "fog": .2, "snow": 0., "roadFriction": .8, "weather": "clear", "timeOfDay": "day", "roadState": "dry", "lighting": None, "clockTime": None},
        "metadata": {"name": "Offline existing scene", "source": "isolated-test"}}


def profile():
    return {"gatewayId": "10e371eb-f09d-4385-9498-fdc743220f52", "source": {"worldId": "18446744073709551615", "egoId": 34, "cameraId": None},
        "observedAt": 1796350000., "clock": {"frame": 100, "simulationTime": 500., "ageMs": 10.},
        "mapId": "/Game/Carla/Maps/Town03", "ego": {"actorId": 34, "entityId": "ego", "typeId": "vehicle.tesla.model3", "pose": {"x": 10., "y": 20., "z": 1., "yaw": 90.},
            "speedMps": 0., "color": "17,37,103", "physics": {"massKg": 1500., "wheelbaseM": 2.8}},
        "sensors": [], "environment": {"precipitation": 30., "fog_density": 20., "snow": 0., "roadFriction": .8, "weather": "clear", "timeOfDay": "day", "roadState": "dry"}}


def lidar_snapshot():
    return {"id": "lidar", "type": "lidar", "mountEntityId": "ego", "position": {"x": 1., "y": -2., "z": 2.4},
        "rotation": {"roll": 0., "pitch": 0., "yaw": -30.}, "frequencyHz": 10., "fovDeg": 360., "rangeM": 80., "noiseSigma": .02,
        "supported": True, "calibration": {"channels": 128, "timeOffsetMs": 0}}


def lidar_profile():
    return {"kind": "lidar", "sensorId": 36, "parentId": 34, "generation": 2,
        "mount": {"position": {"x": 1., "y": 2., "z": 2.4}, "rotation": {"roll": 0., "pitch": 0., "yaw": 30.}},
        "attributes": {"sensor_tick": "0.1", "horizontal_fov": "360", "range": "80", "noise_stddev": "0.02", "channels": "128"}}


class ExistingScenePreparationTests(unittest.TestCase):
    def setUp(self):
        self.snap, self.native = snapshot(), profile()

    def check(self, report, field):
        return next(row for row in report["checks"] if row["field"] == field)

    def test_pure_match_has_no_operations_and_does_not_modify_inputs(self):
        before = deepcopy((self.snap, self.native))
        report = compile_existing_scene(self.snap, self.native, self.native["source"])
        self.assertTrue(report["preparationReady"], report["checks"])
        self.assertEqual(report["mode"], "bind-existing")
        self.assertEqual(report["operations"], [])
        self.assertEqual((self.snap, self.native), before)
        self.assertEqual(len(report["snapshotHash"]), 64)
        self.assertEqual(report, compile_existing_scene(self.snap, self.native, self.native["source"]))

    def test_exact_enu_axes_and_yaw_independent_oracle(self):
        self.assertTrue(compile_existing_scene(self.snap, self.native)["preparationReady"])
        for axis in ("x", "y", "z", "yaw"):
            changed = deepcopy(self.native); changed["ego"]["pose"][axis] += 1
            report = compile_existing_scene(self.snap, changed)
            self.assertFalse(report["preparationReady"])
            self.assertEqual(self.check(report, "egoVehicle.pose." + axis)["status"], "mismatch")
        self.native["ego"]["pose"]["yaw"] = -270.
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "egoVehicle.pose.yaw")["status"], "matched")

    def test_native_lidar_mount_and_attributes_match_without_sampling_or_reconfiguration(self):
        self.snap["sensors"] = [lidar_snapshot()]; self.native["sensors"] = [lidar_profile()]
        result = compile_existing_scene(self.snap, self.native)
        self.assertTrue(result["preparationReady"], result["checks"])
        self.assertEqual(result["operations"], [])
        self.native["sensors"][0]["attributes"]["channels"] = "64"
        result = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(result, "sensors[0].calibration.channels")["status"], "mismatch")

    def test_unknown_map_and_wrong_actual_map_never_load_or_substitute(self):
        self.snap["map"]["mapId"] = "Town99"
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "map.mapId")["status"], "unsupported")
        self.snap["map"]["mapId"] = "Town01"
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "map.mapId")["status"], "mismatch")
        self.assertEqual(report["operations"], [])

    def test_only_explicit_model_aliases_or_exact_native_blueprint_are_allowed(self):
        self.snap["egoVehicle"]["model"] = "tesla-model3"
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "egoVehicle.model")["status"], "matched")
        for model in ("sedan", "vehicle.*", "carla-vehicle", "vehicle.audi.a2"):
            self.snap["egoVehicle"]["model"] = model
            report = compile_existing_scene(self.snap, self.native)
            self.assertFalse(report["preparationReady"])

    def test_nonzero_origin_and_unknown_yaw_convention_are_blocked(self):
        self.snap["coordinateSystem"]["origin"]["x"] = 100
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "coordinateSystem.origin.x")["status"], "unsupported")
        self.snap["coordinateSystem"]["origin"]["x"] = 0
        self.snap["coordinateSystem"]["yawConvention"] = "clockwise"
        self.assertFalse(compile_existing_scene(self.snap, self.native)["preparationReady"])

    def test_non_native_dynamics_are_not_misrepresented_as_native_physics(self):
        for model in ("kinematic", "bicycle", "chrono", "unrecognized"):
            self.snap["egoVehicle"]["dynamics"]["dynamicsModel"] = model
            report = compile_existing_scene(self.snap, self.native)
            self.assertEqual(self.check(report, "egoVehicle.dynamics.dynamicsModel")["status"], "unsupported")
        del self.snap["egoVehicle"]["dynamics"]["dynamicsModel"]
        self.snap["egoVehicle"]["dynamics"]["maxBrakeForceN"] = 12000
        self.assertFalse(compile_existing_scene(self.snap, self.native)["preparationReady"])

    def test_missing_physics_is_not_filled_with_scene_defaults(self):
        del self.native["ego"]["physics"]["wheelbaseM"]
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "egoVehicle.dynamics.wheelbaseM")["status"], "missing")

    def test_source_precision_change_and_explicit_sensor_generation_binding(self):
        expected = {"gatewayId": self.native["gatewayId"], "source": deepcopy(self.native["source"]), "sensors": []}
        self.assertTrue(compile_existing_scene(self.snap, self.native, expected)["preparationReady"])
        self.native["source"]["worldId"] = 18446744073709551615
        self.assertFalse(compile_existing_scene(self.snap, self.native, expected)["preparationReady"])
        self.native = profile(); expected["source"]["worldId"] = "1"
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native, expected), "profile.expectedSource")["status"], "mismatch")
        self.snap["sensors"] = [lidar_snapshot()]; self.native["sensors"] = [lidar_profile()]
        expected = {"source": self.native["source"], "sensors": [{key: self.native["sensors"][0][key] for key in ("kind", "sensorId", "parentId", "generation")} ]}
        expected["sensors"][0]["generation"] = 99
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native, expected), "profile.expectedSensors")["status"], "mismatch")

    def test_missing_and_stale_clock_never_refresh_observation(self):
        self.native["clock"]["ageMs"] = 1501
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "profile.clock.ageMs")["status"], "mismatch")
        del self.native["clock"]["frame"]
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "profile.clock.frame")["status"], "missing")

    def test_traffic_obstacles_routes_and_events_require_empty_collections(self):
        for key in ("traffic", "obstacles", "routes", "events"):
            snap = deepcopy(self.snap); snap[key] = [{"id": "unsupported"}]
            report = compile_existing_scene(snap, self.native)
            self.assertEqual(self.check(report, key)["status"], "unsupported")

    def test_unknown_fields_and_nonfinite_inputs_are_rejected_with_json_safe_evidence(self):
        self.snap["egoVehicle"]["waypoints"] = []
        report = compile_existing_scene(self.snap, self.native)
        self.assertEqual(self.check(report, "egoVehicle.waypoints")["status"], "unsupported")
        self.snap["egoVehicle"]["pose"]["x"] = float("nan")
        report = compile_existing_scene(self.snap, self.native)
        self.assertFalse(report["preparationReady"]); self.assertIsNone(report["snapshotHash"])
        json.dumps(report, allow_nan=False)

    def test_mount_parent_fov_noise_and_calibration_are_not_silently_ignored(self):
        self.snap["sensors"] = [lidar_snapshot()]; self.native["sensors"] = [lidar_profile()]
        for update, expected_field in [
            ({"mountEntityId": "scene"}, "mountEntityId"),
            ({"noiseSigma": .5}, "noiseSigma"),
            ({"calibration": {"timeOffsetMs": 1}}, "calibration.timeOffsetMs"),
            ({"rotation": {"roll": 1, "pitch": 0, "yaw": -30}}, "rotation.roll"),
            ({"frequencyHz": 20}, "frequencyHz"),
        ]:
            snap = deepcopy(self.snap); snap["sensors"][0].update(update)
            report = compile_existing_scene(snap, self.native)
            self.assertNotEqual(self.check(report, "sensors[0]." + expected_field)["status"], "matched")
        self.native["sensors"][0]["parentId"] = 35
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "sensors[0].source")["status"], "missing")

    def test_duplicate_sensor_kinds_extra_native_sources_and_ultrasound_are_blocked(self):
        self.snap["sensors"] = [lidar_snapshot(), lidar_snapshot()]; self.native["sensors"] = [lidar_profile()]
        self.assertFalse(compile_existing_scene(self.snap, self.native)["preparationReady"])
        self.snap["sensors"] = []
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "sensors.kinds")["status"], "mismatch")
        self.snap["sensors"] = [{**lidar_snapshot(), "type": "ultrasonic"}]
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "sensors[0].type")["status"], "unsupported")

    def test_weather_friction_and_snow_missing_or_unsupported_cannot_pass(self):
        del self.native["environment"]["roadFriction"]
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "environment.roadFriction")["status"], "missing")
        self.snap["environment"]["snow"] = .5
        self.assertEqual(self.check(compile_existing_scene(self.snap, self.native), "environment.snow")["status"], "unsupported")

    def test_schema_wrong_types_missing_coordinates_or_unsupported_behavior_are_blocked(self):
        for mutate in (
            lambda snap: snap.update(schemaVersion="2.0"),
            lambda snap: snap.update(map={"mapId": []}),
            lambda snap: snap["egoVehicle"].update(behavior="cruise"),
            lambda snap: snap["egoVehicle"].update(speedMps=True),
            lambda snap: snap.pop("coordinateSystem"),
        ):
            value = deepcopy(self.snap); mutate(value)
            self.assertFalse(compile_existing_scene(value, self.native)["preparationReady"])

    def test_module_has_no_runtime_carla_or_wall_clock_dependency(self):
        import backend.application.runtime.scene_preparation as module
        source = inspect.getsource(module)
        self.assertNotIn("import carla", source)
        self.assertNotIn("import bootstrap", source)
        self.assertNotIn("time.time(", source)
        self.assertNotIn("world.tick(", source)


if __name__ == "__main__":
    unittest.main()
