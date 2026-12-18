"""Isolated gateway tests with synthetic kinematics. No native accuracy claim."""
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from backend import test_native_scene as fixtures
from backend import test_native_dynamics as dynamics
from backend.application.runtime.brake_pad import TRACK, TRACK_SHA256
from backend.application.runtime.collision_evidence import CollisionEvidence
from backend.application.runtime.emergency_stop import RUNTIME, MAX_STEPS, DT
from backend.application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied


def fixture(version="0.9.16", x=20., **provider_options):
    env = fixtures.NativeSceneTests()
    env.setUp()
    ego, world = env.ego, env.world
    env.algorithm = {"id": "native-pid", "version": 1, "type": "control", "protocol": "none",
                     "params": {"runtime": RUNTIME, "targetSpeedKmh": 60, "maxSteps": MAX_STEPS}}
    env.runtime["client"] = NS(get_server_version=lambda: version, get_client_version=lambda: version)
    env.sensor = NS(id=45, parent=ego, type_id="sensor.other.collision", is_alive=True, is_listening=True)
    env.runtime["collisionSensor"] = env.sensor
    env.source = (id(world), id(ego), id(env.sensor), world.id, ego.id, object())
    env.collision = CollisionEvidence()
    env.actors = [ego]
    world.get_map = lambda: NS(name="OpenDriveMap", to_opendrive=lambda: TRACK)
    world.get_actors = lambda: list(env.actors)
    ego.pose = NS(location=NS(x=x, y=.5, z=.01), rotation=NS(yaw=0., pitch=0., roll=0.))
    ego.is_active = True
    ego.speed = ego.accel = 0.
    ego.get_transform = lambda: deepcopy(ego.pose)
    ego.set_transform = lambda p: setattr(ego, "pose", deepcopy(p))
    ego.get_control = lambda: NS(**{"reverse": False, "hand_brake": False, "manual_gear_shift": False,
                                    "gear": 0, **vars(ego.controls[-1])})
    native = NS(command=NS(ApplyVehicleControl=lambda actor_id, ctrl: (actor_id, ctrl)))
    env.batches = []
    def batch(commands, tick):
        if tick or len(commands) != 1 or commands[0][0] != ego.id:
            raise AssertionError("One non-ticking ego command required")
        env.batches.append(world.frame)
        ego.apply_control(commands[0][1])
        return [NS(error="")]
    env.provider = env.make_provider(collision_evidence=env.collision, read_collision_source=lambda: env.source,
                                     traffic_backend=lambda: (native, batch), **provider_options)
    def snapshot():
        pose, v, a = ego.get_transform(), ego.speed, ego.accel
        actor = NS(id=ego.id, get_transform=lambda: pose, get_velocity=lambda: NS(x=v, y=0., z=0.),
                   get_acceleration=lambda: NS(x=a, y=0., z=0.),
                   get_angular_velocity=lambda: NS(x=0., y=0., z=0.))
        return NS(frame=world.frame, timestamp=NS(elapsed_seconds=world.sim),
                  find=lambda actor_id: actor if actor_id == ego.id else None)
    original = world.tick
    def tick():
        command = ego.controls[-1]
        updated = max(0., ego.speed + DT * (6 * command.throttle - 1 - 9 * command.brake))
        ego.accel, ego.speed = (updated - ego.speed) / DT, updated
        ego.pose.location.x += DT * updated
        return original()
    world.get_snapshot, world.tick = snapshot, tick
    return env


def running(**kwargs):
    env = fixture(**kwargs)
    env.ready = env.initialize(env.captured()["snapshot"])
    env.start = env.action("start")
    return env


def with_dynamics(env=None):
    env = env or fixture(version="1.0", x=100.)
    env.physics = dynamics.DynamicsActor()
    env.ego.get_physics_control = env.physics.get_physics_control
    env.ego.apply_physics_control = env.physics.apply_physics_control
    scene = env.captured()["snapshot"]
    params = {"massKg": 1620., "dragCoefficient": .28}
    if env.runtime["client"].get_server_version() == "0.9.16":
        del params["dragCoefficient"]
    resource = dynamics.v2_resource(params)
    env.binding = {**env.bound(scene), "dynamicsResourceHash": fixtures._hash(resource)}
    env.ticket = env.gate.claim("native-platform-record")
    env.ready = env.action("initialize", {
        "mode": "bind-existing", "snapshot": scene, "snapshotHash": env.binding["sceneSnapshotHash"],
        "algorithmSnapshot": env.algorithm, "controlPolicy": "external-step",
        "dynamicsResource": resource, "dynamicsPreparation": "owned-braked-frames/v1"})
    env.start = env.action("start")
    return env


class EmergencyStopTests(unittest.TestCase):
    def archive_trial(self, version="1.0"):
        archive = NS(begin=Mock(return_value=True), confirm=Mock(), issue=None,
                     finish=Mock(return_value={"status": "partial"}))
        archive.advance_error = Mock(side_effect=lambda run_id: archive.issue)
        return with_dynamics(fixture(version, raw_sensor_archive=archive)), archive

    def test_known_archive_fault_blocks_braking_advance_before_write_and_allows_restore(self):
        for code in ("raw_sensor_archive_overloaded", "raw_sensor_archive_capacity",
                     "raw_sensor_archive_write_failed", "raw_sensor_archive_invalid_sample",
                     "raw_sensor_archive_unavailable"):
            with self.subTest(code=code):
                env, archive = self.archive_trial()
                archive.issue = code
                before = list(env.batches)
                with self.assertRaises(ExecutionNotApplied) as rejected:
                    env.action("advance")
                self.assertEqual(rejected.exception.code, code)
                archive.advance_error.assert_called_once_with(env.binding["runId"])
                self.assertTrue(env.provider.algorithm_stop_required)
                self.assertEqual(env.world.frame, env.start["frame"])
                self.assertEqual(env.batches, before)
                archive.confirm.assert_not_called()
                self.assertEqual(env.action("stop")["dynamicsReceipt"]["state"], "restored")
                archive.finish.assert_called_once_with(timeout=.75)

    def test_archive_failure_during_algorithm_is_checked_again_before_dispatch(self):
        env, archive = self.archive_trial()
        def actors():
            archive.issue = "raw_sensor_archive_capacity"
            return list(env.actors)
        env.world.get_actors = actors
        before = list(env.batches)
        with self.assertRaises(ExecutionNotApplied) as rejected:
            env.action("advance")
        self.assertEqual(rejected.exception.code, archive.issue)
        self.assertEqual((env.world.frame, env.batches), (env.start["frame"], before))
        self.assertTrue(env.provider.algorithm_stop_required)
        self.assertEqual(env.action("stop")["state"], "STOPPED")

    def test_brake_trial_cannot_drive_or_finish_another_runs_unarmed_writer(self):
        archive = Mock()
        archive.begin.return_value = False
        env = with_dynamics(fixture("1.0", raw_sensor_archive=archive))
        self.assertFalse(env.start["rawSensorArchiveArmed"])
        with self.assertRaises(ExecutionNotApplied) as rejected:
            env.action("advance")
        self.assertEqual(rejected.exception.code, "raw_sensor_begin_failed")
        self.assertEqual(env.world.frame, env.start["frame"])
        self.assertEqual(env.action("stop")["rawSensorArchiveError"], "raw_sensor_begin_failed")
        archive.advance_error.assert_not_called()
        archive.confirm.assert_not_called()
        archive.finish.assert_not_called()

    def test_archive_observation_exception_after_tick_never_loses_native_receipt(self):
        for operation, code in (("confirm", "raw_sensor_confirm_failed"),
                                ("advance_error", "raw_sensor_archive_unavailable")):
            with self.subTest(operation=operation):
                env, archive = self.archive_trial()
                def fail_after_tick(*args, **kwargs):
                    if env.world.frame > env.start["frame"]:
                        raise OSError("unavailable")
                getattr(archive, operation).side_effect = fail_after_tick
                with self.assertLogs("backend.application.runtime.carla_runtime_provider", "ERROR"):
                    result = env.action("advance")
                point = result["algorithmStep"]["observation"]["emergencyStop"]
                self.assertEqual((point["phase"], point["reason"]), ("safe-stop", code))
                self.assertEqual(result["recordedFrame"]["frame"], env.start["frame"] + 1)
                self.assertEqual(env.ego.controls[-1].brake, 1.)
                self.assertEqual(env.action("stop")["state"], "STOPPED")
                archive.finish.assert_called_once_with(timeout=.75)

    def test_archive_overload_after_tick_keeps_actual_frame_and_blocks_retry(self):
        for version in ("0.9.16", "1.0"):
            with self.subTest(version=version):
                env, archive = self.archive_trial(version)
                archive.confirm.side_effect = lambda *a, **kw: setattr(archive, "issue", "raw_sensor_archive_overloaded")
                start = env.world.frame
                result = env.action("advance")
                point = result["algorithmStep"]["observation"]["emergencyStop"]
                self.assertEqual((point["phase"], point["reason"]), ("safe-stop", archive.issue))
                requested = result["algorithmStep"]["control"]
                self.assertGreater(requested["throttle"], 0.)
                self.assertEqual(point["confirmedControl"], requested)
                self.assertEqual(result["recordedFrame"]["control"], {"source": "algorithm", **requested})
                self.assertEqual(result["recordedFrame"]["frame"], start + 1)
                archive.confirm.assert_called_once_with(start + 1, simulation_time=result["simulationTime"])
                self.assertEqual(env.batches[-2:], [start, start + 1])
                self.assertEqual(env.ego.controls[-1].brake, 1.)
                self.assertTrue(env.provider.algorithm_stop_required)
                before = list(env.batches)
                with self.assertRaises(ExecutionNotApplied):
                    env.action("advance")
                self.assertEqual((env.world.frame, env.batches), (start + 1, before))
                stop = env.action("stop")
                self.assertEqual((stop["state"], stop["frame"]), ("STOPPED", start + 1))
                self.assertEqual(stop["rawSensorArchive"], archive.finish.return_value)
                archive.finish.assert_called_once_with(timeout=.75)

    def test_archive_fault_does_not_replace_prior_control_mismatch(self):
        env, archive = self.archive_trial()
        archive.confirm.side_effect = lambda *a, **kw: setattr(archive, "issue", "raw_sensor_archive_write_failed")
        original = env.ego.get_control
        with patch.object(env.ego, "get_control", side_effect=lambda: NS(**{**vars(original()), "brake": .5})):
            result = env.action("advance")
        point = result["algorithmStep"]["observation"]["emergencyStop"]
        self.assertEqual((point["phase"], point["reason"]), ("safe-stop", "native-control-unconfirmed"))
        self.assertEqual(env.action("stop")["state"], "STOPPED")

    def test_provider_timing_accounts_for_each_brake_stage_without_repeating_native_io(self):
        for version in ("1.0", "0.9.16"):
            with self.subTest(version=version):
                # Only the named operations move this test clock. Their distinct
                # costs detect misplaced marks even when the total is correct.
                elapsed_ms = 0
                clock = NS(perf_counter=lambda: elapsed_ms / 1000)
                archive = NS(begin=lambda *a, **kw: True, confirm=lambda *a, **kw: None,
                             finish=lambda **kw: {})
                env = with_dynamics(fixture(version, raw_sensor_archive=archive, monotonic=clock.perf_counter))
                for receipt in (env.ready, env.start):
                    self.assertNotIn("providerTimingMs", receipt)
                costs = [(env.world, "get_settings", 1), (env.world, "get_snapshot", 2),
                         (env.world, "get_actors", 3), (env.ego, "apply_control", 4),
                         (env.collision, "admit_tick", 5), (env.world, "tick", 6),
                         (env.collision, "confirm_tick", 7), (archive, "confirm", 8),
                         (env.ego, "get_control", 9), (env.provider._simulation, "observe", 10)]

                def measured(operation, cost):
                    def run(*args, **kwargs):
                        nonlocal elapsed_ms
                        elapsed_ms += cost
                        return operation(*args, **kwargs)
                    return run

                before = len(env.batches)
                with ExitStack() as stack:
                    stack.enter_context(patch("backend.application.runtime.carla_runtime_provider.time", clock))
                    calls = [stack.enter_context(patch.object(obj, key, side_effect=measured(getattr(obj, key), cost)))
                             for obj, key, cost in costs]
                    result = env.action("advance")
                self.assertEqual([call.call_count for call in calls], [2, 3, 1, 1, 1, 1, 1, 1, 1, 1])
                self.assertEqual(env.batches[before:], [env.start["frame"]])
                calls[7].assert_called_once_with(result["frame"], simulation_time=result["simulationTime"])
                self.assertAlmostEqual(result["recordedFrame"]["wallStepMs"], 8.)
                self.assertNotIn("providerTimingMs", result["recordedFrame"])
                self.assertEqual(set(result["algorithmStep"]["timing"]), {"acquisitionMs", "decisionMs", "totalMs"})
                self.assertNotIn("providerTimingMs", env.action("stop"))
                self.assertEqual(result["providerTimingMs"], {
                    "admissionAndSettingsMs": 1., "inputSnapshotMs": 2., "algorithmMs": 3.,
                    "preWriteChecksMs": 3., "applyControlAndGuardMs": 4., "beforeTickMs": 5.,
                    "tickAndSnapshotMs": 8., "sensorConfirmationMs": 15., "readbackMs": 9.,
                    "resultMs": 10., "totalMs": 60.})

    def test_v2_preparation_and_restore_are_outside_business_steps(self):
        env = with_dynamics()
        self.assertEqual(env.ready["emergencyStopPreparation"]["preparationFrames"], [101, 102])
        dynamics_start = env.ready["dynamicsReceipt"]
        self.assertEqual([r["frame"] for r in dynamics_start["preparationFrames"]], [103, 104])
        self.assertEqual(dynamics_start["readbackParams"], {"massKg": 1620., "dragCoefficient": .28})
        self.assertEqual(env.start["frame"], 104)
        result = env.action("advance")
        self.assertEqual(result["frame"], 105)
        stop = env.action("stop")
        dynamics_end = stop["dynamicsReceipt"]
        self.assertEqual(dynamics_end["state"], "restored")
        self.assertEqual(dynamics_end["readbackParams"], dynamics_start["beforeParams"])
        self.assertEqual([r["frame"] for r in dynamics_end["preparationFrames"]], [106, 107])
        self.assertEqual((stop["frame"], stop["collisionEvidence"]["endFrame"]), (105, 105))
        self.assertFalse(env.world.settings.synchronous_mode)

    def test_dynamics_write_is_armed_by_stationary_neutral_hold(self):
        env = with_dynamics()
        self.assertEqual(env.ready["emergencyStopPreparation"]["preparationFrames"], [101, 102])
        neutral = vars(env.ego.controls[1])
        self.assertEqual((neutral["brake"], neutral["gear"], neutral["manual_gear_shift"]), (1., 0, True))
        self.assertFalse(env.ego.get_control().manual_gear_shift)
        self.assertEqual(env.ego.get_control().brake, 1.)
        self.assertEqual(env.ready["emergencyStopPreparation"]["neutralHoldFrame"], 102)
        self.assertEqual(env.action("advance")["frame"], 105)
        at_stop = len(env.ego.controls)
        self.assertGreater(env.ego.speed, .1)
        env.action("stop")
        self.assertFalse(any(getattr(c, "manual_gear_shift", False) for c in env.ego.controls[at_stop:]))

    def test_no_neutral_without_dynamics_or_with_legacy_engine(self):
        for env in (running(version="1.0"), with_dynamics(fixture(version="0.9.16"))):
            self.assertFalse(any(getattr(c, "manual_gear_shift", False) for c in env.ego.controls))
            env.action("stop")

    def test_wrong_neutral_readback_rolls_back_before_dynamics_write(self):
        env = fixture(version="1.0")
        native = env.ego.get_control
        def mismatch():
            actual = native()
            if actual.manual_gear_shift:
                actual.gear = 1
            return actual
        env.ego.get_control = mismatch
        with self.assertRaises(ExecutionNotApplied) as failure:
            with_dynamics(env)
        self.assertEqual(failure.exception.preparation["checks"][0]["field"], "neutralControl")
        self.assertFalse(env.physics.writes)
        self.assertFalse(env.ego.get_control().manual_gear_shift)
        self.assertFalse(env.provider.has_active_settings)

    def test_stopped_restore_does_not_rely_on_unticked_control_readback(self):
        env = with_dynamics()
        get = env.ego.get_control
        env.ego.get_control = lambda: NS(**{**vars(get()), "manual_gear_shift": False})
        frame = env.world.frame
        env.action("stop")
        self.assertEqual(env.world.frame, frame + 2)
        self.assertTrue(env.ego.controls[-4].manual_gear_shift)
        self.assertFalse(env.ego.get_control().manual_gear_shift)
        self.assertFalse(env.provider.has_active_settings)

    def test_drift_after_a_decision_prevents_retry_and_remains_restorable(self):
        env = with_dynamics()
        env.physics.store.drag_coefficient = .31
        for _ in range(2):
            with self.assertRaises(ExecutionNotApplied):
                env.action("advance")
        self.assertTrue(env.provider.algorithm_stop_required)
        self.assertEqual(env.world.frame, 104)
        stop = env.action("stop")["dynamicsReceipt"]
        self.assertEqual(stop["state"], "restored")
        self.assertTrue(stop["driftDetected"])
        self.assertEqual(stop["readbackParams"]["dragCoefficient"], .3)

    def test_callback_keeps_the_confirmed_frame_but_requires_stop(self):
        env = running()
        advance = env.world.tick
        def tick_with_contact():
            frame = advance()
            event = NS(frame=frame, timestamp=env.world.sim, actor=env.ego,
                       other_actor=NS(id=90, type_id="static.wall"),
                       normal_impulse=NS(x=2., y=.75, z=0.))
            self.assertTrue(env.collision.observe(event, env.source))
            return frame
        env.world.tick = tick_with_contact
        result = env.action("advance")
        self.assertEqual(result["frame"], 103)
        self.assertTrue(result["collisionStopRequired"])
        self.assertEqual(env.ego.controls[-1].brake, 1.)
        with self.assertRaises(ExecutionNotApplied):
            env.action("advance")
        event, = env.action("stop")["collisionEvidence"]["events"]
        self.assertEqual((event["frame"], event["otherActorId"]), (103, 90))

    def test_control_timing_distance_and_terminal_gate_both_sdks(self):
        for version in ("1.0", "0.9.16"):
            with self.subTest(sdk=version):
                env = running(version=version, x=115.)
                self.assertTrue(env.provider.capabilities()["emergencyStop60"])
                prep = env.ready["emergencyStopPreparation"]
                self.assertEqual(prep["preparationFrames"], [101, 102])
                self.assertEqual(prep["x"], 20.)
                self.assertEqual(env.start["collisionSensorId"], 45)
                data = []
                for i in range(MAX_STEPS):
                    prev = env.ego.speed
                    result = env.action("advance")
                    step = result["algorithmStep"]
                    obs, control = step["observation"], step["control"]
                    point = obs["emergencyStop"]
                    self.assertEqual(obs["frame"], i + 102)
                    self.assertEqual(result["recordedFrame"]["frame"], obs["frame"] + 1)
                    self.assertEqual(result["recordedFrame"]["ego"]["vx"], env.ego.speed)
                    self.assertEqual(point["speedMps"], prev)
                    self.assertEqual(point["confirmedControl"], control)
                    self.assertEqual(point["serverVersion"], version)
                    self.assertEqual(point["clientVersion"], version)
                    self.assertLessEqual(control["throttle"], .85)
                    self.assertNotEqual(point["phase"], "safe-stop")
                    data.append(point)
                    if point["phase"] == "stopped":
                        break
                self.assertEqual(point["phase"], "stopped")
                trigger = point["triggerFrame"] - 102
                stop = point["stopFrame"] - 102
                self.assertTrue(all(abs(p["speedMps"] * 3.6 - 60) <= .5 for p in data[trigger-10:trigger+1]))
                self.assertEqual([p["phase"] for p in data[trigger-10:trigger]], ["stabilize"] * 10)
                self.assertTrue(all(p["requestedBrake"] == 1. for p in data[trigger:]))
                self.assertEqual(data[trigger]["modelPressureKPa"], 0.)
                self.assertAlmostEqual(data[trigger+1]["confirmedControl"]["brake"], 0.)
                self.assertAlmostEqual(data[trigger+2]["confirmedControl"]["brake"], .3)
                self.assertAlmostEqual(data[trigger+2]["modelPressureKPa"], 3000.)
                self.assertEqual(len(data) - stop, 11)
                self.assertAlmostEqual(point["brakeDistanceM"], data[stop]["x"] - data[trigger]["x"])
                self.assertGreater(point["brakeDistanceM"], 0.)
                self.assertTrue(env.provider.algorithm_stop_required)
                with self.assertRaises(ExecutionNotApplied):
                    env.action("advance")
                self.assertEqual(env.world.ticks, len(data) + 2)
                self.assertEqual(env.batches, list(range(100, env.world.frame)))
                stopped = env.action("stop")
                self.assertEqual(stopped["frame"], result["frame"])
                self.assertEqual(env.ego.controls[-1].brake, 1.)
                self.assertFalse(env.provider.has_active_settings)
                self.assertFalse(env.world.settings.synchronous_mode)

    def test_invalid_admission_preserves_world(self):
        for mutate in (
            lambda e: e.algorithm["params"].update(targetSpeedKmh=60.),
            lambda e: e.algorithm["params"].update(maxSteps=241),
            lambda e: e.algorithm["params"].update(gain=1.),
            lambda e: e.algorithm.update(protocol="rest"),
            lambda e: e.algorithm.update(version=2),
            lambda e: setattr(e.world, "get_map", lambda: NS(name="OpenDriveMap", to_opendrive=lambda: TRACK + " ")),
            lambda e: setattr(e.ego, "type_id", "vehicle.audi.a2"),
            lambda e: setattr(e.ego, "speed", .1),
            lambda e: setattr(e.ego.pose.rotation, "yaw", 80.),
            lambda e: setattr(e.ego.pose.location, "x", 500.),
            lambda e: e.actors.append(NS(id=52, type_id="vehicle.audi.a2")),
            lambda e: e.actors.append(NS(id=53, type_id="walker.pedestrian.001")),
            lambda e: setattr(e.sensor, "is_listening", False),
            lambda e: setattr(e.runtime["client"], "get_server_version", lambda: "1.0"),
            lambda e: e.runtime.pop("client"),
        ):
            env = fixture()
            with self.subTest(case=mutate.__code__.co_firstlineno):
                mutate(env)
                with self.assertRaises(ExecutionNotApplied):
                    env.initialize(env.captured()["snapshot"])
                self.assertEqual((env.world.ticks, env.ego.controls, env.world.applied), (0, [], []))

    def test_no_pause_or_external_override(self):
        env = running()
        with self.assertRaises(ExecutionNotApplied):
            env.action("pause")
        with self.assertRaises(ExecutionNotApplied):
            env.action("advance", {"control": {"throttle": .1, "steer": 0., "brake": 0.}})
        self.assertEqual(env.world.ticks, 2)
        self.assertEqual(env.action("advance")["frame"], 103)
        env.action("stop")

    def test_monitor_loss_overspeed_and_discontinuity_bypass_actuator_and_lock(self):
        for mutate, reason in (
            (lambda e: setattr(e.sensor, "is_alive", False), "pad-or-collision-source-changed"),
            (lambda e: e.actors.append(NS(type_id="static.prop.box")), "pad-or-collision-source-changed"),
            (lambda e: setattr(e.ego, "speed", 19.), "speed-out-of-bounds"),
            (lambda e: setattr(e.ego.pose.location, "x", 42.), "discontinuous-motion"),
            (lambda e: setattr(e.ego, "speed", float("nan")), "invalid-ego-or-out-of-bounds"),
        ):
            with self.subTest(reason=reason):
                env = running()
                env.action("advance")
                mutate(env)
                step = env.action("advance")["algorithmStep"]
                point = step["observation"]["emergencyStop"]
                self.assertEqual((point["phase"], point["reason"]), ("safe-stop", reason))
                self.assertIsNone(point["modelPressureKPa"])
                self.assertEqual(step["control"], {"brake": 1., "steer": 0., "throttle": 0.})
                self.assertTrue(env.provider.algorithm_stop_required)
                with self.assertRaises(ExecutionNotApplied):
                    env.action("advance")
                env.action("stop")

    def test_readback_mismatch_is_preserved_and_emergency_brake_sent_without_extra_tick(self):
        env = running()
        env.ego.get_control = lambda: NS(throttle=.01, steer=0., brake=0., reverse=False, hand_brake=False)
        point = env.action("advance")["algorithmStep"]["observation"]["emergencyStop"]
        self.assertEqual(point["reason"], "native-control-unconfirmed")
        self.assertEqual(point["confirmedControl"]["throttle"], .01)
        self.assertTrue(env.provider.algorithm_stop_required)
        self.assertEqual(env.ego.controls[-1].brake, 1.)
        self.assertEqual(env.world.ticks, 3)
        env.action("stop")

    def test_no_progress_is_bounded(self):
        env = running()
        # Isolate the overall trial deadline from the earlier launch guard.
        # The car starts moving but never attains the requested 60 km/h.
        def crawl():
            env.ego.speed = .2
            env.ego.pose.location.x += DT * env.ego.speed
            return fixtures.World.tick(env.world)
        env.world.tick = crawl
        for _ in range(MAX_STEPS):
            point = env.action("advance")["algorithmStep"]["observation"]["emergencyStop"]
        self.assertEqual((point["phase"], point["reason"]), ("safe-stop", "step-limit"))
        self.assertIsNone(point["triggerFrame"])
        self.assertTrue(env.provider.algorithm_stop_required)
        self.assertEqual(env.ego.controls[-1].brake, 1.)
        env.action("stop")

    def test_launch_requires_forward_motion_after_confirmed_throttle(self):
        for version in ("1.0", "0.9.16"):
            with self.subTest(sdk=version):
                env = running(version=version, x=90.)
                env.world.tick = lambda: fixtures.World.tick(env.world)
                for _ in range(round(.5 / DT)):
                    point = env.action("advance")["algorithmStep"]["observation"]["emergencyStop"]
                    self.assertGreater(point["confirmedControl"]["throttle"], 0.)
                    self.assertEqual(point["confirmedControl"]["brake"], 0.)
                step = env.action("advance")["algorithmStep"]
                point = step["observation"]["emergencyStop"]
                self.assertEqual(point["phase"], "safe-stop")
                self.assertIn("起步", point["reason"])
                self.assertEqual(point["startCheck"]["observed"], 0.)
                self.assertEqual(point["startCheck"]["requested"], {"vxMpsAbove": .1})
                self.assertEqual(point["startCheck"]["throttleFrames"], 10)
                self.assertEqual(point["startCheck"]["lastControl"]["throttle"], .85)
                self.assertEqual(point["confirmedControl"], {"throttle": 0., "steer": 0., "brake": 1.})
                self.assertIsNone(point["modelPressureKPa"])
                self.assertTrue(env.provider.algorithm_stop_required)
                with self.assertRaises(ExecutionNotApplied):
                    env.action("advance")
                env.action("stop")
                self.assertFalse(env.provider.has_active_settings)
                self.assertFalse(env.world.settings.synchronous_mode)

    def test_launch_allows_delayed_motion_and_reuses_same_actor_for_two_trials(self):
        env = fixture(version="1.0")
        actor = env.ego
        tick = env.world.tick
        snapshot = env.captured()["snapshot"]
        for _ in range(2):
            env.session["clock"].update(frame=env.world.frame, simulationTime=env.world.sim)
            env.initialize(snapshot)
            env.action("start")
            self.assertEqual(actor.controls[-1].brake, 1.)
            self.assertEqual(actor.pose.location.x, 20.)
            for index in range(MAX_STEPS):
                env.world.tick = (lambda: fixtures.World.tick(env.world)) if index < 9 else tick
                point = env.action("advance")["algorithmStep"]["observation"]["emergencyStop"]
                self.assertNotEqual(point["phase"], "safe-stop")
                if point["phase"] == "stopped":
                    break
            self.assertEqual(point["phase"], "stopped")
            self.assertGreater(point["triggerSpeedMps"], 16.)
            self.assertGreater(actor.pose.location.x, 20.)
            env.action("stop")
            env.gate.release(env.ticket)
            self.assertIs(env.ego, actor)
            self.assertFalse(env.provider.has_active_settings)

    def test_preparation_diagnostic_rejects_motion_or_inactive_actor_before_writes(self):
        for field, observed, mutate in (
            ("speedMps", .3, lambda e: setattr(e.ego, "speed", .3)),
            ("is_active", False, lambda e: setattr(e.ego, "is_active", False)),
            ("collisionMonitor", False, lambda e: setattr(e.sensor, "is_listening", False)),
        ):
            with self.subTest(field=field):
                env = fixture()
                snapshot = env.captured()["snapshot"]
                mutate(env)
                with self.assertRaises(ExecutionNotApplied) as error:
                    env.initialize(snapshot)
                check = error.exception.preparation["checks"][0]
                self.assertEqual((check["field"], check["observed"]), (field, observed))
                self.assertTrue(check["reason"])
                self.assertIsNotNone(check["requested"])
                self.assertEqual((env.world.ticks, env.ego.controls, env.world.applied), (0, [], []))

    def test_manual_shift_after_native_step_forces_stop_even_when_pedals_match(self):
        env = running()
        get = env.ego.get_control
        env.ego.get_control = lambda: NS(**{**vars(get()), "manual_gear_shift": True})
        point = env.action("advance")["algorithmStep"]["observation"]["emergencyStop"]
        self.assertEqual(point["phase"], "safe-stop")
        self.assertTrue(point["controlMismatch"]["manual_gear_shift"])
        self.assertTrue(env.provider.algorithm_stop_required)
        self.assertEqual(env.ego.controls[-1].brake, 1.)
        env.action("stop")

    def test_preparation_brake_mismatch_preserved_after_compensation(self):
        env = fixture()
        native = env.ego.get_control
        def wrong_brake_once():
            env.ego.get_control = native
            return NS(**{**vars(native()), "brake": .4})
        env.ego.get_control = wrong_brake_once
        with self.assertRaises(ExecutionNotApplied) as failure:
            env.initialize(env.captured()["snapshot"])
        self.assertEqual(failure.exception.code, "brake_preparation_rolled_back")
        detail = failure.exception.preparation["checks"][0]
        self.assertEqual(detail["field"], "holdingControl")
        self.assertEqual(detail["observed"]["brake"], .4)
        self.assertEqual(detail["requested"]["brake"], 1.)
        self.assertIn("制动", detail["reason"])
        self.assertFalse(env.provider.has_active_settings)
        self.assertFalse(env.world.settings.synchronous_mode)

    def test_rejected_reposition_restores_pose_and_existing_clock_mode(self):
        env = fixture(x=100.)
        initial = env.captured()["snapshot"]
        self.assertEqual(initial["map"]["opendriveSha256"], TRACK_SHA256)
        assign = env.ego.set_transform
        def misplace_once(target):
            assign(target)
            if target.location.x == 20.:
                env.ego.pose.location.x += .25
        env.ego.set_transform = misplace_once
        with self.assertRaises(ExecutionNotApplied) as failure:
            env.initialize(initial)
        self.assertEqual(failure.exception.code, "brake_preparation_rolled_back")
        detail = failure.exception.preparation["checks"][0]
        self.assertEqual(detail["field"], "x")
        self.assertEqual(detail["observed"], 20.25)
        self.assertEqual(detail["requested"], {"target": 20., "tolerance": .05})
        self.assertIn("复位", detail["reason"])
        self.assertEqual(env.world.ticks, 3)
        self.assertEqual(env.ego.pose.location.x, 100.)
        self.assertFalse(env.provider.has_active_settings)
        self.assertFalse(env.world.settings.synchronous_mode)

    def test_unconfirmed_preparation_brake_or_tick_keeps_ownership_for_reconciliation(self):
        for mutate in (lambda env: setattr(env.world, "fail_tick", True),
                       lambda env: setattr(env.ego, "get_control", lambda: None)):
            with self.subTest(case=mutate.__code__.co_firstlineno):
                env = fixture()
                mutate(env)
                with self.assertRaises(ExecutionError) as failure:
                    env.initialize(env.captured()["snapshot"])
                self.assertNotIsInstance(failure.exception, ExecutionNotApplied)
                self.assertTrue(env.provider.has_active_settings)
                self.assertTrue(env.world.settings.synchronous_mode)
                self.assertEqual(env.ego.controls[-1].brake, 1.)
                self.assertEqual(env.world.ticks, 1)

    def test_missing_post_tick_ego_forces_stop_without_waiting_for_next_iteration(self):
        env = running()
        advance = env.world.tick
        def tick_without_ego():
            frame = advance()
            env.ego.accel = float("nan")
            return frame
        env.world.tick = tick_without_ego
        result = env.action("advance")
        self.assertIsNone(result["recordedFrame"]["ego"])
        point = result["algorithmStep"]["observation"]["emergencyStop"]
        self.assertEqual(point["reason"], "native-ego-unconfirmed")
        self.assertEqual(env.ego.controls[-1].brake, 1.)
        self.assertTrue(env.provider.algorithm_stop_required)
        env.action("stop")

    def test_native_tick_failure_sends_compensation_and_is_never_retried(self):
        env = running()
        env.world.fail_tick = True
        with self.assertRaises((RuntimeError, ExecutionError)):
            env.action("advance")
        self.assertEqual(env.ego.controls[-1].brake, 1.)
        self.assertTrue(env.provider.algorithm_stop_required)
        with self.assertRaises(ExecutionNotApplied):
            env.action("advance")
        self.assertEqual(env.world.ticks, 3)
