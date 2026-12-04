"""Native provider isolation: fake existing world/Actors, no CARLA or server."""
from __future__ import annotations

import asyncio
from copy import copy, deepcopy
from dataclasses import dataclass
import inspect
from types import SimpleNamespace as NS
import unittest

from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from backend.application.runtime.execution_kernel import ExecutionError, ExecutionKernel, ExecutionNotApplied
from backend.application.runtime.mutation_gate import MutationGate
from backend.test_scene_preparation import snapshot, profile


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
    def apply_control(self, value):
        self.controls.append(value)
        if self.fail_control:
            raise RuntimeError("Native control outcome is unknown")
    def get_physics_control(self):
        return NS(mass=1500.)


class World:
    id = 18446744073709551615
    def __init__(self):
        self.settings, self.applied, self.frame, self.sim = Settings(), [], 100, 500.
        self.ticks, self.fail_apply, self.fail_tick, self.bad_tick, self.restore_bad = 0, False, False, False, False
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
        transform = NS(location=NS(x=10., y=20., z=1.), rotation=NS(yaw=90., pitch=0., roll=0.))
        actor = NS(get_transform=lambda: transform, get_velocity=lambda: NS(x=0., y=0., z=0.))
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
