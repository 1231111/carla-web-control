"""Native provider isolation: fake existing world/Actors, no CARLA or server."""
from __future__ import annotations

import asyncio
from copy import copy, deepcopy
from dataclasses import dataclass
import inspect
from types import SimpleNamespace as NS
import unittest

from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider, FULL_BRAKE
from backend.application.runtime.collision_evidence import CollisionEvidence
from backend.application.runtime.execution_kernel import ExecutionError, ExecutionKernel, ExecutionNotApplied
from backend.application.runtime.mutation_gate import MutationGate
from backend.test_scene_preparation import snapshot, profile, lidar_profile, lidar_snapshot


@dataclass
class Settings:
    synchronous_mode: bool = False
    fixed_delta_seconds: float | None = None
    no_rendering_mode: bool = False
    substepping: bool = True


class Ego:
    id, type_id = 34, "vehicle.tesla.model3"
    attributes = {"color": "17,37,103"}
    def __init__(self):
        self.controls, self.fail_control = [], False
        self.mass = 1500.
    def apply_control(self, value):
        self.controls.append(value)
        if self.fail_control:
            raise RuntimeError("Native control outcome is unknown")
    def get_physics_control(self):
        return NS(mass=self.mass)
    def apply_physics_control(self, value):
        self.mass = value.mass


class World:
    id = 18446744073709551615
    def __init__(self):
        self.settings, self.applied, self.frame, self.sim = Settings(), [], 100, 500.
        self.ticks, self.fail_apply, self.fail_tick, self.bad_tick, self.restore_bad = 0, False, False, False, False
        self.snapshot_reads = []
    def get_settings(self):
        result = copy(self.settings)
        if self.restore_bad and self.applied and not self.settings.synchronous_mode:
            result.no_rendering_mode = not result.no_rendering_mode
        return result
    def apply_settings(self, settings):
        self.applied.append(copy(settings)); self.settings = copy(settings)
        if self.fail_apply:
            raise RuntimeError("Native settings outcome is unknown")
        return self.frame
    def get_snapshot(self):
        self.snapshot_reads.append(self.frame)
        transform = NS(location=NS(x=10., y=20., z=1.), rotation=NS(yaw=90., pitch=0., roll=0.))
        actor = NS(id=34, get_transform=lambda: transform, get_velocity=lambda: NS(x=6., y=8., z=0.),
            get_acceleration=lambda: NS(x=-1., y=.5, z=0.), get_angular_velocity=lambda: NS(x=0., y=0., z=4.))
        return NS(frame=self.frame, timestamp=NS(elapsed_seconds=self.sim), find=lambda actor_id: actor if actor_id == 34 else None)
    def get_map(self):
        return NS(name="/Game/Carla/Maps/Town03")
    def get_weather(self):
        return NS(precipitation=30., fog_density=20., sun_altitude_angle=60., sun_azimuth_angle=0., wetness=0., cloudiness=0., wind_intensity=0.)
    def tick(self):
        self.ticks += 1
        if self.fail_tick:
            raise RuntimeError("Native tick outcome is unknown")
        self.frame += 2 if self.bad_tick else 1
        self.sim += .05
        return self.frame


class ProviderTests(unittest.TestCase):
    def setUp(self):
        import hashlib, json
        self.snap, self.native, self.algorithm = snapshot(), profile(), {"id": "algorithm", "version": 2, "params": {"gain": 1}}
        digest = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        self.world, self.ego = World(), Ego()
        self.data = {"gatewayId": self.native["gatewayId"], "connected": True, "source": deepcopy(self.native["source"]), "sensors": [],
            "clock": deepcopy(self.native["clock"]), "capabilities": {"runLifecycle": True, "pause": True, "synchronousStep": True}}
        self.binding = {"runRecordId": "platform-record", "runId": "platform-run", "scenarioVersionId": "version-1", "sceneSnapshotHash": digest(self.snap),
            "algorithmVersionId": "algorithm@v2", "algorithmSnapshotHash": digest(self.algorithm), "gatewayId": self.native["gatewayId"], "source": deepcopy(self.native["source"]), "sensors": []}
        self.payload = {"mode": "bind-existing", "snapshot": self.snap, "snapshotHash": self.binding["sceneSnapshotHash"], "algorithmSnapshot": self.algorithm, "controlPolicy": "external-step"}
        self.runtime = {"world": self.world, "ego": self.ego, "sensors": {}}
        self.gate = MutationGate(lambda: {key: self.data[key] for key in ("gatewayId", "source", "sensors")})
        self.ticket = self.gate.claim("platform-run")
        self.guards = 0
        self.provider = self.make_provider()
    def make_provider(self, **changes):
        values = {"control_factory": lambda **values: NS(**values), "read_profile": lambda: deepcopy(self.native)}
        values.update(changes)
        return CarlaRuntimeProvider(lambda: self.runtime, lambda: deepcopy(self.data), self.gate, lambda: self.ticket, **values)
    def guard(self):
        self.guards += 1
    def run_action(self, action, payload=None):
        return self.provider.execute(binding=deepcopy(self.binding), action=action, payload=self.payload if action == "initialize" and payload is None else payload or {}, guard=self.guard)

    def setup_collision_evidence(self, *, sensor=True, **changes):
        collector = CollisionEvidence()
        native_sensor = (NS(id=45, parent=self.ego, is_alive=True, is_listening=lambda: True,
                            type_id="sensor.other.collision") if sensor else None)
        self.runtime["collisionSensor"] = native_sensor
        source = (id(self.world), id(self.ego), id(native_sensor), self.world.id, self.ego.id, object())
        self.provider = self.make_provider(collision_evidence=collector, read_collision_source=lambda: source, **changes)
        self.run_action("initialize")
        start = self.run_action("start")
        self.assertEqual(start.get("collisionSensorId"), 45 if sensor else None)
        return collector, source

    def collision_event(self, *, frame=None, sim=None, other=61):
        return NS(frame=self.world.frame if frame is None else frame, actor=self.ego,
                  timestamp=self.world.sim if sim is None else sim,
                  other_actor=NS(id=other, type_id="vehicle.audi.a2"),
                  normal_impulse=NS(x=2.5, y=-.25, z=0.))

    def test_collision_during_tick_preserves_known_outcome_and_can_stop(self):
        collector, source = self.setup_collision_evidence()
        original = self.world.tick
        def tick():
            frame = original()
            self.assertTrue(collector.observe(self.collision_event(), source))
            self.assertTrue(collector.observe(self.collision_event(), source))
            return frame
        self.world.tick = tick
        original_control = {"throttle": .4, "steer": 0., "brake": 0.}
        result = self.run_action("advance", {"control": original_control})
        self.assertTrue(result["collisionStopRequired"])
        self.assertEqual(result["recordedFrame"]["control"], {"source": "external", **original_control})
        self.assertEqual(vars(self.ego.controls[-1]), FULL_BRAKE)
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance")
        self.assertEqual(caught.exception.code, "native_collision_stop_required")
        result = self.run_action("stop")
        evidence = result["collisionEvidence"]
        self.assertEqual((evidence["runId"], evidence["recordId"], evidence["gatewayId"], evidence["worldId"],
                          evidence["egoId"], evidence["sensorId"]),
                         (self.binding["runId"], self.binding["runRecordId"], self.binding["gatewayId"],
                          self.binding["source"]["worldId"], 34, 45))
        self.assertEqual((evidence["startFrame"], evidence["endFrame"], evidence["droppedCount"]), (100, 101, 0))
        self.assertEqual(evidence["events"], [{"frame": 101, "simulationTime": 500.05, "otherActorId": 61,
            "otherActorType": "vehicle.audi.a2", "normalImpulse": {"x": 2.5, "y": -.25, "z": 0.}}])
        self.assertEqual(vars(self.ego.controls[-1]), FULL_BRAKE)
        self.assertEqual(self.world.ticks, 1)
        self.assertFalse(self.world.settings.synchronous_mode)
        self.assertFalse(self.gate.snapshot()["safetyLatched"])
        self.assertTrue(collector.observe(self.collision_event(), source))
        self.assertFalse(collector.observe(self.collision_event(frame=102), source))

    def test_late_owned_collision_before_tick_compensates_pushed_control(self):
        collector, source = self.setup_collision_evidence()
        self.run_action("advance")
        original = self.ego.apply_control
        def apply_control(value):
            original(value)
            if value.throttle > 0.:
                self.assertTrue(collector.observe(self.collision_event(), source))
        self.ego.apply_control = apply_control
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance", {"control": {"throttle": .8, "steer": 0., "brake": 0.}})
        self.assertEqual(caught.exception.code, "native_collision_stop_required")
        self.assertEqual(self.world.ticks, 1)
        self.assertEqual(vars(self.ego.controls[-1]), FULL_BRAKE)
        self.assertEqual(self.run_action("stop")["collisionEvidence"]["endFrame"], 101)

    def test_late_collision_after_algorithm_wait_blocks_control(self):
        import hashlib, json
        self.algorithm["params"]["runtime"] = "carla-pid-baseline/v1"
        self.binding["algorithmSnapshotHash"] = hashlib.sha256(
            json.dumps(self.algorithm, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        def step():
            if self.world.frame == 101:
                self.assertTrue(collector.observe(self.collision_event(), source))
            return {"control": {"throttle": .8, "steer": 0., "brake": 0.},
                    "observation": {"frame": self.world.frame, "simulationTime": self.world.sim}, "timing": {}}
        collector, source = self.setup_collision_evidence(baseline_factory=lambda *_: NS(step=step))
        self.run_action("advance")
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance")
        self.assertEqual(caught.exception.code, "native_collision_stop_required")
        self.assertEqual(len(self.ego.controls), 1)
        self.assertEqual(self.run_action("stop")["collisionEvidence"]["events"][0]["frame"], 101)

    def test_collision_silence_is_sparse_and_missing_sensor_has_no_attachment_evidence(self):
        collector, source = self.setup_collision_evidence()
        self.assertFalse(collector.observe(self.collision_event(frame=99), source))
        self.assertFalse(collector.observe(self.collision_event(frame=101), source))
        self.run_action("advance")
        self.assertFalse(collector.observe(self.collision_event(), (*source[:-1], object())))
        evidence = self.run_action("stop")["collisionEvidence"]
        self.assertEqual((evidence["endFrame"], evidence["events"], evidence["droppedCount"]), (101, [], 0))
        self.setup_collision_evidence(sensor=False)
        self.assertNotIn("collisionEvidence", self.run_action("stop"))

    def test_collision_evidence_capacity_orders_accepted_events_and_counts_overflow(self):
        collector, source = self.setup_collision_evidence()
        self.run_action("advance")
        for other_id in range(300, 170, -1):
            self.assertTrue(collector.observe(self.collision_event(other=other_id), source))
        evidence = self.run_action("stop")["collisionEvidence"]
        self.assertEqual([event["otherActorId"] for event in evidence["events"]], list(range(173, 301)))
        self.assertEqual(evidence["droppedCount"], 2)

    def test_sensor_algorithm_rejects_native_listener_reporting_false(self):
        self.bind_sensor_algorithm()
        actor = self.runtime["sensors"]["lidar"]
        actor.is_listening = lambda: False
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.provider._check_algorithm_sensors(NS(kinds=("lidar",)), self.runtime, self.binding)
        self.assertEqual(caught.exception.code, "sensor_algorithm_source_unavailable")

    def test_explicit_initialize_matches_profile_and_saves_only_native_settings(self):
        before = copy(self.world.settings)
        result = self.run_action("initialize")
        self.assertEqual(result["state"], "READY"); self.assertTrue(result["preparation"]["preparationReady"])
        self.assertTrue(self.provider.has_active_settings)
        self.assertEqual(self.world.settings, Settings(True, .05, False, True))
        self.assertEqual(self.provider._saved_settings, before)
        self.assertEqual(self.world.ticks, 0); self.assertEqual(self.ego.controls, [])
        self.assertFalse(self.provider.capabilities()["algorithmExecution"])
    def test_native_settings_factory_copies_unpicklable_settings_without_touching_source(self):
        class NativeSettings:
            def __init__(self):
                self.synchronous_mode, self.fixed_delta_seconds = False, None
                self.no_rendering_mode, self.substepping = False, True
                self.spectator_as_ego, self.actor_active_distance = True, 2000.
            def __copy__(self):
                raise RuntimeError("Boost.Python settings cannot be pickled")
        original = NativeSettings()
        self.provider = self.make_provider(settings_factory=NativeSettings)
        replica = self.provider._copy_settings(original)
        self.assertIsNot(replica, original)
        replica.synchronous_mode = True; replica.fixed_delta_seconds = .05
        self.assertFalse(original.synchronous_mode)
        self.assertIsNone(original.fixed_delta_seconds)
        self.assertEqual(replica.actor_active_distance, 2000.)
        self.assertEqual(self.world.applied, [])
    def test_initialize_requires_hashes_exact_payload_and_external_step_policy(self):
        for change in ({"snapshotHash": "0" * 64}, {"controlPolicy": "background-loop"}, {"extra": True}, {"algorithmSnapshot": {"modified": True}}, {"mode": "create-new"}):
            payload = {**self.payload, **change}
            with self.assertRaises(ExecutionNotApplied): self.run_action("initialize", payload)
            self.assertEqual(self.world.applied, []); self.assertFalse(self.provider.has_active_settings)
        payload = deepcopy(self.payload); payload.pop("snapshotHash")
        with self.assertRaises(ExecutionNotApplied): self.run_action("initialize", payload)
    def test_profile_mismatch_rejects_before_any_write_with_preparation_report(self):
        self.native["ego"]["pose"]["x"] += 1
        with self.assertRaises(ExecutionNotApplied) as caught: self.run_action("initialize")
        self.assertEqual(caught.exception.code, "scene_preparation_failed")
        self.assertFalse(caught.exception.preparation["preparationReady"])
        self.assertEqual(self.world.applied, [])
    def test_foreign_sync_owner_refused_without_attempting_restore_or_tick(self):
        self.world.settings.synchronous_mode = True
        with self.assertRaises(ExecutionNotApplied) as caught: self.run_action("initialize")
        self.assertEqual(caught.exception.code, "foreign_synchronous_owner")
        self.assertEqual(self.world.applied, []); self.assertEqual(self.world.ticks, 0)
    def test_default_profile_collection_keeps_missing_semantics_missing(self):
        self.provider = self.make_provider(read_profile=None)
        native = self.provider.collect_profile(self.binding)
        self.assertEqual(native["ego"]["physics"], {"massKg": 1500., "nativeModel": "carla-native"})
        self.assertNotIn("weather", native["environment"]); self.assertNotIn("roadFriction", native["environment"])
        with self.assertRaises(ExecutionNotApplied) as caught: self.run_action("initialize")
        self.assertEqual(caught.exception.code, "scene_preparation_failed")
        self.assertEqual(self.world.applied, [])
    def test_profile_age_includes_map_read_and_observed_timestamp_is_collection_completion(self):
        clock = [10.]
        original = self.world.get_map
        def delayed_map():
            clock[0] += .4
            return original()
        self.world.get_map = delayed_map
        self.provider = self.make_provider(read_profile=None, monotonic=lambda: clock[0], wall_clock=lambda: 1000 + clock[0])
        native = self.provider.collect_profile(self.binding)
        self.assertAlmostEqual(native["clock"]["ageMs"], 410.)
        self.assertAlmostEqual(native["observedAt"], 1010.4)
    def test_native_getter_does_not_renew_missing_or_different_frame_age(self):
        self.provider = self.make_provider(read_profile=None)
        for clock in ({"frame": 100, "simulationTime": 500., "ageMs": None},
                      {"frame": 99, "simulationTime": 499.95, "ageMs": 0.},
                      {"frame": 100, "simulationTime": 500., "ageMs": -1.}):
            self.data["clock"] = clock
            native = self.provider.collect_profile(self.binding)
            self.assertIsNone(native["clock"]["ageMs"])
            self.assertEqual(self.world.applied, [])
    def test_receipt_size_is_checked_before_native_setting_write(self):
        import hashlib, json
        self.snap["metadata"]["description"] = "large-evidence-" * 5000
        self.binding["sceneSnapshotHash"] = hashlib.sha256(json.dumps(self.snap, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.payload["snapshotHash"] = self.binding["sceneSnapshotHash"]
        with self.assertRaises(ExecutionNotApplied) as caught: self.run_action("initialize")
        self.assertEqual(caught.exception.code, "preparation_result_too_large")
        self.assertEqual(self.world.applied, []); self.assertFalse(self.provider.has_active_settings)
    def test_external_step_lifecycle_never_ticks_implicitly(self):
        self.run_action("initialize")
        for action, state in (("start", "RUNNING"), ("pause", "PAUSED"), ("resume", "RUNNING")):
            self.assertEqual(self.run_action(action)["state"], state)
        self.assertEqual(self.world.ticks, 0)
        self.assertEqual(self.run_action("advance", {"control": {"throttle": .2, "steer": -.1, "brake": 0.}})["frame"], 101)
        self.assertEqual(self.world.ticks, 1); self.assertAlmostEqual(self.world.sim, 500.05)
        self.run_action("pause"); self.assertEqual(self.run_action("step")["state"], "PAUSED")
        self.assertEqual(self.world.ticks, 2)

    def bind_sensor_algorithm(self):
        from hashlib import sha256
        import json
        self.gate.release(self.ticket)
        self.algorithm["params"] = {"runtime": "carla-sensor-rest/v1"}
        sensor = lidar_profile()
        sensor["attributes"]["sensor_tick"] = "0.05"
        scene_sensor = lidar_snapshot()
        scene_sensor["frequencyHz"] = 20.
        self.snap["sensors"], self.native["sensors"] = [scene_sensor], [sensor]
        identity = {key: sensor[key] for key in ("kind", "sensorId", "parentId", "generation")}
        self.data["sensors"] = self.binding["sensors"] = [identity]
        self.ticket = self.gate.claim("platform-run")
        self.runtime["sensors"]["lidar"] = NS(id=36, parent=self.ego, is_listening=True,
                                               attributes=sensor["attributes"])
        for key, value in (("sceneSnapshotHash", self.snap), ("algorithmSnapshotHash", self.algorithm)):
            self.binding[key] = sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.payload["snapshotHash"] = self.binding["sceneSnapshotHash"]

    def test_sensor_algorithm_primes_once_uses_current_snapshot_and_latches_confirmed_fault(self):
        from unittest.mock import Mock, patch
        self.bind_sensor_algorithm()
        live, algorithm = Mock(), Mock(kinds=("lidar",))
        self.provider = self.make_provider(live_sensor_frames=live)
        with patch("backend.application.runtime.carla_runtime_provider.SensorAlgorithm", return_value=algorithm):
            self.run_action("initialize")
        self.assertEqual(self.world.ticks, 0)
        self.run_action("start")
        live.begin.assert_called_once_with(self.binding, 100, ("lidar",))
        self.assertEqual(self.world.ticks, 0)
        with self.assertRaisesRegex(ExecutionNotApplied, "overrides"):
            self.run_action("advance", {"control": FULL_BRAKE})
        with patch.object(self.world, "get_settings", wraps=self.world.get_settings) as settings_read:
            first = self.run_action("advance")
            settings_read.assert_called_once_with()
        algorithm.step.assert_not_called()
        self.assertEqual(first["algorithmStep"]["observation"]["sensorAlgorithm"], {"state": "priming"})
        self.assertFalse(self.provider.algorithm_stop_required)
        self.assertEqual(first["recordedFrame"]["control"], {"source": "algorithm", **FULL_BRAKE})
        algorithm.step.side_effect = lambda frame, sim, ego: {"control": FULL_BRAKE,
            "observation": {"frame": frame, "simulationTime": sim,
                "sensorAlgorithm": {"state": "safe-stop", "reason": "sensor_input_unavailable"}}, "timing": {}}
        with patch.object(self.world, "get_settings", wraps=self.world.get_settings) as settings_read:
            second = self.run_action("advance")
            self.assertEqual(settings_read.call_count, 2)
        self.assertEqual(algorithm.step.call_args.args, (101, first["simulationTime"], first["recordedFrame"]["ego"]))
        self.assertEqual(second["frame"], 102)
        self.assertEqual(second["algorithmStep"]["observation"]["sensorAlgorithm"]["state"], "safe-stop")
        self.assertTrue(self.provider.algorithm_stop_required)
        stages = second["providerTimingMs"]
        self.assertEqual(set(stages), {"admissionAndSettingsMs", "inputSnapshotMs", "algorithmMs", "preWriteChecksMs",
            "applyControlAndGuardMs", "beforeTickMs", "tickAndSnapshotMs", "resultMs", "totalMs"})
        self.assertTrue(all(value >= 0 for value in stages.values()))
        self.assertNotIn("providerTimingMs", second["recordedFrame"])
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance")
        self.assertEqual(caught.exception.code, "sensor_algorithm_safe_stop")
        self.assertEqual(self.world.ticks, 2)
        self.assertEqual(self.run_action("stop")["state"], "STOPPED")
        live.close.assert_called_once()
        self.assertFalse(self.world.settings.synchronous_mode)

    def test_sensor_transport_is_released_on_pause_paused_step_and_stop(self):
        from unittest.mock import Mock, patch
        self.bind_sensor_algorithm()
        live, algorithm = Mock(), Mock(kinds=("lidar",))
        self.provider = self.make_provider(live_sensor_frames=live)
        with patch("backend.application.runtime.carla_runtime_provider.SensorAlgorithm", return_value=algorithm):
            self.run_action("initialize")
        self.run_action("start")
        self.run_action("advance")
        algorithm.step.side_effect = lambda frame, sim, ego: {"control": FULL_BRAKE,
            "observation": {"frame": frame, "simulationTime": sim,
                "sensorAlgorithm": {"state": "applied"}}, "timing": {}}
        self.run_action("advance")
        algorithm.close.assert_not_called()
        self.run_action("pause")
        algorithm.close.assert_called_once()
        self.run_action("step")
        self.assertEqual(algorithm.close.call_count, 2)
        live.close.assert_not_called()
        self.run_action("resume")
        self.run_action("advance")
        self.run_action("stop")
        self.assertEqual(algorithm.close.call_count, 3)
        live.close.assert_called_once()

    def test_sensor_algorithm_refuses_slow_sensor_and_foreign_tick_during_inference(self):
        from unittest.mock import Mock, patch
        self.bind_sensor_algorithm()
        live, algorithm = Mock(), Mock(kinds=("lidar",))
        self.provider = self.make_provider(live_sensor_frames=live)
        attributes = self.runtime["sensors"]["lidar"].attributes
        attributes["sensor_tick"] = "0.1"
        with patch("backend.application.runtime.carla_runtime_provider.SensorAlgorithm", return_value=algorithm):
            with self.assertRaises(ExecutionNotApplied) as caught:
                self.run_action("initialize")
            self.assertEqual(caught.exception.code, "sensor_algorithm_cadence_mismatch")
            self.assertEqual(self.world.applied, [])
            attributes["sensor_tick"] = "0.05"
            self.run_action("initialize")
        self.run_action("start")
        self.run_action("advance")
        def foreign_tick(*args):
            self.world.tick()
            return None
        algorithm.step.side_effect = foreign_tick
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance")
        self.assertEqual(caught.exception.code, "foreign_tick")
        algorithm.close.assert_called_once()
        self.assertEqual(len(self.ego.controls), 1)
        self.run_action("stop")

    def test_owned_settings_change_before_or_during_sensor_inference_blocks_writes(self):
        from unittest.mock import Mock, patch
        self.bind_sensor_algorithm()
        live, algorithm = Mock(), Mock(kinds=("lidar",))
        archive = Mock()
        archive.begin.return_value = True
        archive.finish.return_value = None
        self.provider = self.make_provider(live_sensor_frames=live, raw_sensor_archive=archive)
        with patch("backend.application.runtime.carla_runtime_provider.SensorAlgorithm", return_value=algorithm):
            self.run_action("initialize")
        self.assertTrue(self.run_action("start")["rawSensorArchiveArmed"])
        self.assertEqual(self.run_action("advance")["frame"], 101)

        self.world.settings.fixed_delta_seconds = .1
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance")
        self.assertEqual(caught.exception.code, "settings_changed")
        algorithm.step.assert_not_called()
        self.world.settings.fixed_delta_seconds = .05

        def change_settings(frame, sim, ego):
            self.world.settings.fixed_delta_seconds = .1
            return {"control": {"throttle": .2, "steer": 0., "brake": 0.},
                "observation": {"frame": frame, "simulationTime": sim,
                                "sensorAlgorithm": {"state": "applied"}}, "timing": {}}

        algorithm.step.side_effect = change_settings
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.run_action("advance")
        self.assertEqual(caught.exception.code, "settings_changed")
        algorithm.step.assert_called_once()
        self.assertEqual(self.world.ticks, 1)
        self.assertEqual(len(self.ego.controls), 1)
        archive.confirm.assert_called_once_with(101, simulation_time=self.world.sim)

    def test_recorded_frame_uses_only_confirmed_native_snapshot_and_submitted_control(self):
        monotonic = iter((1., 1.025))
        self.provider = self.make_provider(monotonic=lambda: next(monotonic))
        self.assertNotIn("recordedFrame", self.run_action("initialize"))
        self.assertNotIn("recordedFrame", self.run_action("start"))
        self.world.snapshot_reads.clear()
        control = {"throttle": .2, "brake": 0., "steer": -.1}
        result = self.run_action("advance", {"control": control})
        sample = result["recordedFrame"]
        self.assertEqual(self.world.snapshot_reads, [100, 101])
        self.assertEqual(sample["schemaVersion"], "aw-hil.carla-run-frame/1")
        self.assertEqual((sample["frame"], sample["simulationTime"]), (result["frame"], result["simulationTime"]))
        self.assertAlmostEqual(sample["wallStepMs"], 25.)
        self.assertEqual(sample["ego"], {"actorId": 34, "x": 10., "y": 20., "z": 1.,
            "pitch": 0., "yaw": 90., "roll": 0., "vx": 6., "vy": 8., "vz": 0.,
            "ax": -1., "ay": .5, "az": 0., "wx": 0., "wy": 0., "wz": 4.})
        self.assertEqual(sample["control"], {"source": "external", **control})
        self.assertEqual(vars(self.ego.controls[-1]), control)
        self.assertNotIn("recordedFrame", self.run_action("stop"))

    def test_raw_archive_uses_start_and_confirmed_world_frames_only(self):
        from unittest.mock import Mock
        recorder = Mock()
        recorder.begin.return_value = True
        recorder.finish.return_value = {"status": "partial", "endFrame": 102}
        self.provider = self.make_provider(raw_sensor_archive=recorder)
        self.run_action("initialize")
        self.assertTrue(self.run_action("start")["rawSensorArchiveArmed"])
        advance = self.run_action("advance")["recordedFrame"]
        self.run_action("pause")
        step = self.run_action("step")["recordedFrame"]
        result = self.run_action("stop")
        recorder.begin.assert_called_once_with(self.binding, 100, step_seconds=.05, sensor_ticks={})
        self.assertEqual([call.args for call in recorder.confirm.call_args_list], [(101,), (102,)])
        self.assertEqual([call.kwargs for call in recorder.confirm.call_args_list],
                         [{"simulation_time": row["simulationTime"]} for row in (advance, step)])
        recorder.finish.assert_called_once_with(timeout=.75)
        self.assertEqual(result["rawSensorArchive"], {"status": "partial", "endFrame": 102})

    def test_archive_failure_never_reclassifies_confirmed_carla_stop(self):
        from unittest.mock import Mock
        recorder = Mock()
        recorder.begin.return_value = True
        recorder.confirm.side_effect = OSError("test archive unavailable")
        recorder.finish.return_value = None
        self.provider = self.make_provider(raw_sensor_archive=recorder)
        self.run_action("initialize")
        self.run_action("start")
        with self.assertLogs("backend.application.runtime.carla_runtime_provider", level="ERROR"):
            self.assertEqual(self.run_action("advance")["recordedFrame"]["frame"], 101)
        result = self.run_action("stop")
        self.assertEqual(result["state"], "STOPPED")
        self.assertEqual(result["rawSensorArchiveError"], "raw_sensor_confirm_failed")
        self.assertNotIn("rawSensorArchive", result)
        self.assertFalse(self.provider.has_active_settings)

    def test_unarmed_run_cannot_stop_an_older_archive_writer(self):
        from unittest.mock import Mock
        archive = Mock()
        archive.begin.return_value = False
        self.provider = self.make_provider(raw_sensor_archive=archive)
        self.run_action("initialize")
        self.assertFalse(self.run_action("start")["rawSensorArchiveArmed"])
        self.run_action("advance")
        result = self.run_action("stop")
        self.assertEqual(result["rawSensorArchiveError"], "raw_sensor_begin_failed")
        archive.confirm.assert_not_called()
        archive.finish.assert_not_called()

    def test_missing_or_invalid_ego_evidence_cannot_change_confirmed_tick(self):
        self.run_action("initialize")
        self.run_action("start")
        read = self.world.get_snapshot

        def missing():
            snapshot = read()
            snapshot.find = lambda _: None
            return snapshot

        def invalid():
            snapshot = read()
            actor = snapshot.find(34)
            actor.get_angular_velocity = lambda: NS(x=0., y=0., z=float("nan"))
            snapshot.find = lambda _: actor
            return snapshot

        for index, read_snapshot in enumerate((missing, invalid), start=1):
            with self.subTest(read_snapshot=read_snapshot.__name__):
                self.world.get_snapshot = read_snapshot
                sample = self.run_action("advance")["recordedFrame"]
                self.assertEqual(sample["frame"], 100 + index)
                self.assertIsNone(sample["ego"])
                self.assertIsNone(sample["control"])
        self.assertEqual(self.ego.controls, [])

    def test_algorithm_control_and_geometry_keep_separate_frames(self):
        import hashlib, json
        self.algorithm["params"]["runtime"] = "carla-pid-baseline/v1"
        self.binding["algorithmSnapshotHash"] = hashlib.sha256(
            json.dumps(self.algorithm, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        control = {"throttle": .2, "brake": .1, "steer": -.3}
        baseline = NS(step=lambda: {"control": control, "observation":
            {"frame": self.world.frame, "simulationTime": self.world.sim}, "timing": {}})
        self.provider = self.make_provider(baseline_factory=lambda *args: baseline)
        self.run_action("initialize")
        self.run_action("start")
        result = self.run_action("advance")
        self.assertEqual(result["algorithmStep"]["observation"]["frame"], 100)
        self.assertEqual(result["recordedFrame"]["frame"], 101)
        self.assertEqual(result["recordedFrame"]["control"], {"source": "algorithm", **control})
    def test_bad_or_incomplete_controls_and_payloads_do_not_write_or_tick(self):
        self.run_action("initialize"); self.run_action("start")
        for payload in ({"control": {"throttle": .2}}, {"control": {"throttle": True, "steer": 0, "brake": 0}},
                        {"control": {"throttle": .2, "steer": 2, "brake": 0}}, {"control": {"throttle": .2, "steer": 0, "brake": float("nan")}}, {"tick": True}):
            with self.assertRaises(ExecutionNotApplied): self.run_action("advance", payload)
        self.assertEqual(self.ego.controls, []); self.assertEqual(self.world.ticks, 0)
    def test_stop_brakes_restores_every_original_setting_and_releases_settings_ownership(self):
        self.world.settings.no_rendering_mode = True
        before = copy(self.world.settings)
        self.run_action("initialize"); self.run_action("start"); result = self.run_action("stop")
        self.assertEqual(result["state"], "STOPPED")
        self.assertEqual(vars(self.ego.controls[-1]), {"throttle": 0., "steer": 0., "brake": 1.})
        self.assertEqual(self.world.settings, before); self.assertFalse(self.provider.has_active_settings)
        self.assertEqual(self.world.ticks, 0)
    def test_restore_failure_or_unconfirmed_state_retains_ownership(self):
        self.run_action("initialize"); self.world.restore_bad = True
        with self.assertRaises(ExecutionError) as caught: self.run_action("stop")
        self.assertEqual(caught.exception.code, "settings_restore_unconfirmed")
        self.assertTrue(self.provider.has_active_settings); self.assertEqual(self.provider._phase, "UNKNOWN")
    def test_native_apply_exception_is_unknown_and_cannot_be_relabelled_not_applied(self):
        self.world.fail_apply = True
        with self.assertRaises(RuntimeError): self.run_action("initialize")
        self.assertTrue(self.provider.has_active_settings); self.assertEqual(self.provider._phase, "UNKNOWN")
    def test_control_or_tick_failure_after_attempt_keeps_unknown_settings_owner(self):
        self.run_action("initialize"); self.run_action("start"); self.ego.fail_control = True
        with self.assertRaises(RuntimeError): self.run_action("advance", {"control": {"throttle": .2, "steer": 0., "brake": 0.}})
        self.assertEqual(self.provider._phase, "UNKNOWN"); self.assertTrue(self.provider.has_active_settings)
        self.assertEqual(self.world.ticks, 0)
    def test_invalid_tick_or_other_owner_tick_cannot_be_reported_as_success(self):
        self.run_action("initialize"); self.run_action("start"); self.world.bad_tick = True
        with self.assertRaises(ExecutionError) as caught: self.run_action("advance")
        self.assertEqual(caught.exception.code, "invalid_tick_confirmation"); self.assertEqual(self.provider._phase, "UNKNOWN")
    def test_foreign_tick_rejected_before_native_write(self):
        self.run_action("initialize"); self.run_action("start"); self.world.frame += 1; self.world.sim += .05
        with self.assertRaises(ExecutionNotApplied) as caught: self.run_action("advance")
        self.assertEqual(caught.exception.code, "foreign_tick"); self.assertEqual(self.world.ticks, 0)
    def test_source_changed_and_guard_revocation_block_before_actual_write(self):
        self.run_action("initialize"); self.run_action("start")
        self.data["source"]["egoId"] = 35
        with self.assertRaises(ExecutionNotApplied): self.run_action("advance")
        self.assertEqual(self.world.ticks, 0); self.assertTrue(self.provider.has_active_settings)
    def test_guard_checked_between_control_and_tick_failure_retains_unknown(self):
        self.run_action("initialize"); self.run_action("start")
        count = [0]
        def guard():
            count[0] += 1
            if count[0] >= 3: raise ExecutionError("deadline_expired", "expired before tick")
        with self.assertRaises(ExecutionError) as caught:
            self.provider.execute(binding=self.binding, action="advance", payload={"control": {"throttle": .1, "steer": 0, "brake": 0}}, guard=guard)
        self.assertEqual(caught.exception.code, "deadline_expired")
        self.assertEqual(len(self.ego.controls), 1); self.assertEqual(self.world.ticks, 0); self.assertEqual(self.provider._phase, "UNKNOWN")
    def test_module_has_no_carla_bootstrap_connection_spawn_or_worldload(self):
        import backend.application.runtime.carla_runtime_provider as module
        source = inspect.getsource(module)
        for text in ("import carla", "import bootstrap", ".spawn_actor(", ".load_world(", ".destroy("):
            self.assertNotIn(text, source)

    def test_real_kernel_gate_provider_lifecycle_confirms_isolated_world_only(self):
        kernel = ExecutionKernel(lambda: self.data, self.provider)
        lease = kernel.acquire(self.binding)["lease"]
        async def run():
            import time
            for index, (action, state) in enumerate((("initialize", "LEASED"), ("start", "READY"), ("pause", "RUNNING"), ("step", "PAUSED"), ("resume", "PAUSED"), ("stop", "RUNNING"))):
                response = await kernel.execute({"commandId": str(index), "leaseId": lease["leaseId"], "fence": lease["fence"], "binding": self.binding,
                    "action": action, "expectedState": state, "deadlineAt": time.time() + 1, "payload": self.payload if action == "initialize" else {}})
                self.assertEqual(response["status"], "succeeded", response)
        asyncio.run(run())
        self.assertEqual(kernel.snapshot()["lease"]["phase"], "STOPPED")
        self.assertEqual(self.world.ticks, 1); self.assertFalse(self.provider.has_active_settings)


if __name__ == "__main__":
    unittest.main()
