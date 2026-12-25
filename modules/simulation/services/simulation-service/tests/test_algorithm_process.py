"""Offline tests for the lightweight algorithm execution flow.

Uses a fake vehicle (simple speed integration), NOT real CARLA. Real
per-frame verification needs the user's GPU workstation.
"""
import json
import threading
import time
import unittest
from pathlib import Path

from application.runtime.algorithm_process import (
    AlgorithmFault, AlgorithmProcess, BuiltinBaselineAlgorithm,
    ExecutionSlot, run_closed_loop, trial_run, validate_package)

EXAMPLE = (Path(__file__).resolve().parents[5] / "modules/platform/services/platform-api/modules/algorithm_center/examples/example_algorithm")


class FakeVehicle:
    def __init__(self, obstacle_at=None):
        self.speed = 0.0
        self.x = 0.0
        self.controls = []
        self.obstacle_at = obstacle_at

    def state(self):
        return {"speedMps": self.speed,
                "positionM": {"x": self.x, "y": 0, "z": 0}, "headingDeg": 0.0}

    def sensors(self):
        if self.obstacle_at is not None:
            return {"nearestObstacleM": max(0.0, self.obstacle_at - self.x)}
        return {}

    def apply(self, control):
        self.controls.append(dict(control))
        self._pending = control

    def tick(self):
        control = self._pending
        self.speed = max(0.0, self.speed + (control["throttle"] * 4
                                            - control["brake"] * 8) * 0.05)
        self.x += self.speed * 0.05


def make_package(tmp, body, timeout_ms=50):
    root = Path(tmp)
    (root / "manifest.json").write_text(json.dumps({
        "name": "test-algo", "version": "0.1",
        "runtime": "aw-hil.algorithm-process/1", "entry": "algorithm.py",
        "timeoutMs": timeout_ms,
        "contract": {"input": {"frame": "integer", "simulationTime": "number",
                               "vehicle": "object", "sensors": "object"},
                     "output": {"throttle": "number", "brake": "number",
                                "steer": "number"}}}))
    (root / "algorithm.py").write_text(body)
    return root


class TestAlgorithmProcess(unittest.TestCase):
    def test_validate_example_package(self):
        manifest = validate_package(EXAMPLE)
        self.assertEqual(manifest["name"], "example-cruise")

    def test_validate_rejects_bad_contract(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = make_package(tmp, "pass\n")
            manifest = json.loads((root / "manifest.json").read_text())
            manifest["contract"]["output"] = {"throttle": "number"}
            (root / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaises(AlgorithmFault):
                validate_package(root)

    def test_trial_run_example(self):
        result = trial_run(EXAMPLE, {"targetSpeedMps": 8})
        self.assertTrue(result["ok"])
        self.assertEqual(result["frames"], 3)

    def test_closed_loop_example_reaches_speed(self):
        vehicle = FakeVehicle()
        algorithm = AlgorithmProcess(validate_package(EXAMPLE),
                                     {"targetSpeedMps": 8})
        result = run_closed_loop(algorithm, vehicle, steps=120)
        self.assertEqual(result["state"], "completed")
        self.assertGreater(vehicle.speed, 6.0)
        self.assertGreater(vehicle.x, 10.0)

    def test_closed_loop_baseline_and_obstacle_brake(self):
        vehicle = FakeVehicle(obstacle_at=30.0)
        algorithm = AlgorithmProcess(validate_package(EXAMPLE),
                                     {"targetSpeedMps": 8})
        result = run_closed_loop(algorithm, vehicle, steps=200)
        self.assertEqual(result["state"], "completed")
        self.assertLess(vehicle.x, 30.0)  # braked before obstacle
        baseline_vehicle = FakeVehicle()
        result = run_closed_loop(BuiltinBaselineAlgorithm(), baseline_vehicle, 60)
        self.assertEqual(result["state"], "completed")
        self.assertGreater(baseline_vehicle.speed, 3.0)

    def test_timeout_degrades_to_safe_stop(self):
        import tempfile
        body = ("import json,sys,time\n"
                "for line in sys.stdin:\n"
                "    m=json.loads(line)\n"
                "    if m.get('type')=='init':\n"
                "        print(json.dumps({'type':'ready'}),flush=True)\n"
                "    else:\n"
                "        time.sleep(1)\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_package(tmp, body, timeout_ms=50)
            vehicle = FakeVehicle()
            algorithm = AlgorithmProcess(validate_package(root))
            result = run_closed_loop(algorithm, vehicle, steps=10)
            self.assertEqual(result["state"], "safe-stop")
            self.assertIn("algorithm-timeout", result["events"][0]["reason"])
            self.assertEqual(vehicle.controls[-1]["brake"], 1.0)

    def test_crash_degrades_to_safe_stop(self):
        import tempfile
        body = ("import json,sys\n"
                "for line in sys.stdin:\n"
                "    m=json.loads(line)\n"
                "    if m.get('type')=='init':\n"
                "        print(json.dumps({'type':'ready'}),flush=True)\n"
                "    else:\n"
                "        sys.exit(3)\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_package(tmp, body)
            vehicle = FakeVehicle()
            algorithm = AlgorithmProcess(validate_package(root))
            result = run_closed_loop(algorithm, vehicle, steps=10)
            self.assertEqual(result["state"], "safe-stop")
            self.assertIn("algorithm-crashed", result["events"][0]["reason"])

    def test_slot_queue_fifo_and_release(self):
        slot = ExecutionSlot()
        self.assertTrue(slot.acquire("task-a", timeout=1))
        acquired = []
        waiter = threading.Thread(
            target=lambda: acquired.append(slot.acquire("task-b", timeout=5)))
        waiter.start()
        time.sleep(0.1)
        self.assertEqual(slot.position("task-b"), 1)
        self.assertFalse(slot.acquire("task-c", timeout=0.1))
        slot.release("task-a")
        waiter.join(timeout=5)
        self.assertEqual(acquired, [True])
        slot.release("task-b")
        self.assertTrue(slot.acquire("task-c", timeout=1))
        slot.release("task-c")


if __name__ == "__main__":
    unittest.main()
