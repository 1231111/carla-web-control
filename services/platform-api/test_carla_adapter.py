"""Tests for the real CARLA adapter (Phase 5).

No CARLA server is needed: the mapping helpers are pure functions, and the
connection test only asserts the *failure* path (nothing listens on the
test port) is clean and structured. End-to-end runs against a real server
are covered by deploy/carla/README.md, not here.
Run:  cd services/platform-api && ../../.venv/bin/python -m unittest test_carla_adapter -v
"""

import asyncio
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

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

    def test_connection_and_npc_autopilot_use_the_same_explicit_dedicated_port(self):
        with patch.dict("os.environ", {"CARLA_TM_PORT": "8110"}):
            adapter = CARLAAdapter()
        settings = SimpleNamespace(synchronous_mode=False, fixed_delta_seconds=None)
        world = Mock()
        world.get_settings.return_value = settings
        client = Mock()
        client.load_world.return_value = world
        tm = client.get_trafficmanager.return_value
        carla_api = SimpleNamespace(Client=Mock(return_value=client))
        probe = Mock()
        with patch("socket.socket", return_value=probe):
            adapter._connect_blocking(carla_api, "fixture.invalid", 2000, "Town03", 1)
        client.get_trafficmanager.assert_called_once_with(8110)
        tm.set_hybrid_physics_mode.assert_called_once_with(False)
        probe.close.assert_called_once()
        self.assertTrue(settings.synchronous_mode)
        ego, npc = Mock(), Mock()
        world.spawn_actor.side_effect = [ego, npc]
        world.get_map.return_value.get_spawn_points.return_value = [object(), object()]
        blueprint = Mock()
        blueprint.id = "vehicle.audi.a2"
        blueprint.get_attribute.return_value = "4"
        world.get_blueprint_library.return_value.filter.return_value = [blueprint]
        adapter._carla, adapter._world, adapter._tm = carla_api, world, tm
        with patch.object(adapter, "_destroy_run_actors"), patch.object(adapter, "_attach_sensors"):
            adapter._start_run_blocking(1, 42)
        npc.set_autopilot.assert_called_once_with(True, 8110)
        tm.get_port.assert_not_called()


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
        adapter._ego = Mock()
        adapter._ego.get_transform.return_value = SimpleNamespace(
            location=SimpleNamespace(x=0, y=0), rotation=SimpleNamespace(yaw=0))
        adapter._ego.get_velocity.return_value = SimpleNamespace(x=0, y=0, z=0)
        adapter._world = Mock()
        adapter._world.tick.return_value = 8
        adapter._world.get_snapshot.return_value = SimpleNamespace(
            frame=8, timestamp=SimpleNamespace(elapsed_seconds=100.05))
        adapter._radar_world_clock = None
        self._feed(adapter, [], frame=8, timestamp=100.0)
        self.assertIsNone(adapter.latest_radar()["measurementAgeS"])
        adapter._tick_blocking()
        self.assertEqual(adapter.latest_radar()["measurementAgeS"], 0.05)
        adapter._world.tick.return_value = 9
        adapter._tick_blocking()
        self.assertIsNone(adapter.latest_radar()["measurementAgeS"])

    def test_stale_data_cleared_on_destroy(self):
        # (e) Ending a run must never leave stale radar behind.
        adapter = self._adapter()
        self._feed(adapter, [_FakeRadarDetection(20.0, 0.0, 0.0, 0.0)])
        self.assertEqual(adapter.latest_radar()["count"], 1)
        adapter._destroy_run_actors()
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
        # Nothing listens on this port: connect must fail cleanly and the
        # adapter must stay disconnected (no exception, no false claim).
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
