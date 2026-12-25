"""Offline recording compatibility and platform/runtime isolation tests."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_carla_adapter.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import ast
import asyncio
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(_LEGACY_FILE).resolve().parent))

from app.carla_adapter import (  # noqa: E402
    CARLA_DEFAULT_PORT,
    CARLA_DEFAULT_TM_PORT,
    control_to_carla,
    carla_to_sim_xy,
    carla_yaw_to_sim_deg,
    npc_type_from_blueprint,
    norm_deg,
    sim_yaw_to_carla_deg,
    traffic_light_phase,
    CARLAAdapter,
)


class TestMapping(unittest.TestCase):
    def test_xy_north_flip(self):
        # CARLA +Y is south; platform +Y is north.
        self.assertEqual(carla_to_sim_xy(10.0, 20.0), (10.0, -20.0))
        self.assertEqual(carla_to_sim_xy(-3.5, -70.0), (-3.5, 70.0))

    def test_yaw_sign_flip(self):
        # CARLA yaw is clockwise from +X; platform yaw is CCW from +X.
        self.assertAlmostEqual(carla_yaw_to_sim_deg(0.0), 0.0)
        self.assertAlmostEqual(carla_yaw_to_sim_deg(90.0), -90.0)
        self.assertAlmostEqual(carla_yaw_to_sim_deg(-90.0), 90.0)
        self.assertAlmostEqual(carla_yaw_to_sim_deg(180.0), 180.0)
        self.assertAlmostEqual(carla_yaw_to_sim_deg(270.0), 90.0)

    def test_yaw_roundtrip(self):
        for deg in (-180.0, -135.5, -90.0, 0.0, 45.0, 90.0, 179.9):
            got = carla_yaw_to_sim_deg(sim_yaw_to_carla_deg(deg))
            # -180 and +180 are the same heading; compare angular difference.
            self.assertAlmostEqual(norm_deg(got - deg), 0.0)

    def test_norm_deg(self):
        self.assertAlmostEqual(norm_deg(360.0), 0.0)
        self.assertAlmostEqual(norm_deg(-270.0), 90.0)
        self.assertAlmostEqual(norm_deg(540.0), 180.0)

    def test_npc_types(self):
        self.assertEqual(
            npc_type_from_blueprint("vehicle.mercedes.bus", 12.0), "bus")
        self.assertEqual(
            npc_type_from_blueprint("vehicle.mercedes.sprinter", 5.9),
            "van")
        self.assertEqual(
            npc_type_from_blueprint("vehicle.mini.cooper_s", 3.8),
            "hatchback")
        self.assertEqual(
            npc_type_from_blueprint("vehicle.tesla.model3", 4.7), "sedan")
        self.assertEqual(
            npc_type_from_blueprint("vehicle.jeep.wrangler", 5.2), "suv")

    def test_traffic_light(self):
        self.assertEqual(traffic_light_phase("Red"), "red")
        self.assertEqual(traffic_light_phase("Yellow"), "yellow")
        self.assertEqual(traffic_light_phase("Green"), "green")
        self.assertEqual(traffic_light_phase("Off"), "green")

    def test_control_clamping(self):
        c = control_to_carla({"throttle": 2.0, "steer": -3.0,
                              "brake": 0.5, "reverse": True})
        self.assertEqual(c, {"throttle": 1.0, "steer": -1.0, "brake": 0.5,
                             "reverse": True, "hand_brake": False})
        c = control_to_carla({})
        self.assertEqual(c["throttle"], 0.0)
        self.assertEqual(c["steer"], 0.0)


class TestTrafficManagerPortIsolation(unittest.TestCase):
    def test_default_and_configured_tm_ports_do_not_claim_business_ports(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(CARLAAdapter()._tm_port, 8100)
            self.assertEqual(CARLA_DEFAULT_TM_PORT, 8100)
        with patch.dict("os.environ", {"CARLA_TM_PORT": "8110"}):
            self.assertEqual(CARLAAdapter()._tm_port, 8110)
        for port in ("8000", "8001", "0", "65536", "not-a-port"):
            with self.subTest(port=port), patch.dict("os.environ", {"CARLA_TM_PORT": port}):
                with self.assertRaisesRegex(ValueError, "CARLA_TM_PORT"):
                    CARLAAdapter()

    def test_management_cannot_contact_carla_or_enable_another_writer(self):
        asyncio.run(self._exercise_disconnected())

    async def _exercise_disconnected(self):
        adapter = CARLAAdapter()
        with patch("socket.socket") as socket:
            result = await adapter.connect({"host": "fixture.invalid", "port": 2000})
            self.assertFalse(result["connected"])
            self.assertIn("simulation-runtime", result["reason"])
            for action in ("load_map", "load_scenario", "spawn_actor", "destroy_actor", "set_environment",
                           "start_run", "pause_run", "resume_run", "stop_run", "step", "apply_vehicle_control"):
                with self.subTest(action=action), self.assertRaisesRegex(RuntimeError, "simulation-runtime"):
                    await getattr(adapter, action)()
            socket.assert_not_called()

    def test_management_source_has_no_native_client_or_world_writer(self):
        implementation_files = [Path(_LEGACY_FILE).parent / "app" / "main.py"]
        import json
        ownership = json.loads((_REPOSITORY_ROOT / "docs/technical-design/module-ownership/backend-file-map.json").read_text(encoding="utf8"))
        implementation_files.extend(_REPOSITORY_ROOT.joinpath(*name.split(".")).with_suffix(".py")
                                    for name in ownership.values())
        for path in implementation_files:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    self.assertNotIn("carla", [m.name.split(".")[0] for m in node.names], path)
                if isinstance(node, ast.ImportFrom):
                    self.assertNotEqual((node.module or "").split(".")[0], "carla", path)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    self.assertNotIn(node.func.attr, {"tick", "apply_settings", "apply_batch_sync", "apply_control",
                        "set_autopilot", "try_spawn_actor", "load_world"}, f"{path}:{node.lineno}")


class _FakeRadarDetection:
    """Stand-in for carla.RadarDetection."""

    def __init__(self, depth, azimuth, altitude, velocity):
        self.depth = depth
        self.azimuth = azimuth
        self.altitude = altitude
        self.velocity = velocity


class _FakeRadarFrame:
    """Stand-in for carla.RadarMeasurement (iterable over detections)."""

    def __init__(self, frame, timestamp, detections, transform=None):
        self.frame = frame
        self.timestamp = timestamp
        self.transform = transform
        self._detections = list(detections)

    def __iter__(self):
        return iter(self._detections)


def _radar_transform(x=0.0, y=0.0, z=1.0, yaw_deg=0.0):
    yaw = math.radians(yaw_deg)
    return SimpleNamespace(get_matrix=lambda: [
        [math.cos(yaw), -math.sin(yaw), 0, x],
        [math.sin(yaw), math.cos(yaw), 0, y],
        [0, 0, 1, z],
        [0, 0, 0, 1],
    ])


class TestRadar(unittest.TestCase):
    """Radar path with fake CARLA objects — no server, no carla package."""

    def _adapter(self):
        adapter = CARLAAdapter()
        adapter._sim_time = 0.15
        adapter._radar_world_clock = (8, 10.5)
        return adapter

    def _feed(self, adapter, detections, frame=7, timestamp=10.4,
              transform=None):
        adapter._on_radar(_FakeRadarFrame(
            frame=frame, timestamp=timestamp, detections=detections,
            transform=_radar_transform() if transform is None else transform))
        return adapter.latest_radar()

    def test_ahead_target_20m(self):
        # (a) Straight ahead: depth 20 m, azimuth 0 -> (20, 0), range 20.
        adapter = self._adapter()
        out = self._feed(adapter, [_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)])
        self.assertEqual(out["count"], 1)
        det = out["detections"][0]
        self.assertEqual(det["range"], 20.0)
        self.assertEqual(det["x"], 20.0)
        self.assertEqual(det["y"], 0.0)

    def test_30_deg_left_after_y_flip(self):
        # (b) 30 deg to the left is sensor-frame azimuth -30 deg
        # (sensor y points right, platform y points left): the world
        # point must land at (+17.32, +10.0) in platform coords.
        adapter = self._adapter()
        out = self._feed(adapter, [_FakeRadarDetection(
            20.0, -math.radians(30.0), 0.0, 0.0)])
        det = out["detections"][0]
        self.assertEqual(det["azimuthDeg"], -30.0)
        self.assertAlmostEqual(det["x"], 17.32, places=2)
        self.assertAlmostEqual(det["y"], 10.0, places=2)

    def test_radial_velocity_passes_through(self):
        # (c) CARLA radial velocity is passed through unchanged.
        adapter = self._adapter()
        out = self._feed(adapter, [_FakeRadarDetection(15.0, 0.0, 0.0, -3.5)])
        self.assertEqual(out["detections"][0]["velocity"], -3.5)

    def test_frame_timestamp_and_age(self):
        # (d) Native world elapsed time is independent of local Run time.
        adapter = self._adapter()
        out = self._feed(adapter, [_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)])
        self.assertEqual(out["frame"], 7)
        self.assertEqual(out["timestamp"], 10.4)
        self.assertEqual(out["measurementAgeS"], 0.1)

    def test_radar_age_unknown_without_confirmed_world_clock(self):
        adapter = self._adapter()
        adapter._radar_world_clock = None
        out = self._feed(adapter, [], frame=8)
        self.assertIsNone(out["measurementAgeS"])
        adapter._radar_world_clock = (7, 10.5)
        self.assertIsNone(adapter.latest_radar()["measurementAgeS"])

    def test_radar_generation_rejects_late_callback(self):
        adapter = self._adapter()
        epoch = adapter._radar_epoch
        adapter._clear_radar_source()
        adapter._on_radar(_FakeRadarFrame(
            frame=8, timestamp=10.5,
            detections=[_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)],
            transform=_radar_transform()), generation=epoch)
        self.assertEqual(adapter.latest_radar()["frame"], -1)

    def test_radar_generation_accepts_current_callback_and_rejects_old_frame(self):
        adapter = self._adapter()
        generation = adapter._radar_epoch
        adapter._on_radar(_FakeRadarFrame(
            frame=7, timestamp=10.4,
            detections=[_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)],
            transform=_radar_transform()), generation=generation)
        adapter._on_radar(_FakeRadarFrame(
            frame=6, timestamp=10.3,
            detections=[_FakeRadarDetection(30.0, 0.0, 0.0, 0.0)],
            transform=_radar_transform()), generation=generation)
        self.assertEqual(adapter.latest_radar()["frame"], 7)

    def test_radar_generation_rechecks_after_conversion(self):
        adapter = self._adapter()
        def transform_then_clear():
            adapter._clear_radar_source()
            return _radar_transform().get_matrix()
        data = _FakeRadarFrame(7, 10.4, [], SimpleNamespace(get_matrix=transform_then_clear))
        adapter._on_radar(data, generation=adapter._radar_epoch)
        self.assertEqual(adapter.latest_radar()["frame"], -1)

    def test_radar_uses_capture_transform_pitch_and_rejects_missing_transform(self):
        adapter = self._adapter()
        det = _FakeRadarDetection(20.0, 0.0, 0.0, 0.0)
        transform = SimpleNamespace(get_matrix=lambda: [
            [0, 0, -1, 2], [0, 1, 0, 0], [1, 0, 0, 1], [0, 0, 0, 1],
        ])
        out = self._feed(adapter, [det], transform=transform)
        self.assertEqual(out["detections"][0]["x"], 2)
        self.assertEqual(out["detections"][0]["z"], 21)
        adapter._on_radar(_FakeRadarFrame(8, 10.5, [det]))
        self.assertEqual(adapter.latest_radar()["frame"], 7)

    def test_step_reads_only_timestamp_for_its_native_frame(self):
        adapter = self._adapter()
        native = SimpleNamespace(frame=8, timestamp=SimpleNamespace(elapsed_seconds=100.05))
        adapter._radar_world_clock = None
        self._feed(adapter, [], frame=8, timestamp=100.0)
        self.assertIsNone(adapter.latest_radar()["measurementAgeS"])
        adapter.observe_clock(8, native)
        self.assertEqual(adapter.latest_radar()["measurementAgeS"], 0.05)
        adapter.observe_clock(9, native)
        self.assertIsNone(adapter.latest_radar()["measurementAgeS"])

    def test_stale_data_cleared_on_destroy(self):
        # (e) Ending a run must never leave stale radar behind.
        adapter = self._adapter()
        self._feed(adapter, [_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)])
        self.assertEqual(adapter.latest_radar()["count"], 1)
        asyncio.run(adapter.disconnect())
        self.assertEqual(adapter.latest_radar(),
                         {"frame": -1, "timestamp": 0.0,
                          "measurementAgeS": None, "count": 0,
                          "detections": []})
        self.assertEqual(adapter.snapshot()["sensors"]["radar"], "unavailable")
        self.assertEqual(adapter.snapshot()["sensors"]["radarDetections"], 0)

    def test_snapshot_radar_status(self):
        # (f) "unavailable" before any data, "ok" once a frame arrives.
        adapter = self._adapter()
        self.assertEqual(adapter.snapshot()["sensors"]["radar"],
                         "unavailable")
        self.assertEqual(adapter._radar_status(), "unavailable")
        self._feed(adapter, [_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)])
        self.assertEqual(adapter.snapshot()["sensors"]["radar"], "ok")
        self.assertEqual(adapter.snapshot()["sensors"]["radarDetections"], 1)
        self.assertEqual(adapter._radar_status(), "ok")

    def test_radar_error_stats_exact_match(self):
        # (g) Detections matching NPC truth exactly -> ~0 RMSE; with
        # no NPCs the RMSEs are None.
        adapter = self._adapter()
        detections = [
            _FakeRadarDetection(20.0, -math.radians(30.0), 0.0, 0.0),
            _FakeRadarDetection(20.0, 0.0, 0.0, 5.0),
        ]
        self._feed(adapter, detections, transform=_radar_transform(x=2.0))
        adapter._radar_world_clock = (7, 10.4)
        snap = {"frameId": 7, "ego": {"x": 0.0, "y": 0.0, "yaw": 0.0, "speed": 0.0},
                "npcs": [{"id": "1",
                          "x": 2.0 + 20.0 * math.cos(math.radians(30.0)),
                          "y": 10.0, "yaw": 0.0, "speed": 0.0},
                         {"id": "2", "x": 22.0, "y": 0.0, "yaw": 0.0,
                          "speed": 5.0}]}
        stats = adapter.radar_error_stats(snap)
        self.assertEqual(stats["count"], 2)
        # Position rounding contributes about 0.0005 degrees and 0.0005 m.
        for key in ("rangeRmseM", "bearingRmseDeg",
                    "radialVelocityRmseMs"):
            self.assertLess(stats[key], 0.001)
        self.assertEqual(stats["quality"], "approximate")
        self.assertEqual(stats["matchCoverage"], 1.0)
        empty = adapter.radar_error_stats(dict(snap, npcs=[]))
        self.assertEqual(empty["count"], 0)
        self.assertIsNone(empty["rangeRmseM"])
        self.assertIsNone(empty["bearingRmseDeg"])
        self.assertIsNone(empty["radialVelocityRmseMs"])

    def test_radar_error_stats_rejects_mismatched_truth_frame(self):
        adapter = self._adapter()
        self._feed(adapter, [_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)], frame=7)
        stats = adapter.radar_error_stats({"frameId": 8, "ego": {}, "npcs": []})
        self.assertEqual(stats["quality"], "unavailable")
        self.assertEqual(stats["reason"], "radar_and_truth_frame_mismatch")
        self.assertEqual(stats["measurementFrame"], 7)
        self.assertEqual(stats["truthFrame"], 8)
        adapter._radar_world_clock = (7, 11.0)
        stats = adapter.radar_error_stats({"frameId": 7, "ego": {}, "npcs": []})
        self.assertEqual(stats["reason"], "radar_and_truth_frame_mismatch")


class TestAdapterNoServer(unittest.TestCase):
    def test_status_disconnected(self):
        a = CARLAAdapter()
        st = asyncio.run(a.get_status())
        self.assertFalse(st["connected"])
        self.assertEqual(st["adapter"], "carla")
        self.assertFalse(st["capabilities"]["available"])

    def test_connect_refused_is_structured(self):
        # Even a reachable server cannot enable management-side native access.
        a = CARLAAdapter()
        res = asyncio.run(a.connect(
            {"host": "127.0.0.1", "port": 29999, "timeout": 2.0}))
        self.assertFalse(res["connected"])
        self.assertIn("127.0.0.1:29999", res["reason"])
        self.assertFalse(a.connected)

    def test_ops_without_connection_raise(self):
        a = CARLAAdapter()
        with self.assertRaises(RuntimeError):
            asyncio.run(a.start_run({"npcCount": 4}))
        with self.assertRaises(RuntimeError):
            asyncio.run(a.load_map("Town03"))

    def test_idle_snapshot_shape(self):
        # The idle snapshot must carry every key the frontend/WS expects.
        a = CARLAAdapter()
        snap = a.snapshot()
        for key in ("runId", "status", "frameId", "simulationTime", "ego",
                    "npcs", "trafficLight", "ttc", "collisions", "events",
                    "environment", "bsmCount", "sensors"):
            self.assertIn(key, snap)
        for key in ("x", "y", "yaw", "speed", "steer", "throttle",
                    "brake", "gear", "accel"):
            self.assertIn(key, snap["ego"])

    def test_sim_view_for_precision_endpoints(self):
        # precision_report / WS read adapter.sim.* — the view must exist
        # and answer even before any run.
        a = CARLAAdapter()
        self.assertEqual(a.sim.bsm_records, [])
        self.assertEqual(a.sim.environment["friction"], 0.8)
        self.assertEqual(a.sim.dynamics_model, "carla")
        stats = a.sim.step_time_stats()
        self.assertEqual(stats["count"], 0)

    def test_latest_lidar_empty(self):
        a = CARLAAdapter()
        self.assertEqual(a.latest_lidar(), {"frame": -1, "count": 0,
                                            "points": []})


if __name__ == "__main__":
    unittest.main()
