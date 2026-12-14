"""Exercise the isolated bench with a synthetic SDK. No sockets, process or real data."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from scripts import dynamics_native as bench
from scripts.dynamics_protocol import cases_for
from test_dynamics_physics import control


def vector(x=0., y=0., z=0.):
    return NS(x=x, y=y, z=z)


def command(**kwargs):
    return NS(reverse=False, **kwargs)


SDK = NS(VehicleControl=command,
         command=NS(ApplyVehicleControl=lambda vehicle_id, cmd: (vehicle_id, cmd)),
         VehicleWheelLocation=NS(FL_Wheel=0, FR_Wheel=1),
         OpendriveGenerationParameters=NS)


class Vehicle:
    """Minimal deterministic fixture for control flow, not a calibrated vehicle."""
    def __init__(self, world, transform):
        self.id, self.type_id, self.is_alive = 5, "vehicle.test.sedan", True
        self.world = world
        self.tf = transform
        self.physics = control()
        self.writes = []
        for i, wheel in enumerate(self.physics.wheels):
            wheel.location = vector(3. if i < 2 else 0., .8 if i % 2 else -.8, .3)
        self.speed = self.accel = 0.
        self.cmd = command(brake=0., throttle=0., steer=0., hand_brake=False)
        self.destroyed = 0
        self.simulate = False

    def tick(self):
        if not self.is_alive:
            raise AssertionError("unexpected access after destruction")
        before = self.speed
        self.speed = max(0., before + (6 * self.cmd.throttle - 1 - 9 * self.cmd.brake) * bench.DT)
        self.accel = (self.speed - before) / bench.DT
        self.tf.location.x += self.speed * bench.DT

    def get_world(self):
        return self.world

    def get_physics_control(self):
        return deepcopy(self.physics)

    def apply_physics_control(self, data):
        self.writes.append(data.mass)
        self.physics = deepcopy(data)

    def set_simulate_physics(self, enabled):
        self.simulate = enabled

    def get_control(self):
        return self.cmd

    def get_wheel_steer_angle(self, index):
        return self.cmd.steer * self.physics.wheels[index].max_steer_angle

    def get_transform(self):
        return self.tf

    def get_velocity(self):
        return vector(self.speed)

    def get_acceleration(self):
        return vector(self.accel, self.cmd.steer * 25)

    def get_angular_velocity(self):
        return vector(z=self.cmd.steer * 20)

    def destroy(self):
        self.destroyed += 1
        self.is_alive = False
        return True


class World:
    def __init__(self, identifier=22):
        self.id = identifier
        self.frame = 1
        self.vehicle = None
        self.settings = NS(synchronous_mode=True)
        self.clock_error = 0.
        self.increment = 1
        self.reject = self.hide = self.wrong = False

    def get_settings(self):
        return deepcopy(self.settings)

    def apply_settings(self, cfg):
        self.settings = cfg

    def get_snapshot(self):
        return NS(frame=self.frame, timestamp=NS(elapsed_seconds=self.frame * bench.DT + self.clock_error),
                  find=lambda i: self.vehicle if not self.hide and self.vehicle and self.vehicle.id == i else None)

    def tick(self, timeout):
        self.frame += self.increment
        if self.vehicle:
            self.vehicle.tick()
        return self.frame

    def get_blueprint_library(self):
        return NS(find=lambda name: name)

    def get_map(self):
        return NS(name="fixture", get_waypoint_xodr=lambda *args: NS(
            transform=NS(location=vector(20.), rotation=NS(yaw=0.))))

    def spawn_actor(self, blueprint, transform):
        if self.vehicle and self.vehicle.is_alive:
            raise AssertionError("previous vehicle not released")
        self.vehicle = Vehicle(self, transform)
        return self.vehicle

    def batch(self, commands, tick):
        if tick or len(commands) != 1 or commands[0][0] != self.vehicle.id:
            raise AssertionError("unexpected command target or unguarded tick")
        self.vehicle.cmd = commands[0][1]
        self.vehicle.cmd.reverse = self.wrong
        return [NS(error="denied" if self.reject else "")]


class NativeBenchTests(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.engine = NS(pid=57, poll=lambda: None)
        self.ports = (26761, 26762, 26763)
        self.listeners = {port: {57} for port in self.ports}
        watcher = patch.object(bench.host, "listener_pids", return_value=self.listeners)
        watcher.start()
        self.addCleanup(watcher.stop)
        self.client = NS(get_world=lambda: self.world, apply_batch_sync=self.world.batch)
        self.bench = bench.Bench(SDK, self.client, self.world, self.engine, self.ports, {"resourceGuard": {}})
        self.plan = dict(blueprintId="vehicle.test.sedan", overrides={"massKg": 1650.},
                         profile=None, actuators={})

    def test_every_maneuver_speed_and_direction_in_one_repeat(self):
        cases = cases_for(repeats=1)
        self.assertEqual(len(cases), 24)
        for case in cases:
            with self.subTest(case=case["id"]):
                row = {"case": case, "samples": []}
                self.bench.run(row, self.plan, None)
                self.assertTrue(row["eventComplete"] and row["parkConfirmed"] and row["destroyConfirmed"])
                self.assertTrue(row["physics"]["applyConfirmed"] and row["physics"]["restoredBaseline"])
                self.assertEqual(self.world.vehicle.writes, [1650., 1800.])
                self.assertEqual(self.world.vehicle.destroyed, 1)
                samples = row["samples"]
                self.assertTrue(bench.completed(case, samples))
                self.assertFalse(bench.completed(case, samples[:-1]))
                expected_start = 0 if case["maneuver"] == "acceleration" else case["speedKph"]
                self.assertLessEqual(abs(samples[0]["speedMps"] * 3.6 - expected_start), .5)
                self.assertEqual(samples[0]["distanceM"], 0)
                self.assertGreater(samples[-1]["distanceM"], 0)
                for i, sample in enumerate(samples):
                    self.assertEqual(sample["frame"], row["triggerFrame"] + i)
                    self.assertAlmostEqual(sample["tS"], i * bench.DT)
                    self.assertIsNone(sample["sideslipDeg"])
                    self.assertIsNone(sample["brakePressureKPa"])
                    if i + 1 < len(samples):
                        self.assertEqual(sample["commandConfirmedFrame"], sample["frame"] + 1)
                if case["direction"]:
                    signs = [s["roadWheelDeg"] * case["direction"] for s in samples]
                    self.assertGreater(max(signs), 0)
                    if case["maneuver"] == "slalom":
                        self.assertLess(min(signs), 0)
                if case["maneuver"] in ("brake", "emergency"):
                    self.assertGreaterEqual(len(samples), 11)
                    self.assertEqual(samples[0]["requestedBrake"], .35 if case["maneuver"] == "brake" else 1.)
                    self.assertEqual(samples[0]["appliedBrake"], 0.)
                    self.assertGreater(samples[-2]["modelPressureKPa"], 0.)
                json.dumps(row, allow_nan=False)

    def test_reference_exhaustion_parks_restores_and_destroys(self):
        row = {"case": cases_for(1)[0], "samples": []}
        short = {"commands": [dict(tS=0., throttle=.25, brake=0., steer=0.)]}
        with self.assertRaisesRegex(ValueError, "禁止外推"):
            self.bench.run(row, self.plan, short)
        self.assertFalse(row["eventComplete"])
        self.assertEqual(row["inputSource"], "measured-replay")
        self.assertTrue(row["parkConfirmed"] and row["destroyConfirmed"] and row["physics"]["restoredBaseline"])
        self.assertEqual(self.world.vehicle.writes, [1650., 1800.])

    def test_bad_batch_ack_control_or_snapshot_still_destroys(self):
        for field in ("reject", "wrong", "hide"):
            with self.subTest(field=field), patch.object(self.world, field, True):
                row = {"case": cases_for(1)[0], "samples": []}
                with self.assertRaises(RuntimeError):
                    self.bench.run(row, self.plan, None)
                self.assertEqual(self.world.vehicle.writes, [])
                self.assertEqual(self.world.vehicle.destroyed, 1)
                self.assertFalse(row["eventComplete"])

    def test_invalid_physics_and_unconfirmed_destruction_fail_closed(self):
        row = {"case": cases_for(1)[0], "samples": []}
        with self.assertRaises(ValueError):
            self.bench.run(row, {**self.plan, "overrides": {"massKg": -1}}, None)
        self.assertTrue(row["destroyConfirmed"])
        self.assertEqual(self.world.vehicle.writes, [])
        row = {"case": cases_for(1)[0], "samples": []}
        with patch.object(Vehicle, "destroy", return_value=False), self.assertRaisesRegex(RuntimeError, "清理"):
            self.bench.run(row, self.plan, None)
        self.assertFalse(row["destroyConfirmed"])
        self.assertTrue(row["parkConfirmed"] and row["physics"]["restoredBaseline"])

    def test_stale_or_skipped_time_and_resource_abort(self):
        for field, value in (("increment", 0), ("increment", 2), ("clock_error", .0001)):
            with self.subTest(field=field), patch.object(self.world, field, value):
                self.world.frame = self.bench.snap.frame
                with self.assertRaisesRegex(RuntimeError, "不连续"):
                    self.bench.advance()
        self.bench.report["resourceGuard"]["aborted"] = "memory"
        before = self.world.frame
        with self.assertRaises(RuntimeError):
            self.bench.advance()
        self.assertEqual(before, self.world.frame)

    def test_replaced_owner_world_or_timebase_never_spawns_vehicle(self):
        for change in (patch.dict(self.listeners, {self.ports[0]: {999}}),
                       patch.object(self.client, "get_world", return_value=World(55)),
                       patch.object(self.world.settings, "synchronous_mode", False)):
            with change, self.assertRaises(RuntimeError):
                self.bench.run({}, self.plan, None)
            self.assertIsNone(self.world.vehicle)

    def test_xy_projection_and_out_of_bounds_or_invalid_telemetry(self):
        actor = self.world.spawn_actor(None, NS(location=vector(21.), rotation=NS(yaw=90.)))
        actor.get_velocity = lambda: vector(-2., 10.)
        actor.get_acceleration = lambda: vector(-4., 3.)
        actor.get_angular_velocity = lambda: vector(z=3.)
        state = bench.kinematics(actor, None)
        self.assertAlmostEqual(state["accelMps2"], 3.)
        self.assertAlmostEqual(state["lateralAccelMps2"], 4.)
        # Shipping WorldObserver sources this vector in degrees per second.
        self.assertAlmostEqual(state["yawRateDegS"], 3.)
        self.assertAlmostEqual(state["originSlipDeg"], math.degrees(math.atan2(2., 10.)))
        for x in (math.nan, 0., 1200.):
            actor.tf.location.x = x
            with self.assertRaises(RuntimeError):
                bench.kinematics(actor, None)

    def test_memory_gate_needs_both_reserves(self):
        for physical, commit in ((7.99, 20), (12, 9.99), (8, 10)):
            report = {}
            memory = dict(physicalBytes=int(physical*2**30), commitAvailableBytes=int(commit*2**30))
            with patch.object(bench.host, "available_memory", return_value=memory):
                if physical < 8 or commit < 10:
                    with self.assertRaises(RuntimeError):
                        bench.preflight(report)
                else:
                    bench.preflight(report)
            self.assertEqual(report["preflight"]["minPhysicalGiB"], 8)

    def test_isolated_process_exception_cleans_only_the_fake_child(self):
        child = Mock(pid=57)
        child.poll.return_value = None
        child.terminate.side_effect = lambda: setattr(child.poll, "return_value", 0)
        initial = World(11)
        self.client.set_timeout = Mock()
        self.client.generate_opendrive_world = Mock(return_value=self.world)
        report = {"resourceGuard": {}}
        listeners = lambda ports: {p: {1} if p in bench.LIVE else {57} if child.poll() is None else set()
                                   for p in ports}
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            with (patch.object(bench, "sys", NS(platform="win32")),
                  patch.dict(sys.modules, {"carla": SDK}),
                  patch.object(bench, "version", return_value="1.0"),
                  patch.object(bench.host, "listener_pids", side_effect=listeners),
                  patch.object(bench.host, "require_available"),
                  patch.object(bench.host, "wait_for_child", return_value=(self.client, initial, "1.0")),
                  patch.object(bench, "preflight"),
                  patch.object(bench, "Thread"),
                  patch.object(bench.subprocess, "CREATE_NO_WINDOW", 0, create=True),
                  patch.object(bench.subprocess, "Popen", return_value=child) as launch):
                with self.assertRaisesRegex(ValueError, "fixture exception"):
                    with bench.isolated(tmp, self.ports[0], report) as rig:
                        self.assertEqual(rig.world.id, 22)
                        raise ValueError("fixture exception")
                self.assertIn("-NullRHI", launch.call_args.args[0])
                child.terminate.assert_called_once()
                child.wait.assert_called_once()
                self.assertTrue(report["portsReleased"] and report["liveListenersUnchanged"])
