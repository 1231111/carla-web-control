"""Phase 4 precision tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_precision -v
    # or: ../../.venv/bin/python test_precision.py

No new dependencies: the HTTP tests start a real uvicorn subprocess
on 127.0.0.1:8123 (httpx / TestClient are NOT installed in this venv).

Covered (task list):
- friction boundaries 0.1 / 0.9 (spec §2.4, verbatim values)
- bicycle steady-state yaw gain vs analytic value (<= 5%)
- braking distance vs v^2/(2*mu*g*0.8) for mu=0.8 and mu=0.3
- sensor zero-noise => measurement == truth exactly
- sensor noise on => RMSE within OUR PROPOSED thresholds (A14)
- same seed + config => identical per-frame state hashes
- /api/v1/precision/report returns 200 + expected sections
- BSM JSON/CSV export, >= 4 VUTs, monotonic simTime
- run/start with dynamicsModel=bicycle works end to end
- existing behaviour preserved: /health, engine status/connect/run
"""

from __future__ import annotations

import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.dynamics import BicycleModel, BicycleParams, BicycleState  # noqa: E402
from app.sensors import SensorSuite  # noqa: E402
from app.simulation import DemoSimulation  # noqa: E402

TEST_PORT = 8123
BASE = f"http://127.0.0.1:{TEST_PORT}"


def http(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


def http_text(path: str):
    with urllib.request.urlopen(BASE + path, timeout=10) as resp:
        return resp.status, resp.read().decode()


# ---------------------------------------------------------------------------
# Pure unit tests (no server)
# ---------------------------------------------------------------------------

class TestBicycleDynamics(unittest.TestCase):
    def test_steady_state_yaw_gain(self):
        """r/delta converges to the analytic value (<= 5% error)."""
        p = BicycleParams(drag_coeff=0.0, rolling_resistance=0.0)
        m = BicycleModel(p, BicycleState(vx=10.0))
        delta = 0.05
        samples = []
        for i in range(60):  # 3 s at 50 ms main steps
            m.step(delta, 0.0, 0.0, 0.05, 0.8)
            if i >= 50:  # last 0.5 s: settled
                samples.append((m.s.vx, m.s.yaw_rate))
        vx_avg = statistics.mean(v for v, _ in samples)
        r_avg = statistics.mean(r for _, r in samples)
        analytic = m.steady_state_yaw_gain(vx_avg)
        ratio = (r_avg / delta) / analytic
        print(f"\n  yaw gain: vx_avg={vx_avg:.2f} r_avg={r_avg:.4f} "
              f"analytic={analytic:.4f} ratio={ratio:.3f}")
        self.assertAlmostEqual(ratio, 1.0, delta=0.05)

    def test_braking_distance_follows_mu(self):
        """Braking distance ~ v^2/(2*mu*g*0.8); mu=0.3 stops ~2.67x later."""
        distances = {}
        for mu in (0.8, 0.3):
            m = BicycleModel(BicycleParams(drag_coeff=0.0, rolling_resistance=0.0),
                             BicycleState(vx=8.0))
            x0 = m.s.x
            for _ in range(2000):
                if m.s.vx <= 0.05:
                    break
                m.step(0.0, 0.0, 1.0, 0.05, mu)
            d = m.s.x - x0
            theory = 8.0 ** 2 / (2 * mu * 9.81 * 0.8)
            distances[mu] = d
            print(f"\n  mu={mu}: braking {d:.2f} m, theory {theory:.2f} m, "
                  f"ratio {d / theory:.3f}")
            self.assertAlmostEqual(d / theory, 1.0, delta=0.10)
        ratio = distances[0.3] / distances[0.8]
        print(f"  distance ratio mu0.3/mu0.8 = {ratio:.2f} (theory 2.67)")
        self.assertAlmostEqual(ratio, 0.8 / 0.3, delta=0.15)

    def test_slip_angle_output(self):
        """Slip angle is produced and stays finite in a turn."""
        sim = DemoSimulation(seed=42, npc_count=8, dynamics_model="bicycle")
        slips = []
        for _ in range(400):
            sim.step()
            slips.append(abs(sim.dynamics.s.slip_angle))
        snap = sim.snapshot()
        print(f"\n  max |slip| over 400 steps: "
              f"{math.degrees(max(slips)):.2f} deg; snapshot slip "
              f"{snap['ego']['slipAngleDeg']} deg, yawRate "
              f"{snap['ego']['yawRateDeg']} deg/s")
        self.assertTrue(all(math.isfinite(s) for s in slips))
        self.assertIn("slipAngleDeg", snap["ego"])
        self.assertIn("lateralAccel", snap["ego"])


class TestSensors(unittest.TestCase):
    def _scene(self):
        sim = DemoSimulation(seed=42, npc_count=8)
        for _ in range(100):
            sim.step()
        snap = sim.snapshot()
        ego = snap["ego"]
        yaw = math.radians(ego["yaw"])
        ego_state = {"x": ego["x"], "y": ego["y"], "yaw": yaw,
                     "vx": ego["speed"] * math.cos(yaw),
                     "vy": ego["speed"] * math.sin(yaw)}
        actors = []
        for n in snap["npcs"]:
            ny = math.radians(n["yaw"])
            actors.append({"id": n["id"], "x": n["x"], "y": n["y"],
                           "yaw": ny, "length": n["length"],
                           "width": n["width"],
                           "vx": n["speed"] * math.cos(ny),
                           "vy": n["speed"] * math.sin(ny)})
        return ego_state, actors, snap

    def test_zero_noise_equals_truth(self):
        ego_state, actors, snap = self._scene()
        suite = SensorSuite(seed=7)
        suite.set_config({
            "lidar": {"rangeSigma": 0.0, "dropout": 0.0},
            "radar": {"rangeSigma": 0.0, "velocitySigma": 0.0,
                      "azimuthSigmaDeg": 0.0, "dropout": 0.0},
            "camera": {"angleSigmaDeg": 0.0, "rangeSigma": 0.0},
            # P11: the new sensors must be zeroed too (same test intent).
            "gnss": {"positionSigma": 0.0},
            "imu": {"accelSigma": 0.0, "gyroSigmaDeg": 0.0},
            "ultrasonic": {"rangeSigma": 0.0, "dropout": 0.0},
        })
        scan = suite.scan(ego_state, actors, snap["simulationTime"],
                          snap["frameId"])
        print(f"\n  zero-noise errorStats: {scan['errorStats']}")
        for key, stat in scan["errorStats"].items():
            if stat["count"]:
                self.assertEqual(stat["rmse"], 0.0, key)
                self.assertEqual(stat["max"], 0.0, key)

    def test_noise_rmse_within_proposed_thresholds(self):
        """Mean RMSE over 20 scans stays within OUR PROPOSED thresholds."""
        ego_state, actors, snap = self._scene()
        suite = SensorSuite(seed=7)  # defaults: lidar sigma .05, etc.
        agg = {"lidarRange": [], "radarRange": [],
               "radarRadialVelocity": [], "cameraBearingDeg": []}
        for _ in range(20):
            scan = suite.scan(ego_state, actors, 5.0, 100)
            for key in agg:
                rmse = scan["errorStats"][key]["rmse"]
                if rmse is not None:
                    agg[key].append(rmse)
        means = {k: round(statistics.mean(v), 4) for k, v in agg.items()}
        print(f"\n  mean RMSE over 20 scans: {means}")
        self.assertLess(means["lidarRange"], 0.15)
        self.assertLess(means["radarRange"], 0.30)
        self.assertLess(means["radarRadialVelocity"], 0.60)
        self.assertLess(means["cameraBearingDeg"], 1.0)

    def test_fault_blocked_lidar_returns_nothing(self):
        ego_state, actors, snap = self._scene()
        suite = SensorSuite(seed=7)
        suite.set_config({"lidar": {"fault": "blocked"}})
        scan = suite.scan(ego_state, actors, 5.0, 100)
        self.assertEqual(scan["lidar"]["status"], "blocked")
        self.assertEqual(scan["lidar"]["points"], [])

    def test_sensor_scan_deterministic(self):
        ego_state, actors, snap = self._scene()
        a = SensorSuite(seed=7).scan(ego_state, actors, 5.0, 100)
        b = SensorSuite(seed=7).scan(ego_state, actors, 5.0, 100)
        self.assertEqual(a, b)


class TestDeterminism(unittest.TestCase):
    def test_same_seed_same_hash(self):
        hashes_a, hashes_b = [], []
        for out in (hashes_a, hashes_b):
            sim = DemoSimulation(seed=42, npc_count=8)
            for _ in range(200):
                sim.step()
                out.append(sim.state_hash())
        print(f"\n  determinism: final hash A={hashes_a[-1]} "
              f"B={hashes_b[-1]}")
        self.assertEqual(hashes_a, hashes_b)

    def test_different_seed_different_hash(self):
        sim = DemoSimulation(seed=43, npc_count=8)
        for _ in range(200):
            sim.step()
        sim2 = DemoSimulation(seed=42, npc_count=8)
        for _ in range(200):
            sim2.step()
        self.assertNotEqual(sim.state_hash(), sim2.state_hash())

    def test_bicycle_deterministic(self):
        hashes = []
        for _ in range(2):
            sim = DemoSimulation(seed=7, npc_count=8, dynamics_model="bicycle")
            hs = []
            for _ in range(200):
                sim.step()
                hs.append(sim.state_hash())
            hashes.append(hs)
        self.assertEqual(hashes[0], hashes[1])


# ---------------------------------------------------------------------------
# HTTP tests (real uvicorn subprocess)
# ---------------------------------------------------------------------------

class TestHttpPrecision(unittest.TestCase):
    server_proc = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ)
        # P12: keep the test server's scenario files out of the repo
        # data dir (each file gets its own temp dir).
        env["AW_HIL_SCENARIO_DIR"] = tempfile.mkdtemp(prefix="awhil-test-")
        cls.server_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                status, _ = http("GET", "/health")
                if status == 200:
                    return
            except Exception:
                pass
            time.sleep(0.2)
        raise RuntimeError("test server did not come up")

    @classmethod
    def tearDownClass(cls):
        if cls.server_proc:
            cls.server_proc.terminate()
            try:
                cls.server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.server_proc.kill()

    def tearDown(self):
        http("POST", "/api/v1/engine/run/stop", {})

    def test_health_and_engine_smoke(self):
        status, body = http("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("status"), "ok")
        status, body = http("GET", "/api/v1/engine/status")
        self.assertEqual(body["code"], 0)
        self.assertIn("capabilities", body["data"])

    def test_friction_boundaries(self):
        for value, want in ((0.1, 200), (0.9, 200), (0.09, 400), (0.91, 400)):
            status, body = http("PUT", "/api/v1/engine/environment",
                                {"friction": value})
            print(f"\n  friction {value} -> HTTP {status}")
            self.assertEqual(status, want, f"friction={value}")
            if want == 200:
                self.assertEqual(body["code"], 0)
        http("PUT", "/api/v1/engine/environment", {"friction": 0.8})

    def test_sensor_config_validation(self):
        status, _ = http("POST", "/api/v1/precision/sensors/config",
                         {"lidar": {"channels": 999}})
        self.assertEqual(status, 400)
        status, _ = http("POST", "/api/v1/precision/sensors/config",
                         {"lidar": {"fault": "meltdown"}})
        self.assertEqual(status, 400)
        status, body = http("POST", "/api/v1/precision/sensors/config",
                            {"lidar": {"channels": 16, "rangeSigma": 0.02}})
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["data"]["config"]["lidar"]["channels"], 16)
        http("POST", "/api/v1/precision/sensors/config",
             {"lidar": {"channels": 32, "rangeSigma": 0.05}})

    def test_run_bicycle_and_precision_report(self):
        status, body = http("POST", "/api/v1/engine/run/start",
                            {"seed": 42, "npcCount": 8,
                             "dynamicsModel": "bicycle"})
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 0)
        time.sleep(0.6)  # let the background loop tick (~12 frames)
        status, body = http("GET", "/api/v1/engine/run/state")
        self.assertEqual(body["code"], 0)
        ego = body["data"]["ego"]
        self.assertEqual(ego["dynamicsModel"], "bicycle")
        self.assertGreater(body["data"]["frameId"], 0)
        self.assertEqual(body["data"]["collisions"], 0)
        print(f"\n  bicycle run: frame {body['data']['frameId']} "
              f"ego speed {ego['speed']} slip {ego['slipAngleDeg']} deg")
        status, body = http("GET", "/api/v1/precision/report")
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 0)
        data = body["data"]
        for key in ("friction", "dynamics", "sensors", "determinism",
                    "timing", "bsm"):
            self.assertIn(key, data)
        self.assertEqual(data["friction"]["value"], 0.8)
        self.assertEqual(data["friction"]["min"], 0.1)
        self.assertEqual(data["friction"]["max"], 0.9)
        self.assertTrue(data["determinism"]["match"])
        self.assertGreater(data["timing"]["stepComputeMs"]["count"], 0)
        self.assertGreater(
            data["timing"]["stepComputeMs"]["impliedMaxFps"], 60)
        self.assertGreaterEqual(data["bsm"]["vutCount"], 4)
        print(f"\n  precision report: step mean "
              f"{data['timing']['stepComputeMs']['meanMs']} ms, "
              f"impliedMaxFps "
              f"{data['timing']['stepComputeMs']['impliedMaxFps']}, "
              f"determinism match={data['determinism']['match']}, "
              f"BSM records={data['bsm']['records']}, "
              f"lidar RMSE="
              f"{data['sensors']['errorStats']['lidarRange']['rmse']}")

    def test_bsm_export_json_and_csv(self):
        http("POST", "/api/v1/engine/run/start",
             {"seed": 42, "npcCount": 8})
        time.sleep(0.5)
        status, body = http("GET", "/api/v1/precision/bsm?limit=50")
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 0)
        records = body["data"]["records"]
        self.assertGreater(len(records), 0)
        self.assertGreaterEqual(len(body["data"]["vehicleIds"]), 4)
        times = [r["simTime"] for r in records]
        self.assertEqual(times, sorted(times))  # monotonic timestamps
        vuts = {r["vehicleId"] for r in records}
        self.assertIn("ego", vuts)
        print(f"\n  BSM: {len(records)} records in page, "
              f"VUTs={sorted(vuts)}, simTime {times[0]}..{times[-1]}")
        status, text = http_text("/api/v1/precision/bsm/export?format=csv")
        self.assertEqual(status, 200)
        lines = text.strip().splitlines()
        self.assertEqual(
            lines[0], "frameId,simTime,vehicleId,x,y,headingDeg,speed,accel")
        self.assertGreater(len(lines), 10)
        status, body = http("GET", "/api/v1/precision/bsm/export?format=json")
        self.assertEqual(body["code"], 0)
        self.assertGreater(body["data"]["count"], 0)

    def test_determinism_endpoint(self):
        status, body = http(
            "GET", "/api/v1/precision/determinism?seed=42&npcCount=8"
                   "&dynamicsModel=bicycle&frames=100&friction=0.8")
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 0)
        self.assertTrue(body["data"]["match"])
        self.assertEqual(body["data"]["hashA"], body["data"]["hashB"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
