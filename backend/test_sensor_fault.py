"""Real loopback algorithm transport with explicitly isolated synthetic native input."""
import hashlib
import os
import struct
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from backend import test_native_scene as native
from backend import test_sensor_algorithm as transport
from backend.application.runtime.execution_kernel import ExecutionNotApplied
from backend.application.runtime.native_scene import _hash, NATIVE_SCHEMA
from backend.application.runtime.sensor_algorithm import LiveSensorFrames, SAFE_STOP_CONTROL
from backend.application.runtime.sensor_fault import prepare_fault


def plan(effect="failure", kind="lidar", **extra):
    return {"schemaVersion": "aw-hil.sensor-fault/1", "kind": kind, "effect": effect,
            "startStep": 1, "length": 1, **extra}


def fault(config, *, digest=None, kinds=("lidar", "radar")):
    return prepare_fault({"sensorFaultHash": digest or _hash(config)},
                         {"sensorFault": config, "snapshot": {"schemaVersion": NATIVE_SCHEMA,
                             "map": {"opendriveSha256": "b" * 64}}}, kinds)


class FaultTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS": "1"}))

    def test_off_switch_unsupported_effect_and_version_drift_fail_closed(self):
        for invalid in (plan("freeze"), plan("drop", length=2), plan("delay"), plan("range"), plan("occlusion", halfAngleDeg=0),
                        plan("delay", delayMs=True), plan("delay", delayMs=41), plan("distortion", rangeScale=1.),
                        plan("soiling", transmission=1), plan("soiling", "radar", transmission=.5),
                        plan("range", maxRangeM=True), plan("failure", startStep=True), plan(kind="camera"), plan(extra=2)):
            with self.subTest(invalid=invalid), self.assertRaises(ExecutionNotApplied):
                fault(invalid)
        with self.assertRaises(ExecutionNotApplied):
            fault(plan(), digest="0" * 64)
        with self.assertRaises(ExecutionNotApplied):
            fault(plan(), kinds=("radar",))
        with patch.dict(os.environ, {"AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS": "0"}), self.assertRaises(ExecutionNotApplied):
            fault(plan())

    def test_injected_drop_or_failure_intercepts_before_transport_and_applies_brake(self):
        for effect in ("drop", "failure"):
            with self.subTest(effect=effect):
                env = native.NativeSceneTests()
                env.setUp()
                live = LiveSensorFrames()
                env.provider = env.make_provider(live_sensor_frames=live)
                env.world.get_map = lambda: NS(name="Town", to_opendrive=lambda: "<OpenDRIVE/>")
                actor = env.runtime["sensors"]["lidar"]
                actor.is_listening = True
                endpoint = "http://127.0.0.1:1/not-called"
                env.algorithm.update(type="control", protocol="http", params={
                    "runtime": "carla-sensor-rest/v1", "endpoint": endpoint, "sensors": ["lidar"]})
                snapshot = env.captured()["snapshot"]
                config = plan(effect)
                env.binding = {**env.bound(snapshot), "sensorFaultHash": _hash(config)}
                env.ticket = env.gate.claim("native-platform-record")
                payload = {"snapshot": snapshot, "snapshotHash": _hash(snapshot), "algorithmSnapshot": env.algorithm,
                           "controlPolicy": "external-step", "mode": "bind-existing", "sensorFault": config}
                with patch.dict(os.environ, {"AW_HIL_SENSOR_ALGORITHM_ENDPOINTS": endpoint}):
                    env.action("initialize", payload)
                env.action("start")
                primed = env.action("advance")
                self.assertEqual(primed["algorithmStep"]["observation"]["sensorAlgorithm"], {"state": "priming"})
                identity = (str(env.world.id), actor.id, env.ego.id, 3)
                raw = bytes(range(16))
                self.assertTrue(transport.ingest(live, "lidar", identity=identity, frame=env.world.frame,
                                                 timestamp=env.world.sim, raw=raw))
                with patch.object(env.provider._sensor_algorithm, "_send") as send:
                    result = env.action("advance")
                    send.assert_not_called()
                evidence = result["algorithmStep"]["observation"]["sensorAlgorithm"]
                self.assertEqual(evidence["reason"], "injected-" + effect)
                self.assertEqual(evidence["fault"]["original"]["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertIsNone(evidence["fault"]["injected"])
                self.assertEqual(vars(env.ego.controls[-1]), SAFE_STOP_CONTROL)
                self.assertEqual(result["recordedFrame"]["control"], {"source": "algorithm", **SAFE_STOP_CONTROL})
                with self.assertRaises(ExecutionNotApplied):
                    env.action("advance")
                env.action("stop")
                self.assertEqual(env.world.ticks, 2)

    def test_filtered_payload_crosses_real_wire_without_changing_original_or_other_sensor(self):
        fixture = transport.SensorAlgorithmTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        algorithm = fixture.algorithm()
        near = struct.pack("<ffff", 1., 0., 0., 1.)
        far = struct.pack("<ffff", 0., 1., .4, 9.)
        for kind in ("lidar", "radar"):
            self.assertTrue(transport.ingest(fixture.buffer, kind, frame=101, timestamp=10.05, raw=near + far))
        with patch.object(transport.runtime, "STEP_BUDGET_SEC", .5):
            for config, expected in ((plan("range", maxRangeM=1.01), near),
                                     (plan("occlusion", halfAngleDeg=10), far),
                                     (plan("soiling", transmission=.5), struct.pack("<8f", 1, 0, 0, .5, 0, 1, .4, 4.5)),
                                     (plan("distortion", rangeScale=.5), struct.pack("<8f", .5, 0, 0, 1, 0, .5, .2, 9)),
                                     (plan("distortion", "radar", rangeScale=1.5), struct.pack("<8f", 1, 0, 0, 1.5, 0, 1, .4, 13.5)),
                                     (plan("range", "radar", maxRangeM=2), near)):
                with self.subTest(config=config):
                    algorithm.fault = fault(config)
                    algorithm.fault.origin = 100
                    result = algorithm.step(101, 10.05, transport.ego())
                    evidence = result["observation"]["sensorAlgorithm"]
                    self.assertEqual(evidence["state"], "applied")
                    event = evidence["fault"]
                    self.assertEqual(event["original"]["sha256"], hashlib.sha256(near + far).hexdigest())
                    self.assertEqual(event["injected"]["sha256"], hashlib.sha256(expected).hexdigest())
                    self.assertEqual(event["step"], 1)
                    self.assertEqual(event["planSha256"], _hash(config))
                    header, raw = fixture.received[-1][2:]
                    self.assertEqual(raw, expected + near + far if config["kind"] == "lidar" else near + far + expected)
                    self.assertIn(event["injected"], header["sensors"])
            fixture.response = lambda _: b"{}"
            invalid = algorithm.step(101, 10.05, transport.ego())
            self.assertEqual(invalid["observation"]["sensorAlgorithm"]["state"], "safe-stop")
            self.assertEqual(invalid["observation"]["sensorAlgorithm"]["fault"], event)
        self.assertTrue(all(p.payload == near + far for p in fixture.buffer.collect(101, 10.05, time.perf_counter() + .2)))

    def test_freeze_holds_only_previous_measurement_and_releases_it(self):
        fixture = transport.SensorAlgorithmTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        algorithm = fixture.algorithm()
        algorithm.fault = fault(plan("freeze", startStep=2, length=2))
        algorithm.fault.origin = 100
        for n in range(1, 5):
            frame, timestamp = 100 + n, 10 + .05 * n
            for kind in ("lidar", "radar"):
                self.assertTrue(transport.ingest(fixture.buffer, kind, frame=frame, timestamp=timestamp,
                                                 raw=bytes([n]) * 16))
            packets = fixture.buffer.collect(frame, timestamp, time.perf_counter() + .1)
            sent, event = algorithm.fault.inject(frame, packets, deadline=time.perf_counter() + .05)
            self.assertEqual(sent[1], packets[1])
            if n in (2, 3):
                self.assertEqual(sent[0].payload, bytes([1]) * 16)
                self.assertEqual(event["source"]["frame"], 101)
                self.assertEqual(event["injected"]["frame"], frame)
            else:
                self.assertIsNone(event)
                self.assertEqual(sent, packets)
        self.assertIsNone(algorithm.fault.held)

    def test_delay_stops_at_deadline_without_sending_stale_data(self):
        fixture = transport.SensorAlgorithmTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        algorithm = fixture.algorithm()
        algorithm.fault = fault(plan("delay", delayMs=40))
        algorithm.fault.origin = 100
        for kind in ("lidar", "radar"):
            self.assertTrue(transport.ingest(fixture.buffer, kind, frame=101, timestamp=10.05, raw=bytes(16)))
        with patch.object(transport.runtime, "STEP_BUDGET_SEC", .01), patch.object(algorithm, "_send") as send:
            result = algorithm.step(101, 10.05, transport.ego())
            send.assert_not_called()
        evidence = result["observation"]["sensorAlgorithm"]
        self.assertEqual(evidence["reason"], "sensor-deadline-expired")
        self.assertEqual(result["control"], SAFE_STOP_CONTROL)
        self.assertLessEqual(evidence["fault"]["actualDelayMs"], result["timing"]["requestBuildMs"])
