"""Offline integration through the actual single and fleet Run owners.

Only CARLA's native surface and the cloud HTTP transport are replaced. No
bootstrap, user data, gateway, live port, or simulator is involved.
"""
from copy import deepcopy
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from backend import test_cloud_fleet as cloud
from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from backend.application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied
from backend.application.runtime.fleet_runtime import FleetRuntime, digest
from backend.application.runtime.mutation_gate import MutationGate
from backend.application.runtime.simulation_runtime import SimulationRuntime, compile_scene
from backend.test_carla_runtime_provider import Ego, World as SettingsWorld
from backend.test_run_traffic import CARLA, NativeWorld, _plan, _pose, _spec
from backend.test_scene_preparation import profile


class SharedWorld(NativeWorld, SettingsWorld):
    """Same road, native actor table, non-ticking batch and clock in both modes."""

    def __init__(self, *, single):
        NativeWorld.__init__(self)
        SettingsWorld.__init__(self)
        self.road.name = "/Game/Carla/Maps/Town03"
        self.road.to_opendrive = lambda: "<OpenDRIVE/>"
        self.road.get_spawn_points = lambda: [_pose(0.)]
        self.registry.clear()
        self.ego = None
        if single:
            self.ego = self.add_vehicle(34, 0.)
            self.ego.get_physics_control = Ego().get_physics_control
            self.ego.get_acceleration = self.ego.get_angular_velocity = lambda: NS(x=0., y=0., z=0.)
        self.events = []
        self.fault = None
        self.sent_controls = []
        self.physics_writes = []
        self.group_size = 3 if single else 6

    def try_spawn_actor(self, blueprint, pose):
        actor = super().try_spawn_actor(blueprint, pose)
        if actor.type_id.startswith("vehicle."):
            physics = Ego()
            actor.get_physics_control = physics.get_physics_control

            def write(control):
                self.physics_writes.append((actor.id, control.mass, self.frame))
                physics.apply_physics_control(control)
            actor.apply_physics_control = write
        return actor

    def get_snapshot(self):
        return NS(frame=self.frame, timestamp=NS(elapsed_seconds=self.sim), find=self.get_actor)

    def tick(self):
        self.events.append(("tick", self.frame))
        SettingsWorld.tick(self)
        for actor in self.get_actors():
            actor.update()
        if ((self.fault == "prepare-tick-lost" and len(self.physics_writes) == 2)
                or (self.fault == "restore-tick-lost" and len(self.physics_writes) == 5)):
            raise TimeoutError("Lost physics confirmation tick after application")
        if self.fault == "tick-rpc-lost" and len(self.batches[-1]) == self.group_size:
            raise TimeoutError("native step applied before communication failure")
        return self.frame

    def apply_batch_sync(self, commands, do_tick):
        self.events.append(("batch", self.frame, [c.actor for c in commands]))
        self.sent_controls.append({c.actor: deepcopy(c.control) for c in commands})
        replies = super().apply_batch_sync(commands, do_tick)
        if len(commands) == self.group_size:
            if self.fault == "lost-reply":
                raise TimeoutError("batch already delivered, outcome unknown")
            if self.fault == "lost-tick":
                self.fail_tick = True
            if self.fault == "mismatched-npc":
                self.registry[commands[-2].actor].action.brake = .75
            if self.fault == "reassigned":
                self.registry[commands[-1].actor].attributes["role_name"] = "other"
                raise TimeoutError("lost mixed batch")
        return replies


class SharedRunTests(TestCase):
    def setUp(self):
        self.plan = _plan(_spec(1), _spec(2, "pedestrian", "cross"))
        self.run_id = str(uuid4())

    def single(self):
        world = self.world = SharedWorld(single=True)
        session = {**profile(), "connected": True}
        identity = {key: session[key] for key in ("gatewayId", "source", "sensors")}
        self.gate = MutationGate(lambda: identity)

        def batch(commands, do_tick):
            self.assertEqual(self.gate.snapshot()["executionInFlight"], 1)
            self.gate.check(self.ticket)
            return world.apply_batch_sync(commands, do_tick)

        provider = CarlaRuntimeProvider(
            lambda: {"world": world, "ego": world.ego, "sensors": {}},
            lambda: deepcopy(session), self.gate, lambda: self.ticket,
            control_factory=CARLA.VehicleControl, traffic_backend=lambda: (CARLA, batch))
        snapshot = provider.capture_scene(str(uuid4()), "offline")["snapshot"]
        self.ticket = self.gate.claim(self.run_id)
        algorithm = {"id": "offline", "version": 1, "params": {}}
        binding = {**identity, "runRecordId": self.run_id, "runId": self.run_id, "scenarioVersionId": "v1",
                   "sceneSnapshotHash": digest(snapshot), "algorithmVersionId": "offline@v1",
                   "algorithmSnapshotHash": digest(algorithm), "trafficPlanHash": digest(self.plan)}

        def action(name, payload=None):
            return provider.execute(binding=binding, action=name, payload=payload or {}, guard=lambda: None)

        ready = action("initialize", {"snapshot": snapshot, "snapshotHash": digest(snapshot),
                       "algorithmSnapshot": algorithm, "mode": "bind-existing",
                       "controlPolicy": "external-step", "trafficPlan": self.plan})
        self.assertEqual(action("start")["frame"], ready["frame"])
        return action, ready

    def fleet(self, fault=None):
        world = self.world = SharedWorld(single=False)
        world.fault = fault
        root = Path(self.enterContext(TemporaryDirectory()))
        keys = {role: secrets.token_hex(24) for role in ("ADMIN", "TEST", *cloud.VUTS)}
        settings = cloud.Settings(root / "cloud", "isolated", keys["ADMIN"],
                                  {v: keys[v] for v in cloud.VUTS}, keys["TEST"])
        service = self.enterContext(cloud.ControlService(settings).running())
        self.transport = cloud.Transport(cloud.create_app(service=service))
        env = {"AW_CLOUD_MODE": "isolated", **{"AW_CLOUD_" + k + "_KEY": v for k, v in keys.items()}}
        client = cloud.CloudClient(self.run_id, env=env)
        client._connection = self.transport
        self.enterContext(patch("backend.application.runtime.cloud_fleet.CloudClient", return_value=client))
        native = NS(get_world=lambda: world, apply_batch_sync=world.apply_batch_sync,
                    get_client_version=lambda: "1.0.0", get_server_version=lambda: "1.0.0")
        self.engine = FleetRuntime(native, CARLA, root / "runs", key=secrets.token_hex(24), health=lambda: None)
        source = self.engine.ready()
        config = {"cloudVersion": cloud.CLOUD, "policyVersion": cloud.POLICY, "steps": 12,
                  "blueprints": ["vehicle.tesla.model3", "vehicle.nissan.patrol"] * 2}
        # Formal fleet Runs require a frozen per-VUT dynamics contract. Keep
        # this fixture self-contained and deterministic, as a production
        # snapshot would be after catalogue resolution.
        dynamics_binding = {
            "schemaVersion": "aw-hil.dynamics-binding/1", "mode": "per-vehicle",
            "vehicles": [{"vehicleKey": vut, "resourceType": "vehicle",
                          "resourceId": "fixture-" + vut.lower(), "resourceVersion": 1}
                         for vut in cloud.VUTS]}
        dynamics_resources = []
        for vut, blueprint in zip(cloud.VUTS, config["blueprints"]):
            model = "tesla-model3" if blueprint.endswith("model3") else "nissan-patrol"
            value = {"model": model, "nativePhysics": {
                "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": blueprint,
                "targetCarlaVersion": "1.0", "source": "fixture",
                "params": {"massKg": 1600.0 if model == "tesla-model3" else 2600.0}}}
            dynamics_resources.append({"vehicleKey": vut, "kind": "vehicle",
                                       "id": "fixture-" + vut.lower(), "version": 1,
                                       "sha256": digest(value), "value": value})
        self.snapshot = {key: source[key] for key in ("gatewayId", "worldId", "map", "scenarioVersionId")}
        self.snapshot.update(schemaVersion="aw-hil.fleet-snapshot/1", mode="multi-vut", productionAccepted=False,
                             trafficPlanHash=digest(self.plan), executionConfig={"mode": "multi-vut",
                             "executionTarget": "carla-gateway", "cloudControl": config, "bsm": None,
                             "trafficPlan": self.plan, "dynamicsBinding": dynamics_binding})
        self.snapshot.update(dynamicsBinding=dynamics_binding, dynamicsResources=dynamics_resources)
        self.snapshot["sha256"] = digest(self.snapshot)
        self.engine.start(self.run_id, self.snapshot)
        self.engine.thread.join(10)
        self.assertFalse(self.engine.thread.is_alive())
        return self.engine.read(self.run_id)

    def assert_frames(self, ready, rows, vuts):
        npc = ready["trafficPreparation"]
        self.assertEqual(npc["frame"], ready["frame"])
        ids = [actor["actorId"] for actor in npc["actors"]]
        self.assertEqual(len(set(vuts + ids)), len(vuts) + 2)
        for step, row in enumerate(rows, 1):
            frame = ready["frame"] + step
            self.assertEqual(row["frame"], frame)
            self.assertAlmostEqual(row["simulationTime"], ready["simulationTime"] + .05 * step)
            self.assertEqual([event for event in self.world.events if event[1] == frame - 1],
                             [("batch", frame - 1, vuts + ids), ("tick", frame - 1)])
            evidence = row["trafficFrame"]
            self.assertEqual((evidence["step"], evidence["frame"]), (step, frame))
            self.assertEqual([item["actorId"] for item in evidence["actors"]], ids)
            car, pedestrian = evidence["actors"]
            self.assertEqual(car["active"], step in (2, 3))
            self.assertEqual(car["control"]["brake"], 1 if step in (2, 3) else 0)
            self.assertEqual(pedestrian["control"]["speed"], 1.5 if step in (2, 3) else 0.)
        self.assertGreater(rows[1]["trafficFrame"]["actors"][1]["y"], rows[0]["trafficFrame"]["actors"][1]["y"])
        return ids

    def assert_clean(self, cleanup, npc_ids):
        self.assertTrue(cleanup["restored"] and cleanup["brakeConfirmed"])
        self.assertEqual(set(cleanup["destroyedActorIds"]), set(npc_ids))
        self.assertEqual([r["remaining"] for r in cleanup["cleanupChecks"][-2:]], [[], []])
        self.assertFalse(self.world.settings.synchronous_mode)
        self.assertIsNone(self.world.settings.fixed_delta_seconds)

    def test_single_bound_run_one_batch_per_frame_and_preserves_ego(self):
        act, ready = self.single()
        command = {"throttle": .23, "brake": 0., "steer": -.15}
        rows = [act("advance", {"control": command}) for _ in range(4)]
        for row in rows:
            self.assertEqual(row["recordedFrame"]["control"], {"source": "external", **command})
            self.assertEqual(row["recordedFrame"]["ego"]["actorId"], 34)
            self.assertEqual(row["recordedFrame"]["frame"], row["frame"])
        self.assertEqual(self.world.ego.get_control().steer, command["steer"])
        stop = act("stop")
        ids = self.assert_frames(ready, rows, [34])
        self.assert_clean(stop["trafficCleanup"], ids)
        self.assertEqual(stop["frame"], rows[-1]["frame"])
        self.assertEqual(set(self.world.registry), {34})
        self.assertEqual(self.world.ego.get_control().brake, 1.)

    def test_four_vut_and_npc_share_step_and_signed_cloud_receipts(self):
        run = self.fleet()
        self.assertEqual((run["state"], run["completedSteps"]), ("STOPPED", 12))
        ready = run["preparation"]
        vuts = [vehicle["actorId"] for vehicle in ready["vehicles"]]
        ids = self.assert_frames(ready, run["frames"], vuts)
        for row in run["frames"]:
            self.assertEqual([v["actorId"] for v in row["vehicles"]], vuts)
            for vehicle in row["vehicles"]:
                self.assertTrue(vehicle["acknowledged"])
                self.assertEqual(vehicle["control"], vehicle["requestedControl"])
                self.assertEqual(vehicle["ack"]["frame"], row["frame"] - 1)
                self.assertEqual(vehicle["command"]["commandId"], vehicle["ack"]["commandId"])
        self.assertEqual([path.rsplit("/", 1)[-1] for path in self.transport.calls],
                         ["health"] + ["schedule", "ack"] * 12)
        cleanup = run["cleanup"]
        self.assertTrue(run["restored"] and cleanup["brakeConfirmed"])
        self.assertEqual([row[0] for row in self.world.physics_writes], vuts + vuts[::-1])
        self.assertEqual([r["vehicleKey"] for r in cleanup["dynamicsReceipts"]], list(cloud.VUTS))
        self.assertEqual(cleanup["frame"], max(
            r["preparationFrames"][-1]["frame"] for r in cleanup["dynamicsReceipts"]))
        self.assertEqual(cleanup["cleanupChecks"][0]["frame"], cleanup["frame"] + 1)
        self.assert_clean(cleanup["trafficCleanup"], ids)
        self.assertEqual(set(cleanup["destroyedActorIds"]), set(vuts))
        self.assertEqual([r["inSnapshot"] for r in cleanup["cleanupChecks"][-2:]], [[], []])
        self.assertFalse(self.world.registry)
        order = [actor for op, actor in self.world.writes if op == "destroy"]
        self.assertEqual(set(order[:2]), set(ids))
        self.assertEqual(set(order[2:]), set(vuts))

    def test_single_unknown_batch_and_tick_never_replay(self):
        for fault in ("lost-reply", "lost-tick", "tick-rpc-lost", "mismatched-npc", "reassigned"):
            with self.subTest(fault=fault):
                act, ready = self.single()
                self.world.fault = fault
                payload = {"control": {"throttle": .3, "steer": 0., "brake": 0.}}
                with self.assertRaises((RuntimeError, TimeoutError)):
                    act("advance", payload)
                self.assertTrue(self.gate.snapshot()["owned"])
                self.assertEqual(self.gate.snapshot()["executionInFlight"], 0)
                self.assertEqual(self.world.ticks, ready["trafficPreparation"]["preparationTicks"]
                                 + int(fault not in ("lost-reply", "reassigned")))
                car, walker = [r["actorId"] for r in ready["trafficPreparation"]["actors"]]
                mixed = self.world.batches.index([34, car, walker])
                stops = self.world.batches[mixed + 1:]
                self.assertCountEqual(stops, [[34], [car]] + ([] if fault == "reassigned" else [[walker]]))
                for actor_id in (34, car):
                    actual = self.world.get_actor(actor_id).get_control()
                    self.assertEqual((actual.throttle, actual.steer, actual.brake), (0., 0., 1.))
                if fault != "reassigned":
                    self.assertEqual(self.world.get_actor(walker).get_control().speed, 0.)
                before = list(self.world.events)
                with self.assertRaises(ExecutionNotApplied):
                    act("advance", payload)
                with self.assertRaises(ExecutionNotApplied):
                    act("stop")
                self.assertEqual(self.world.events, before)
                self.assertEqual(len([b for b in self.world.batches if len(b) == 3]), 1)

    def test_fleet_unknown_batch_and_tick_never_ack_or_replay(self):
        for fault in ("lost-reply", "lost-tick", "tick-rpc-lost", "mismatched-npc", "reassigned"):
            with self.subTest(fault=fault), self.assertLogs("backend.application.runtime.fleet_runtime", "ERROR"):
                run = self.fleet(fault)
                self.assertEqual((run["state"], run["completedSteps"]), ("FAILED", 0))
                failed = run["cleanup"]["failedStep"]
                self.assertEqual(failed["ackState"], "notSent")
                if fault == "mismatched-npc":
                    self.assertEqual(failed["frame"], run["preparation"]["frame"] + 1)
                self.assertFalse(any(path.endswith("/ack") for path in self.transport.calls))
                before = list(self.world.events)
                with self.assertRaises(ValueError):
                    self.engine.start(self.run_id, self.snapshot)
                self.assertEqual(self.world.events, before)
                self.assertEqual(len([b for b in self.world.batches if len(b) == 6]), 1)
                self.assertFalse(run["restored"])
                self.assertTrue(self.engine.blocked)
                ready = run["preparation"]
                self.assertTrue(self.engine.gate.snapshot()["owned"])
                self.assertEqual([r[0] for r in self.world.physics_writes],
                                 [v["actorId"] for v in ready["vehicles"]])
                self.assertNotIn("dynamicsReceipts", run["cleanup"])
                self.assertIn("brake-unconfirmed", run["cleanup"]["cleanupErrors"])
                self.assertEqual(self.world.ticks, ready["preparationTicks"] + int(fault not in ("lost-reply", "reassigned")))
                traffic = run["cleanup"]["trafficCleanup"]
                self.assertFalse(traffic["restored"] or traffic["brakeConfirmed"])
                self.assertEqual(traffic["brakeTicks"], 0)
                self.assertEqual(traffic["cleanupChecks"], [])
                ids = [r["actorId"] for r in ready["trafficPreparation"]["actors"]]
                expected = ids[:1] if fault == "reassigned" else ids
                self.assertEqual(set(traffic["destroyedActorIds"]), set(expected))
                self.assertEqual(traffic["emergencyBrake"]["submittedActorIds"], expected)
                self.assertEqual(traffic["passiveObservation"]["remaining"], ids[len(expected):])
                self.assertEqual(set(self.world.registry), set(ids[len(expected):]))
                mixed = next(i for i, batch in enumerate(self.world.batches) if len(batch) == 6)
                for actor in expected:
                    safety = [row[actor] for row in self.world.sent_controls[mixed + 1:] if actor in row]
                    self.assertEqual(len(safety), 1)
                    if actor == ids[0]:
                        self.assertEqual((safety[0].brake, safety[0].throttle), (1., 0.))
                    else:
                        self.assertEqual(safety[0].speed, 0.)

    def test_fleet_partial_prepare_rolls_back_once_only_after_stop(self):
        from backend.application.runtime.native_dynamics import prepare_fleet_dynamics

        def reject_third(row, *args):
            if row["vehicleKey"] == "V3":
                raise ValueError("Profile rejected")
            return prepare_fleet_dynamics(row, *args)

        with patch("backend.application.runtime.cloud_fleet.prepare_fleet_dynamics", reject_third), \
                self.assertLogs("backend.application.runtime.fleet_runtime", "ERROR"):
            run = self.fleet()
        self.assertEqual((run["state"], run["completedSteps"], run["restored"]), ("FAILED", 0, True))
        self.assertFalse(self.engine.gate.snapshot()["owned"] or self.engine.blocked)
        self.assertNotIn("dynamicsReceipts", run["cleanup"])
        first, second, rollback2, rollback1 = self.world.physics_writes
        self.assertEqual((first[0], second[0]), (rollback1[0], rollback2[0]))
        self.assertGreater(rollback2[2], second[2] + 2)  # Two confirmation ticks, then stop.
        self.assertEqual(run["cleanup"]["cleanupChecks"][0]["frame"], run["cleanup"]["frame"] + 1)

    def test_fleet_confirmation_tick_loss_stops_all_further_physics_writes(self):
        for fault, writes in (("prepare-tick-lost", 2), ("restore-tick-lost", 5)):
            with self.subTest(fault=fault):
                if fault == "prepare-tick-lost":
                    with self.assertLogs("backend.application.runtime.fleet_runtime", "ERROR"):
                        run = self.fleet(fault)
                else:
                    run = self.fleet(fault)
                self.assertEqual((run["state"], run["restored"]), ("FAILED", False))
                self.assertTrue(self.engine.blocked and self.engine.gate.snapshot()["owned"])
                self.assertEqual(len(self.world.physics_writes), writes)
                self.assertEqual(self.world.frame, self.world.physics_writes[-1][2] + 1)
                self.assertEqual(run["cleanup"]["cleanupChecks"], [])
                self.assertIn("unknown-native-write", run["cleanup"]["cleanupErrors"])
                if fault == "restore-tick-lost":
                    self.assertIn("V4-dynamics-restore-unconfirmed", run["cleanup"]["cleanupErrors"])

    def test_fleet_unconfirmed_brake_blocks_restore_even_after_confirmed_traffic_removal(self):
        original = cloud.CloudFleet._read_control

        def unavailable(fleet, vut, expected):
            if fleet._stopped is not None:
                raise TimeoutError("Brake observation unavailable")
            return original(fleet, vut, expected)

        with patch.object(cloud.CloudFleet, "_read_control", unavailable):
            run = self.fleet()
        failed = run["cleanup"]
        self.assertTrue(failed["trafficCleanup"]["restored"])
        self.assertFalse(failed["brakeConfirmed"] or run["restored"])
        self.assertEqual(run["state"], "FAILED")
        self.assertTrue(self.engine.blocked and self.engine.gate.snapshot()["owned"])
        self.assertEqual(len(self.world.physics_writes), 4)
        self.assertEqual(self.world.frame, failed["trafficCleanup"]["frame"] + 1)
        self.assertIn("brake-unconfirmed", failed["cleanupErrors"])
        self.assertEqual(failed["cleanupChecks"], [])

    def test_emergency_brake_is_terminal_idempotent_and_never_ticks(self):
        world = SharedWorld(single=True)
        plan = compile_scene("single-ai", self.run_id, {"opendriveSha256": "a" * 64}, self.plan, digest(self.plan))
        runtime = SimulationRuntime(plan, world, lambda: None, carla=CARLA, apply_batch=world.apply_batch_sync)
        prepared = runtime.prepare_actors([world.ego], lambda: runtime.clock.advance(world.frame, world.sim))
        ids = [row["actorId"] for row in prepared["trafficPreparation"]["actors"]]
        frame = world.frame
        runtime.dispatch([(world.ego, CARLA.VehicleControl(throttle=.2, steer=0., brake=0.))])
        result = runtime.traffic.emergency_brake()
        self.assertFalse(result["brakeConfirmed"])
        self.assertEqual(result["submittedActorIds"], ids)
        self.assertEqual(world.get_actor(ids[0]).get_control().brake, 1.)
        self.assertEqual(world.get_actor(ids[1]).get_control().speed, 0.)
        writes = list(world.writes)
        self.assertEqual(runtime.traffic.emergency_brake(), result)
        with self.assertRaises(RuntimeError):
            runtime.dispatch([])
        self.assertEqual(world.writes, writes)
        cleanup = runtime.cleanup(lambda: self.fail("unexpected cleanup tick"))
        self.assertFalse(cleanup["trafficCleanup"]["restored"])
        self.assertEqual(world.frame, frame)
        self.assertEqual(set(world.registry), {world.ego.id})
        writes = list(world.writes)
        self.assertEqual(runtime.cleanup(None), cleanup)
        self.assertEqual(world.writes, writes)

    def test_clock_blocks_unconfirmed_frame_and_scheduler_rejects_double_ownership(self):
        world = SharedWorld(single=True)
        runtime = SimulationRuntime(compile_scene("single-ai", self.run_id, None), world, lambda: None,
                                    carla=CARLA, apply_batch=world.apply_batch_sync)
        pair = world.ego, CARLA.VehicleControl(throttle=0., brake=1., steer=0.)
        with self.assertRaises(ValueError):
            runtime.scheduler.dispatch([pair], [(*pair, False)])
        self.assertFalse(world.events)
        world.bad_tick = True
        with self.assertRaises(ExecutionError):
            runtime.clock.advance(world.frame, world.sim)
        world.bad_tick = False
        with self.assertRaises(ExecutionError):
            runtime.clock.advance(world.frame, world.sim)
        self.assertEqual(world.ticks, 1)
