"""Pure protocol and plugin arbitration checks; no sockets or CARLA writes."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest

from backend.application.runtime.braking_contract import (CONTRACT_VERSION, make_braking_output,
    validate_braking_input, validate_braking_output)
from backend.application.runtime.execution_kernel import ExecutionNotApplied
from backend.application.runtime.pid_baseline import CarlaPIDBaseline
from backend import test_pid_baseline as baseline_fixture


def request(now=100.):
    return {"schemaVersion": CONTRACT_VERSION, "requestId": "request-one", "algorithmVersionId": "algorithm@v2",
        "source": {"engine": "carla", "gatewayId": "gateway", "worldId": "13359419336507122940", "egoId": 34,
            "cameraId": 42, "runRecordId": "run", "inputSource": "native-map-and-actor-ground-truth"},
        "frame": 100, "simulationTime": 5., "observedAt": now, "deadlineAt": now + .05,
        "vehicle": {"speedMps": 2., "positionM": {"x": 1., "y": 2., "z": .2}, "headingDeg": 0.},
        "participants": [{"actorId": 88, "typeId": "walker.pedestrian.0001", "forwardM": 10., "lateralM": 0., "verticalM": 0.}],
        "trafficLightState": None, "candidateControl": {"throttle": .2, "steer": .01, "brake": 0.}, "mandatoryBrake": False, "braking": None}


class BrakingContractTests(unittest.TestCase):
    def test_valid_contract_preserves_precise_world_frame_units_and_copies(self):
        value = request()
        validated = validate_braking_input(value, now=100.)
        output = make_braking_output(validated, .4, "obstacle-ahead", now=100.)
        self.assertEqual(output["source"]["worldId"], "13359419336507122940")
        self.assertEqual(output["brake"], .4)
        self.assertEqual(output["frame"], 100)
        validated["source"]["egoId"] = 999
        self.assertEqual(value["source"]["egoId"], 34)
        output["simulationTime"] = 5  # JavaScript JSON strips the .0.
        self.assertEqual(validate_braking_output(output, value, now=100.)["simulationTime"], 5)

    def test_expired_future_or_unbounded_deadline_rejected(self):
        for observed, deadline, now in ((100., 100.05, 100.1), (100., 100., 100.), (100., 103., 100.), (101., 101.05, 100.)):
            value = request(); value.update(observedAt=observed, deadlineAt=deadline)
            with self.assertRaises(ExecutionNotApplied): validate_braking_input(value, now=now)

    def test_bad_input_unknown_fields_fake_source_invalid_units_and_duplicate_actors_rejected(self):
        mutations = [lambda v: v.update(extra=1), lambda v: v.update(frame=True),
            lambda v: v["source"].update(worldId=13359419336507122940), lambda v: v["source"].update(egoId=True),
            lambda v: v["source"].update(inputSource="sensor-prediction"), lambda v: v["source"].update(worldId="01"),
            lambda v: v["source"].update(worldId=str(2**64)), lambda v: v["vehicle"].update(speedMps=-1),
            lambda v: v["vehicle"]["positionM"].update(x=float("nan")), lambda v: v["candidateControl"].update(brake=1.1),
            lambda v: v["participants"].append(deepcopy(v["participants"][0])), lambda v: v.update(mandatoryBrake=1)]
        for mutate in mutations:
            value = request(); mutate(value)
            with self.assertRaises(ExecutionNotApplied): validate_braking_input(value, now=100.)

    def test_invalid_output_mismatched_binding_frames_and_stale_result_rejected(self):
        value = request()
        mutations = [lambda v: v.update(requestId="other"), lambda v: v.update(algorithmVersionId="algorithm@v1"),
            lambda v: v["source"].update(egoId=99), lambda v: v["source"].update(cameraId=True),
            lambda v: v.update(frame=99), lambda v: v.update(simulationTime=4.), lambda v: v.update(brake=True),
            lambda v: v.update(brake=float("inf")), lambda v: v.update(reason=""), lambda v: v.update(extra=1)]
        for mutate in mutations:
            output = make_braking_output(value, .4, "obstacle", now=100.); mutate(output)
            with self.assertRaises(ExecutionNotApplied): validate_braking_output(output, value, now=100.)
        with self.assertRaises(ExecutionNotApplied):
            validate_braking_output(make_braking_output(value, .4, "obstacle", now=100.), value, now=100.1)


class BrakingPluginArbitrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = baseline_fixture.BaselineTests(); self.fixture.setUp()

    def baseline(self, plugin, max_steps=10):
        config = baseline_fixture.configuration(); config["params"]["maxSteps"] = max_steps
        config["params"]["brakePlugin"] = {"contractVersion": CONTRACT_VERSION, "transport": "rest", "endpoint": "http://127.0.0.1:9000/brake"}
        return CarlaPIDBaseline(self.fixture.world, self.fixture.ego, config, controller_factory=self.fixture.factory, brake_plugin=plugin)

    def test_real_external_brake_is_validated_and_arbitrated_with_pid(self):
        seen = []
        def plugin(value):
            seen.append(value)
            return make_braking_output(value, .6, "external-obstacle")
        baseline = self.baseline(plugin)
        baseline.bind_execution_context({"algorithmVersionId": "external@v3", "gatewayId": "gateway", "runRecordId": "run", "source": request()["source"]})
        result = baseline.step()
        self.assertEqual(result["control"], {"throttle": 0., "steer": .01, "brake": .6})
        self.assertEqual(result["observation"]["brakePluginOutput"]["brake"], .6)
        self.assertEqual(seen[0]["algorithmVersionId"], "external@v3")
        self.assertAlmostEqual(seen[0]["deadlineAt"] - seen[0]["observedAt"], .05, delta=.00001)
        self.assertNotIn("participants", result["observation"]["brakingInput"])
        self.assertEqual(len(result["observation"]["brakingInput"]["inputHash"]), 64)

    def test_only_confirmed_control_can_be_held_then_third_timeout_stops(self):
        count = 0
        def plugin(value):
            nonlocal count
            count += 1
            if count == 1: return make_braking_output(value, .4, "external-first")
            raise TimeoutError()
        baseline = self.baseline(plugin)
        first = baseline.step(); baseline.confirm_control(first)
        for index in (1, 2):
            held = baseline.step()
            self.assertEqual(held["control"], first["control"])
            self.assertEqual(held["observation"]["brakePluginPolicy"], {"state": "hold", "reason": "external-timeout-hold-previous-confirmed-control", "consecutiveTimeouts": index})
            self.assertIsNone(held["observation"]["brakePluginOutput"])
        stopped = baseline.step()
        self.assertEqual(stopped["control"]["brake"], 1.)
        self.assertEqual(stopped["observation"]["brakePluginPolicy"]["state"], "safe-stop")

    def test_unconfirmed_or_first_timeout_never_reuses_computed_throttle(self):
        count = 0
        def plugin(value):
            nonlocal count
            count += 1
            if count == 1: return make_braking_output(value, 0., "clear")
            raise TimeoutError()
        baseline = self.baseline(plugin)
        first = baseline.step()
        self.assertEqual(first["control"]["throttle"], .2)
        stopped = baseline.step()
        self.assertEqual(stopped["control"], {"throttle": 0., "steer": .01, "brake": 1.})
        self.assertEqual(stopped["observation"]["brakePluginPolicy"]["state"], "safe-stop")

    def test_invalid_output_and_network_error_stop_without_claiming_plugin_output(self):
        for plugin in (lambda value: {"brake": 0.}, lambda value: (_ for _ in ()).throw(ConnectionError("private endpoint"))):
            result = self.baseline(plugin).step()
            self.assertEqual(result["control"]["brake"], 1.)
            self.assertEqual(result["control"]["throttle"], 0.)
            self.assertIsNone(result["observation"]["brakePluginOutput"])
            self.assertEqual(result["observation"]["brakePluginPolicy"]["state"], "safe-stop")
            self.assertNotIn("private endpoint", str(result))

    def test_external_zero_and_timeout_hold_cannot_override_a_new_walker_emergency(self):
        count = 0
        def plugin(value):
            nonlocal count
            count += 1
            if count == 1: return make_braking_output(value, 0., "clear")
            raise TimeoutError()
        baseline = self.baseline(plugin)
        first = baseline.step(); baseline.confirm_control(first)
        self.fixture.actors = [NS(id=88, type_id="walker.pedestrian.0001", get_location=lambda: NS(x=4., y=2., z=.2))]
        result = baseline.step()
        self.assertEqual(result["control"]["brake"], 1.)
        self.assertEqual(result["control"]["throttle"], 0.)
        self.assertTrue(result["observation"]["brakingInput"]["mandatoryBrake"])

    def test_large_valid_actor_input_reaches_plugin_but_receipt_stays_bounded(self):
        seen = []
        def plugin(value):
            seen.append(value)
            return make_braking_output(value, 0., "clear")
        self.fixture.actors = [NS(id=index, type_id="vehicle.tesla.model3", get_location=lambda: NS(x=100., y=50., z=.2))
            for index in range(1000, 3000)]
        result = self.baseline(plugin).step()
        evidence = result["observation"]["brakingInput"]
        self.assertEqual(len(seen[0]["participants"]), 2000)
        self.assertEqual(evidence["participantCount"], 2000)
        self.assertEqual(len(evidence["participantPreview"]), 4)
        self.assertLess(len(json.dumps(result).encode()), 32768)


if __name__ == "__main__":
    unittest.main()
