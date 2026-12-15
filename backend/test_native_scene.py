"""Native capture/compiler/provider chain, entirely isolated getter fixtures."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import inspect
import json
from types import SimpleNamespace as NS
import unittest

from backend.application.runtime.native_scene import (
    NATIVE_SCHEMA, NativeSceneError, capture_native_scene, compile_native_scene,
    validate_native_snapshot, _hash,
)
from backend.application.runtime.scene_preparation import compile_existing_scene
from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from backend.application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied
from backend.application.runtime.mutation_gate import MutationGate
from backend.test_carla_runtime_provider import World, Ego


class NativeSceneTests(unittest.TestCase):
    def setUp(self):
        self.world, self.ego = World(), Ego()
        self.world.get_map = lambda: NS(name="/Game/Carla/Maps/Town10HD_Opt")
        camera = NS(id=35, parent=self.ego, type_id="sensor.camera.rgb",
                    attributes={"sensor_tick": "0.0666667", "image_size_x": "2560", "image_size_y": "1440", "fov": "90"})
        lidar = NS(id=36, parent=self.ego, type_id="sensor.lidar.ray_cast",
                   attributes={"sensor_tick": "0", "rotation_frequency": "40", "channels": "128", "points_per_second": "1200000"})
        self.runtime = {"world": self.world, "ego": self.ego, "sensors": {"camera": camera, "lidar": lidar}}
        self.session = {"gatewayId": "10e371eb-f09d-4385-9498-fdc743220f52", "connected": True,
            "source": {"worldId": str(self.world.id), "egoId": self.ego.id, "cameraId": camera.id},
            "sensors": [{"kind": "camera", "sensorId": 35, "parentId": 34, "generation": 2},
                        {"kind": "lidar", "sensorId": 36, "parentId": 34, "generation": 3},
                        {"kind": "ultrasonic", "sensorId": None, "parentId": 34, "generation": 4}],
            "clock": {"frame": self.world.frame, "simulationTime": self.world.sim, "ageMs": 10.},
            "capabilities": {"runLifecycle": True, "pause": True, "synchronousStep": True}}
        self.ticket = None
        self.gate = MutationGate(lambda: {key: self.session[key] for key in ("gatewayId", "source", "sensors")})
        self.provider = self.make_provider()
        self.scene_id = "c60b4c58-177f-4bb1-a8eb-33d7f3cd90bb"
        self.algorithm = {"id": "offline-algorithm", "version": 1, "params": {}}
    def make_provider(self, **kwargs):
        return CarlaRuntimeProvider(lambda: self.runtime, lambda: deepcopy(self.session), self.gate, lambda: self.ticket,
                                    control_factory=lambda **values: NS(**values), **kwargs)
    def identity(self):
        return {key: deepcopy(self.session[key]) for key in ("gatewayId", "source", "sensors")}
    def captured(self):
        return self.provider.capture_scene(self.scene_id, "Existing native world")
    def bound(self, snapshot):
        return {"runRecordId": "native-platform-record", "runId": "native-run", "scenarioVersionId": "native-v1",
                "sceneSnapshotHash": _hash(snapshot), "algorithmVersionId": "native-pid@v1",
                "algorithmSnapshotHash": _hash(self.algorithm), **self.identity()}
    def initialize(self, snapshot):
        self.ticket = self.gate.claim("native-platform-record")
        self.binding = self.bound(snapshot)
        payload = {"mode": "bind-existing", "snapshot": snapshot, "snapshotHash": self.binding["sceneSnapshotHash"],
                   "algorithmSnapshot": self.algorithm, "controlPolicy": "external-step"}
        return self.provider.execute(binding=self.binding, action="initialize", payload=payload, guard=lambda: None)
    def action(self, name, payload=None):
        return self.provider.execute(binding=self.binding, action=name, payload=payload or {}, guard=lambda: None)
    def test_same_map_name_different_content_rejected_before_mutation(self):
        source = "<OpenDRIVE><!--弯道--></OpenDRIVE>"
        self.world.get_map = lambda: NS(name="Town", to_opendrive=lambda: source)
        snapshot = self.captured()["snapshot"]
        self.assertEqual(snapshot["map"]["opendriveSha256"], hashlib.sha256(source.encode()).hexdigest())
        source = "<OpenDRIVE/>"
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.initialize(snapshot)
        self.assertEqual(caught.exception.code, "scene_preparation_failed")
        self.assertEqual(self.world.applied, [])
        self.assertEqual(self.world.ticks, 0)

    def test_declared_native_map_content_must_be_available(self):
        self.world.get_map = lambda: NS(name="Town", to_opendrive=lambda: "")
        with self.assertRaises(ExecutionError) as caught:
            self.provider.collect_profile(self.identity())
        self.assertEqual(caught.exception.code, "native_map_unavailable")
        self.assertEqual(self.world.applied, [])

    def test_capture_has_exact_native_identity_attributes_and_no_writes_or_defaults(self):
        before = deepcopy(self.session)
        captured = self.captured()
        snapshot = captured["snapshot"]
        self.assertEqual(snapshot["schemaVersion"], NATIVE_SCHEMA)
        self.assertEqual(snapshot["map"], {"nativeName": "/Game/Carla/Maps/Town10HD_Opt"})
        self.assertEqual(snapshot["ego"]["physics"], {"nativeModel": "carla-native", "massKg": 1500.})
        self.assertEqual(snapshot["ego"]["initialStatePolicy"], "preserve-existing")
        self.assertNotIn("roadFriction", snapshot["nativeWeather"])
        self.assertNotIn("weather", snapshot["nativeWeather"])
        self.assertEqual(snapshot["nativeSensors"][1]["attributes"]["sensor_tick"], "0")
        self.assertEqual(snapshot["nativeSensors"][1]["attributes"]["rotation_frequency"], "40")
        self.assertEqual(snapshot["auxiliarySources"][0]["model"], "ray-proximity")
        self.assertEqual(snapshot["auxiliarySources"][0]["policy"], "observe-only")
        self.assertEqual(validate_native_snapshot(snapshot), [])
        self.assertEqual(len(captured["profileHash"]), 64)
        self.assertEqual(self.world.applied, []); self.assertEqual(self.world.ticks, 0)
        self.assertEqual(self.ego.controls, []); self.assertIsNone(self.ticket)
        self.assertEqual(self.session, before)
    def test_sensor_type_and_wire_numeric_bounds_match_business_validator(self):
        captured = self.captured()["snapshot"]
        captured["nativeSensors"][0]["typeId"] = "sensor.other.radar"
        self.assertTrue(any(row["field"].endswith("typeId") for row in validate_native_snapshot(captured)))
        captured = self.captured()["snapshot"]
        captured["nativeWeather"]["cloudiness"] = 2**54
        self.assertTrue(any(row["field"] == "nativeWeather" for row in validate_native_snapshot(captured)))
    def test_getter_capture_compiles_and_initializes_steps_stops_restores_existing_world(self):
        snapshot = self.captured()["snapshot"]
        profile = self.provider.collect_profile(self.identity())
        original = deepcopy((snapshot, profile))
        prepared = compile_existing_scene(snapshot, profile, self.identity())
        self.assertTrue(prepared["preparationReady"], prepared)
        self.assertEqual(prepared["operations"], [])
        self.assertEqual((snapshot, profile), original)
        result = self.initialize(snapshot)
        self.assertEqual(result["state"], "READY"); self.assertTrue(result["preparation"]["preparationReady"])
        self.assertEqual(self.world.ticks, 0)
        self.action("start")
        self.action("advance", {"control": {"throttle": .15, "steer": 0., "brake": 0.}})
        self.action("pause"); self.action("step"); self.action("resume"); self.action("stop")
        self.assertEqual(self.world.ticks, 2)
        self.assertFalse(self.world.settings.synchronous_mode)
        self.assertFalse(self.provider.has_active_settings)
    def test_current_pose_is_observation_and_never_an_inferred_spawn_constraint(self):
        snapshot = self.captured()["snapshot"]
        profile = self.provider.collect_profile(self.identity())
        profile["ego"]["pose"]["x"] += 20
        profile["ego"]["speedMps"] = 3.
        prepared = compile_native_scene(snapshot, profile, self.identity())
        self.assertTrue(prepared["preparationReady"], prepared)
        # The ActorSnapshot fixture reports velocity (6, 8, 0) m/s.
        self.assertEqual(snapshot["captureEvidence"]["speedMps"], 10.)
        self.assertEqual(self.world.applied, [])
    def test_map_model_mass_weather_attributes_or_source_changes_block_before_write(self):
        snapshot = self.captured()["snapshot"]
        base = self.provider.collect_profile(self.identity())
        changes = [("mapId", lambda p: p.update(mapId="/Game/Carla/Maps/Town05")),
                   ("ego.typeId", lambda p: p["ego"].update(typeId="vehicle.other.car")),
                   ("ego.physics.massKg", lambda p: p["ego"]["physics"].update(massKg=1600.)),
                   ("nativeWeather.precipitation", lambda p: p["environment"].update(precipitation=2.)),
                   ("nativeSensors[0].attributes", lambda p: p["sensors"][0]["attributes"].update(image_size_x="1280")),
                   ("identity", lambda p: p["source"].update(egoId=999))]
        for label, mutate in changes:
            with self.subTest(label=label):
                profile = deepcopy(base); mutate(profile)
                self.assertFalse(compile_native_scene(snapshot, profile, self.identity())["preparationReady"])
        self.runtime["sensors"]["camera"].attributes["image_size_x"] = "1280"
        with self.assertRaises(ExecutionNotApplied): self.initialize(snapshot)
        self.assertEqual(self.world.applied, []); self.assertEqual(self.world.ticks, 0)
    def test_missing_unknown_nonfinite_and_false_noise_or_weather_semantics_rejected(self):
        snapshot = self.captured()["snapshot"]
        for change in (lambda s: s.update(unknown=True), lambda s: s["ego"]["physics"].update(massKg=True),
                       lambda s: s["nativeWeather"].update(roadFriction=.8),
                       lambda s: s["nativeSensors"][0].update(noiseSigma=0.),
                       lambda s: s["captureEvidence"]["clock"].update(ageMs=float("nan")),
                       lambda s: s["identity"]["sensors"].pop()):
            malformed = deepcopy(snapshot); change(malformed)
            self.assertTrue(validate_native_snapshot(malformed))
            json.dumps(compile_native_scene(malformed, {}), allow_nan=False)
        self.world.get_weather = lambda: NS(precipitation=1.)
        with self.assertRaises(ExecutionNotApplied): self.captured()
        self.assertEqual(self.world.applied, [])
    def test_unknown_auxiliary_missing_native_actor_and_false_sensor_types_rejected(self):
        self.session["sensors"][-1]["kind"] = "invented"
        with self.assertRaises(Exception): self.captured()
        self.session["sensors"][-1]["kind"] = "ultrasonic"
        self.runtime["sensors"]["camera"].type_id = None
        with self.assertRaises(ExecutionNotApplied): self.captured()
        self.assertEqual(self.world.applied, [])
    def test_age_is_measured_no_old_frame_refresh_and_attributes_hash_is_enforced(self):
        snapshot = self.captured()["snapshot"]
        snapshot["nativeSensors"][0]["attributes"]["image_size_y"] = "100"
        self.assertTrue(validate_native_snapshot(snapshot))
        self.session["clock"]["ageMs"] = 1501
        with self.assertRaises(ExecutionNotApplied): self.captured()
        self.session["clock"]["ageMs"] = None
        with self.assertRaises(ExecutionNotApplied): self.captured()
        self.assertEqual(self.world.applied, [])
    def test_optional_native_weather_is_retained_only_when_actually_read(self):
        old = self.world.get_weather
        def weather():
            value = old(); value.dust_storm = 12.
            return value
        self.world.get_weather = weather
        snapshot = self.captured()["snapshot"]
        self.assertEqual(snapshot["nativeWeather"]["dust_storm"], 12.)
        self.assertNotIn("fog_distance", snapshot["nativeWeather"])
        profile = self.provider.collect_profile(self.identity())
        profile["environment"].pop("dust_storm")
        self.assertFalse(compile_native_scene(snapshot, profile)["preparationReady"])
    def test_readonly_native_frame_event_establishes_age_without_ticking_or_cross_clock_math(self):
        clock, waits = [10.], []
        original_map = self.world.get_map
        def wait(timeout):
            waits.append(timeout)
            clock[0] += .5
            self.world.frame += 1; self.world.sim += .05
            return self.world.get_snapshot()
        def delayed_map():
            clock[0] += .2
            return original_map()
        self.world.wait_for_tick, self.world.get_map = wait, delayed_map
        self.session["clock"] = {"frame": 1, "simulationTime": 1., "ageMs": 90000.}
        self.provider = self.make_provider(monotonic=lambda: clock[0], wall_clock=lambda: 100000 + clock[0])
        profile = self.provider.collect_profile(self.identity())
        self.assertEqual(waits, [1.])
        self.assertEqual(profile["clockFreshness"], "native-frame-arrival")
        self.assertEqual(profile["clock"]["frame"], 101)
        self.assertAlmostEqual(profile["clock"]["ageMs"], 200.)
        self.assertEqual(profile["observedAt"], 100010.7)
        self.assertEqual(self.world.ticks, 0); self.assertEqual(self.world.applied, [])
        snapshot = capture_native_scene(profile, self.scene_id, "Frame event")
        self.assertTrue(compile_native_scene(snapshot, profile, self.identity())["preparationReady"])
    def test_readonly_wait_failure_same_frame_sync_or_collection_budget_never_writes(self):
        self.world.wait_for_tick = lambda timeout: self.world.get_snapshot()
        with self.assertRaises(ExecutionError) as error: self.captured()
        self.assertEqual(error.exception.code, "native_frame_not_advanced")
        self.world.wait_for_tick = lambda timeout: None
        with self.assertRaises(ExecutionError): self.captured()
        self.world.settings.synchronous_mode = True
        waited = []
        self.world.wait_for_tick = lambda timeout: waited.append(timeout)
        with self.assertRaises(ExecutionError) as error: self.captured()
        self.assertEqual(error.exception.code, "synchronous_capture_blocked")
        self.assertEqual(waited, [])
        self.world.settings.synchronous_mode = False
        clock = [10.]
        original_map = self.world.get_map
        def wait(timeout):
            clock[0] += .8
            self.world.frame += 1; self.world.sim += .05
            return self.world.get_snapshot()
        def too_slow_map():
            clock[0] += 1.3
            return original_map()
        self.world.wait_for_tick, self.world.get_map = wait, too_slow_map
        self.provider = self.make_provider(monotonic=lambda: clock[0])
        with self.assertRaises(ExecutionError) as error: self.captured()
        self.assertEqual(error.exception.code, "native_collection_timeout")
        self.assertEqual(self.world.ticks, 0); self.assertEqual(self.world.applied, [])
    def test_native_capture_pure_module_never_uses_engine_or_clock_or_mutates_inputs(self):
        import backend.application.runtime.native_scene as module
        source = inspect.getsource(module)
        for forbidden in ("import carla", "import time", "import bootstrap", ".spawn_actor(", ".load_world(", ".tick("):
            self.assertNotIn(forbidden, source)
        profile = self.provider.collect_profile(self.identity())
        before = deepcopy(profile)
        capture_native_scene(profile, self.scene_id, "Native scene")
        self.assertEqual(profile, before)
        for bad in (None, {}, {"sensors": ["bad"]}):
            with self.assertRaises(NativeSceneError): capture_native_scene(bad, self.scene_id, "Bad")
    def test_registered_baseline_requires_actual_factory_before_native_write(self):
        snapshot = self.captured()["snapshot"]
        self.algorithm["params"]["runtime"] = "carla-pid-baseline/v1"
        with self.assertRaises(ExecutionNotApplied) as error: self.initialize(snapshot)
        self.assertEqual(error.exception.code, "unsupported_algorithm")
        self.assertEqual(self.world.applied, [])
    def test_bound_baseline_calculates_then_actual_native_control_tick_and_evidence(self):
        snapshot = self.captured()["snapshot"]
        self.algorithm["params"]["runtime"] = "carla-pid-baseline/v1"
        parent = self
        class Baseline:
            def step(self):
                self.before_controls = len(parent.ego.controls)
                return {"control": {"throttle": .2, "steer": -.1, "brake": 0.},
                        "observation": {"frame": parent.world.frame, "simulationTime": parent.world.sim},
                        "timing": {"computeMs": .2}}
        baseline = Baseline()
        self.provider = self.make_provider(baseline_factory=lambda world, ego, algorithm: baseline)
        self.initialize(snapshot); self.action("start")
        self.assertEqual(self.world.ticks, 0)
        result = self.action("advance")
        self.assertEqual(baseline.before_controls, 0)
        self.assertEqual(result["algorithmStep"]["observation"]["frame"], 100)
        self.assertEqual(result["frame"], 101)
        self.assertEqual(vars(self.ego.controls[-1]), result["algorithmStep"]["control"])
        self.assertEqual(self.world.ticks, 1)
        with self.assertRaises(ExecutionNotApplied): self.action("advance", {"control": {"throttle": .5, "steer": 0., "brake": 0.}})
        self.assertEqual(self.world.ticks, 1)
        self.action("stop"); self.assertIsNone(self.provider._baseline)
    def test_invalid_baseline_control_frame_or_nonfinite_evidence_has_no_world_write(self):
        snapshot = self.captured()["snapshot"]
        self.algorithm["params"]["runtime"] = "carla-pid-baseline/v1"
        step = {"control": {"throttle": .1, "steer": 0., "brake": 0.},
                "observation": {"frame": 100, "simulationTime": 500.}, "timing": {"computeMs": .1}}
        self.provider = self.make_provider(baseline_factory=lambda *args: NS(step=lambda: deepcopy(step)))
        self.initialize(snapshot); self.action("start")
        for bad in (lambda s: s["control"].update(throttle=True), lambda s: s["observation"].update(frame=99),
                    lambda s: s["timing"].update(computeMs=float("nan"))):
            original = deepcopy(step); bad(step)
            with self.assertRaises(ExecutionNotApplied): self.action("advance")
            step.clear(); step.update(original)
        self.assertEqual(self.world.ticks, 0); self.assertEqual(self.ego.controls, [])


if __name__ == "__main__":
    unittest.main()
