"""P11 sensor tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_sensors_p11 -v

Covered (P11 gate: mount / parameters / validation):
- IMU model: zero noise + zero bias -> measurement == truth exactly;
  accelBias / gyroBiasDeg shift the reading by exactly the bias;
  Gaussian noise RMSE stays within the proposed bound; fault modes
  (blocked/failed) return no readings; missing ego fields default to 0
- Ultrasonic model: nearest obstacle inside range/FOV wins; actors
  outside the FOV or beyond max range are ignored; dropout drops the
  reading but keeps the truth; fault modes return no reading
- GNSS model: zero noise -> fix == ego pose; noise RMSE within bound
- Config validation: IMU/ultrasonic/GNSS/radar/camera parameter ranges
  (valid + invalid, ValueError with the field name); dropout is a
  probability 0-1 (P11 tightening, was 0-5); frameRateHz 1-500
- Calibration validation (validate_snapshot): allowed keys per type +
  ranges; unknown key rejected; gnss/imu fovDeg must be null;
  mountEntityId "scene" (scene-fixed mount) is valid
- Rain/fog noise coupling: optical_noise_multiplier values; same-seed
  LiDAR scans scale range errors exactly by the multiplier; camera
  distortion shifts the bearing (k1 = 0 reproduces the truth)
- HTTP: POST /precision/sensors/config accepts IMU patches and rejects
  bad ones; POST /precision/sensors/scan returns imu/ultrasonic/gnss
  sections + the new errorStats keys; /precision/report still 200

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11.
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

from app.sensors import (  # noqa: E402
    SensorSuite,
    optical_noise_multiplier,
    validate_sensor_config,
)
from app.scene_models import (  # noqa: E402
    SensorEntity,
    default_snapshot,
    validate_snapshot,
)
from app.simulation import DemoSimulation  # noqa: E402

TEST_PORT = 8127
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


def _fields(issues):
    return [i.field if hasattr(i, "field") else i["field"] for i in issues]


def _scene():
    """Demo scene after 100 steps (same shape as test_precision._scene)."""
    sim = DemoSimulation(seed=42, npc_count=8)
    for _ in range(100):
        sim.step()
    snap = sim.snapshot()
    ego = snap["ego"]
    yaw = math.radians(ego["yaw"])
    ego_state = {
        "x": ego["x"], "y": ego["y"], "yaw": yaw,
        "vx": ego["speed"] * math.cos(yaw),
        "vy": ego["speed"] * math.sin(yaw),
        "accel": ego.get("accel", 0.0),
        "lateralAccel": ego.get("lateralAccel", 0.0),
        "yawRateDeg": ego.get("yawRateDeg", 0.0),
    }
    actors = []
    for n in snap["npcs"]:
        ny = math.radians(n["yaw"])
        actors.append({"id": n["id"], "x": n["x"], "y": n["y"],
                       "yaw": ny, "length": n["length"],
                       "width": n["width"],
                       "vx": n["speed"] * math.cos(ny),
                       "vy": n["speed"] * math.sin(ny)})
    return ego_state, actors, snap


# ---------------------------------------------------------------------------
# Pure unit tests (no server)
# ---------------------------------------------------------------------------

class TestOpticalNoiseMultiplier(unittest.TestCase):
    def test_values(self):
        self.assertEqual(optical_noise_multiplier(0.0, 0.0), 1.0)
        self.assertEqual(optical_noise_multiplier(1.0, 0.0), 1.5)
        self.assertEqual(optical_noise_multiplier(0.0, 1.0), 1.5)
        self.assertEqual(optical_noise_multiplier(1.0, 1.0), 2.0)
        self.assertEqual(optical_noise_multiplier(0.5, 0.5), 1.5)

    def test_inputs_clamped(self):
        # Out-of-range intensities are clamped, never extrapolated.
        self.assertEqual(optical_noise_multiplier(2.0, -1.0), 1.5)


class TestImuModel(unittest.TestCase):
    def test_zero_noise_zero_bias_equals_truth(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 5.0, "vy": 0.0,
               "accel": 1.2, "lateralAccel": -0.4, "yawRateDeg": 8.0}
        suite = SensorSuite(seed=7)
        suite.set_config({"imu": {"accelSigma": 0.0, "gyroSigmaDeg": 0.0}})
        out = suite.scan_imu(ego, 1.0, 20)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["accel"], {"x": 1.2, "y": -0.4})
        self.assertEqual(out["gyro"], {"z": 8.0})
        self.assertEqual(out["accelTruth"], {"x": 1.2, "y": -0.4})
        self.assertEqual(out["gyroTruth"], {"z": 8.0})

    def test_bias_shifts_reading_exactly(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 0.0, "vy": 0.0,
               "accel": 1.0, "lateralAccel": 0.5, "yawRateDeg": 10.0}
        suite = SensorSuite(seed=7)
        suite.set_config({"imu": {"accelSigma": 0.0, "gyroSigmaDeg": 0.0,
                                  "accelBias": 0.5, "gyroBiasDeg": 2.0}})
        out = suite.scan_imu(ego, 1.0, 20)
        self.assertEqual(out["accel"]["x"], 1.5)   # truth 1.0 + bias 0.5
        self.assertEqual(out["accel"]["y"], 0.5)   # bias applies to x only
        self.assertEqual(out["gyro"]["z"], 12.0)   # truth 10 + bias 2.0

    def test_noise_rmse_within_proposed_bound(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 5.0, "vy": 0.0,
               "accel": 0.8, "lateralAccel": 0.2, "yawRateDeg": 5.0}
        errs = []
        for seed in range(200):
            suite = SensorSuite(seed=seed)
            out = suite.scan_imu(ego, 1.0, 20)
            errs.append(abs(out["accel"]["x"] - 0.8))
        rmse = math.sqrt(statistics.mean(e * e for e in errs))
        print(f"\n  IMU accel RMSE (sigma 0.05): {rmse:.4f}")
        self.assertLess(rmse, 0.15)

    def test_fault_returns_no_reading(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 0.0, "vy": 0.0,
               "accel": 1.0, "lateralAccel": 0.0, "yawRateDeg": 0.0}
        for fault in ("blocked", "failed"):
            suite = SensorSuite(seed=7)
            suite.set_config({"imu": {"fault": fault}})
            out = suite.scan_imu(ego, 1.0, 20)
            self.assertEqual(out["status"], fault)
            self.assertIsNone(out["accel"])
            self.assertIsNone(out["gyro"])
            # Truth is still reported (fault tolerance testing).
            self.assertEqual(out["accelTruth"]["x"], 1.0)

    def test_missing_ego_fields_default_zero(self):
        suite = SensorSuite(seed=7)
        suite.set_config({"imu": {"accelSigma": 0.0, "gyroSigmaDeg": 0.0}})
        out = suite.scan_imu({"x": 0.0, "y": 0.0, "yaw": 0.0}, 0.0, 0)
        self.assertEqual(out["accel"], {"x": 0.0, "y": 0.0})
        self.assertEqual(out["gyro"], {"z": 0.0})


class TestUltrasonicModel(unittest.TestCase):
    def _ego_ahead(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 0.0, "vy": 0.0}
        return ego

    def test_nearest_surface_wins_zero_noise_exact(self):
        ego = self._ego_ahead()
        # Surface distance wins, not centre distance: A is nearer by
        # centre (4.0 m) but B's longer body puts its surface closer.
        actors = [
            {"id": "a", "x": 4.0, "y": 0.0, "yaw": 0.0,
             "length": 2.0, "width": 2.0},
            {"id": "b", "x": 4.5, "y": 0.0, "yaw": 0.0,
             "length": 4.0, "width": 2.0},
        ]
        suite = SensorSuite(seed=7)
        suite.set_config({"ultrasonic": {"rangeSigma": 0.0}})
        out = suite.scan_ultrasonic(ego, actors, 1.0, 20)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["actorId"], "b")
        self.assertEqual(out["distance"], 2.5)
        self.assertEqual(out["truthDistance"], 2.5)

    def test_outside_fov_and_range_ignored(self):
        ego = self._ego_ahead()
        # 45 deg off-axis (FOV is 60 deg -> half 30 deg) and 3 m away.
        actors = [{"id": "side", "x": 2.1, "y": 2.1, "yaw": 0.0,
                   "length": 4.0, "width": 2.0}]
        suite = SensorSuite(seed=7)
        out = suite.scan_ultrasonic(ego, actors, 1.0, 20)
        self.assertIsNone(out["distance"])
        self.assertIsNone(out["actorId"])
        # Beyond maxRange (5 m).
        actors = [{"id": "far", "x": 8.0, "y": 0.0, "yaw": 0.0,
                   "length": 4.0, "width": 2.0}]
        out = suite.scan_ultrasonic(ego, actors, 1.0, 20)
        self.assertIsNone(out["distance"])

    def test_dropout_keeps_truth(self):
        ego = self._ego_ahead()
        actors = [{"id": "a", "x": 5.0, "y": 0.0, "yaw": 0.0,
                   "length": 4.0, "width": 2.0}]
        suite = SensorSuite(seed=7)
        suite.set_config({"ultrasonic": {"dropout": 1.0}})
        out = suite.scan_ultrasonic(ego, actors, 1.0, 20)
        self.assertIsNone(out["distance"])
        self.assertEqual(out["truthDistance"], 3.0)
        self.assertEqual(out["actorId"], "a")

    def test_fault_returns_no_reading(self):
        ego = self._ego_ahead()
        actors = [{"id": "a", "x": 5.0, "y": 0.0, "yaw": 0.0,
                   "length": 4.0, "width": 2.0}]
        suite = SensorSuite(seed=7)
        suite.set_config({"ultrasonic": {"fault": "failed"}})
        out = suite.scan_ultrasonic(ego, actors, 1.0, 20)
        self.assertEqual(out["status"], "failed")
        self.assertIsNone(out["distance"])


class TestGnssModel(unittest.TestCase):
    def test_zero_noise_equals_truth(self):
        ego = {"x": 12.5, "y": -3.25, "yaw": 0.0, "vx": 0.0, "vy": 0.0}
        suite = SensorSuite(seed=7)
        suite.set_config({"gnss": {"positionSigma": 0.0}})
        out = suite.scan_gnss(ego, 1.0, 20)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["position"], {"x": 12.5, "y": -3.25})

    def test_noise_rmse_within_proposed_bound(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 0.0, "vy": 0.0}
        errs = []
        for seed in range(100):
            suite = SensorSuite(seed=seed)
            out = suite.scan_gnss(ego, 1.0, 20)
            errs.append(math.hypot(out["position"]["x"], out["position"]["y"]))
        rmse = math.sqrt(statistics.mean(e * e for e in errs))
        print(f"\n  GNSS planar RMSE (sigma 0.5): {rmse:.4f}")
        self.assertLess(rmse, 1.5)


class TestSensorConfigValidation(unittest.TestCase):
    def test_valid_patches(self):
        cfg = validate_sensor_config({
            "imu": {"accelSigma": 0.1, "accelBias": -0.5,
                    "gyroSigmaDeg": 0.2, "gyroBiasDeg": 1.0,
                    "frameRateHz": 200},
            "ultrasonic": {"maxRange": 8.0, "fovDeg": 120.0,
                           "rangeSigma": 0.05, "dropout": 0.5},
            "gnss": {"positionSigma": 1.0, "frameRateHz": 5},
            "radar": {"fovDeg": 90.0, "velocityResolution": 0.5},
            "camera": {"distortion": 0.2, "resolutionPx": 1280,
                       "dropout": 0.1},
            "lidar": {"dropout": 1.0},
        })
        self.assertEqual(cfg["imu"]["accelBias"], -0.5)
        self.assertEqual(cfg["ultrasonic"]["maxRange"], 8.0)
        self.assertEqual(cfg["camera"]["distortion"], 0.2)

    def test_invalid_values_rejected(self):
        bad = [
            {"imu": {"accelBias": 2.0}},
            {"imu": {"gyroSigmaDeg": 99.0}},
            {"imu": {"accelSigma": -0.1}},
            {"imu": {"frameRateHz": 0}},
            {"imu": {"frameRateHz": 600}},
            {"ultrasonic": {"maxRange": 0.1}},
            {"ultrasonic": {"maxRange": 20.0}},
            {"ultrasonic": {"fovDeg": 5.0}},
            {"ultrasonic": {"fovDeg": 200.0}},
            {"gnss": {"positionSigma": -1.0}},
            {"gnss": {"positionSigma": 20.0}},
            {"radar": {"fovDeg": 5.0}},
            {"radar": {"velocityResolution": -0.1}},
            {"radar": {"velocityResolution": 10.0}},
            {"camera": {"distortion": 2.0}},
            {"camera": {"resolutionPx": 10000}},
            {"lidar": {"dropout": 1.5}},
            {"lidar": {"dropout": -0.1}},
            {"lidar": {"channels": 0}},
            {"camera": {"fault": "meltdown"}},
            {"sonar": {"maxRange": 5.0}},
            {"imu": {"unknownKey": 1}},
        ]
        for patch in bad:
            with self.assertRaises(ValueError, msg=str(patch)):
                validate_sensor_config(patch)


class TestCalibrationValidation(unittest.TestCase):
    def test_default_snapshot_valid(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        self.assertEqual(validate_snapshot(snap.model_dump()), [])

    def test_valid_calibration(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].calibration = {
            "focalLengthPx": 1200.0, "principalPointX": 960.0,
            "principalPointY": 540.0, "timeOffsetMs": 5.0,
        }
        snap.sensors[1].calibration = {"channels": 64, "timeOffsetMs": -2.0}
        self.assertEqual(validate_snapshot(snap.model_dump()), [])

    def test_unknown_calibration_key_rejected(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].calibration = {"foo": 1.0}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[0].calibration.foo", fields)

    def test_out_of_range_calibration_rejected(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].calibration = {"focalLengthPx": 50.0}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[0].calibration.focalLengthPx", fields)
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[1].calibration = {"channels": 200}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[1].calibration.channels", fields)
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[2].calibration = {"timeOffsetMs": 2000.0}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[2].calibration.timeOffsetMs", fields)

    def test_gnss_fov_must_be_null(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[3].fovDeg = 90.0  # gnss
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[3].fovDeg", fields)

    def test_scene_mount_valid_unknown_mount_rejected(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].mountEntityId = "scene"
        self.assertEqual(validate_snapshot(snap.model_dump()), [])
        snap.sensors[0].mountEntityId = "no-such-entity"
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[0].mountEntityId", fields)

    def test_added_imu_ultrasonic_sensors(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors.append(SensorEntity(
            id="sensor-imu-ego", type="imu", mountEntityId="ego",
            position={"x": 0.0, "y": 0.0, "z": 1.0},
            frequencyHz=100.0, fovDeg=None, rangeM=None, noiseSigma=0.05,
            calibration={"timeOffsetMs": 0.0}))
        snap.sensors.append(SensorEntity(
            id="sensor-ultra-ego", type="ultrasonic", mountEntityId="ego",
            position={"x": 2.3, "y": 0.0, "z": 0.5},
            frequencyHz=10.0, fovDeg=60.0, rangeM=5.0, noiseSigma=0.02,
            calibration={}))
        self.assertEqual(validate_snapshot(snap.model_dump()), [])


class TestRainFogCoupling(unittest.TestCase):
    def test_lidar_range_errors_scale_with_multiplier(self):
        ego_state, actors, snap = _scene()
        a = SensorSuite(seed=7).scan_lidar(ego_state, actors, sigma_mult=1.0)
        b = SensorSuite(seed=7).scan_lidar(ego_state, actors, sigma_mult=2.0)
        self.assertEqual(len(a["points"]), len(b["points"]))
        self.assertGreater(len(a["points"]), 0)
        for pa, pb in zip(a["points"], b["points"]):
            self.assertEqual(pa["actorId"], pb["actorId"])
            # Same RNG draws, sigma doubled -> error doubles exactly.
            # (Both points share the same ray angle; error = range - truth
            #  is not directly stored, so compare the range delta.)
            self.assertAlmostEqual(
                pb["range"] - pa["range"],
                pa["range"] - _truth_range(ego_state, actors, pa),
                places=3)

    def test_full_scan_env_coupling(self):
        ego_state, actors, snap = _scene()
        dry = SensorSuite(seed=7).scan(ego_state, actors, 5.0, 100, env=None)
        wet = SensorSuite(seed=7).scan(
            ego_state, actors, 5.0, 100, env={"rain": 1.0, "fog": 1.0})
        # Same draws, sigma doubled (mult 2.0): LiDAR range errors double.
        self.assertEqual(
            len(dry["lidar"]["points"]), len(wet["lidar"]["points"]))
        for pd, pw in zip(dry["lidar"]["points"], wet["lidar"]["points"]):
            truth = _truth_range(ego_state, actors, pd)
            self.assertAlmostEqual(
                pw["range"] - truth, 2.0 * (pd["range"] - truth), places=3)
        # Non-optical sensors are unaffected by rain/fog.
        self.assertEqual(dry["imu"], wet["imu"])
        self.assertEqual(dry["ultrasonic"], wet["ultrasonic"])
        self.assertEqual(dry["radar"], wet["radar"])

    def test_camera_distortion_shifts_bearing(self):
        ego = {"x": 0.0, "y": 0.0, "yaw": 0.0, "vx": 0.0, "vy": 0.0}
        # Actor at 40 deg bearing, 30 m ahead.
        r = 30.0
        a = math.radians(40.0)
        actors = [{"id": "a", "x": r * math.cos(a), "y": r * math.sin(a),
                   "yaw": 0.0, "length": 4.0, "width": 2.0,
                   "vx": 0.0, "vy": 0.0}]
        suite = SensorSuite(seed=7)
        suite.set_config({"camera": {"angleSigmaDeg": 0.0, "rangeSigma": 0.0,
                                     "distortion": 0.0}})
        truth = suite.ground_truth(ego, actors)
        det0 = suite.scan_camera(ego, actors, truth)["detections"][0]
        self.assertAlmostEqual(det0["bearingDeg"], 40.0, places=3)
        suite.set_config({"camera": {"distortion": 0.5}})
        det1 = suite.scan_camera(ego, actors, truth)["detections"][0]
        self.assertGreater(det1["bearingDeg"], 40.0)
        print(f"\n  camera distortion k1=0.5 at 40 deg: "
              f"{det0['bearingDeg']} -> {det1['bearingDeg']}")


def _truth_range(ego_state, actors, point):
    """True range of a LiDAR point's ray (nearest box hit, no noise).

    Reconstructs the exact (unrounded) ray angle from the channel
    index — the point's angleDeg is rounded to 3 decimals, which would
    otherwise bias grazing-ray ranges.
    """
    from app.sensors import _actor_state, _ray_vs_box, _to_ego_frame
    step = 360.0 / 32
    i = int(round((point["angleDeg"] + 180.0) / step - 0.5))
    ang = math.radians(-180.0 + step * (i + 0.5))
    dx, dy = math.cos(ang), math.sin(ang)
    best = None
    for b in [_actor_state(a) for a in actors]:
        lx, ly = _to_ego_frame(ego_state, b["x"], b["y"])
        t = _ray_vs_box(0.0, 0.0, dx, dy, lx, ly,
                        b["yaw"] - ego_state["yaw"],
                        b["length"] / 2, b["width"] / 2)
        if t is not None and t <= 100.0 and (best is None or t < best):
            best = t
    return best if best is not None else 0.0


# ---------------------------------------------------------------------------
# HTTP tests (real uvicorn subprocess)
# ---------------------------------------------------------------------------

class TestHttpSensorsP11(unittest.TestCase):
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
        # Reset the sensor suite config to defaults for the next file.
        try:
            http("POST", "/api/v1/precision/sensors/config", {})
        except Exception:
            pass
        try:
            http("POST", "/api/v1/engine/run/stop", {})
        except Exception:
            pass
        if cls.server_proc:
            cls.server_proc.terminate()

    def test_config_endpoint_imu_patch(self):
        status, body = http("POST", "/api/v1/precision/sensors/config",
                            {"imu": {"accelSigma": 0.1, "accelBias": 0.2}})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["data"]["config"]["imu"]["accelSigma"], 0.1)
        self.assertEqual(body["data"]["config"]["imu"]["accelBias"], 0.2)
        # Ultrasonic + GNSS are present in the merged config.
        self.assertIn("ultrasonic", body["data"]["config"])
        self.assertIn("gnss", body["data"]["config"])

    def test_config_endpoint_rejects_bad_imu(self):
        status, body = http("POST", "/api/v1/precision/sensors/config",
                            {"imu": {"accelBias": 5.0}})
        self.assertEqual(status, 400, body)
        status, body = http("POST", "/api/v1/precision/sensors/config",
                            {"ultrasonic": {"maxRange": 20.0}})
        self.assertEqual(status, 400, body)

    def test_scan_endpoint_has_new_sections(self):
        status, body = http("POST", "/api/v1/engine/run/start",
                            {"seed": 42, "npcCount": 8})
        self.assertEqual(status, 200, body)
        time.sleep(0.5)
        try:
            status, body = http("POST", "/api/v1/precision/sensors/scan", {})
            self.assertEqual(status, 200, body)
            self.assertEqual(body["code"], 0)
            data = body["data"]
            for key in ("lidar", "radar", "camera", "gnss", "imu",
                        "ultrasonic", "errorStats"):
                self.assertIn(key, data, key)
            for key in ("gnssPosition", "imuAccel", "imuGyroDeg",
                        "ultrasonicRange"):
                self.assertIn(key, data["errorStats"], key)
            self.assertIn("accel", data["imu"])
            self.assertIn("gyro", data["imu"])
            self.assertIn("distance", data["ultrasonic"])
            self.assertIn("position", data["gnss"])
            print(f"\n  live scan: imu accel {data['imu']['accel']}, "
                  f"ultrasonic {data['ultrasonic']['distance']}, "
                  f"gnss {data['gnss']['position']}")
        finally:
            http("POST", "/api/v1/engine/run/stop", {})

    def test_precision_report_still_ok(self):
        status, body = http("GET", "/api/v1/precision/report")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["code"], 0)


if __name__ == "__main__":
    unittest.main()
