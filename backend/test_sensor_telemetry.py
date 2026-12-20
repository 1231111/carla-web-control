"""Real-measurement summaries with isolated clocks/Actors; no live CARLA access."""
from __future__ import annotations

import ast
import asyncio
from copy import deepcopy
import json
import math
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest

from backend.infrastructure.carla.sensor_telemetry import SensorTelemetry
from backend.test_lidar_payload import load_lidar_functions
from backend.test_lidar_lifecycle import load_functions


class SensorTelemetryTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.cache = SensorTelemetry(clock=lambda: 1700000000 + self.now, monotonic=lambda: self.now)
        self.configs = {kind: {"enabled": True} for kind in ("lidar", "camera", "radar", "gnss", "imu")}
        self.ids = {}

    def register(self, kind, attributes=None, parent=10, requires_ego=True):
        self.ids[kind] = 20 + len(self.ids)
        return self.cache.register(kind, self.ids[kind], parent, attributes, requires_ego=requires_ego)

    def snapshot(self, kind, **kwargs):
        args = dict(configs=self.configs, actor_ids=self.ids, ego_id=10, connected=True)
        args.update(kwargs)
        return self.cache.snapshot(**args)["sensors"][kind]

    def test_unmounted_disabled_and_unsupported_are_not_live(self):
        self.assertEqual(self.snapshot("gnss")["status"], "waiting")
        self.configs["radar"]["enabled"] = False
        self.assertEqual(self.snapshot("radar")["status"], "disabled")
        self.assertEqual(self.snapshot("ultrasonic")["status"], "not_connected")
        self.assertEqual(self.snapshot("ultrasonic")["values"], {})
        del self.configs["imu"]
        self.assertEqual(self.snapshot("imu")["status"], "not_connected")

    def test_zero_gnss_values_remain_real_and_no_rtk_is_invented(self):
        source = self.register("gnss", {"sensor_tick": "0.05"})
        self.assertTrue(self.cache.record("gnss", source, SimpleNamespace(latitude=0, longitude=0, altitude=0, frame=0, timestamp=0)))
        item = self.snapshot("gnss")
        self.assertEqual(item["values"], {"latitude_deg": 0, "longitude_deg": 0, "altitude_m": 0})
        self.assertEqual(item["frame"], 0)
        self.assertEqual(item["measurement_time"], 0)
        self.assertEqual(item["status"], "live")
        self.assertEqual(item["config"], {"configured_hz": 20})
        self.assertNotIn("rtk", json.dumps(item).lower())
        self.assertNotIn("hdop", json.dumps(item).lower())

    def test_actual_attributes_and_16_bin_histogram_match_sampled_returns(self):
        source = self.register("lidar", {"range": "80", "channels": "128", "rotation_frequency": "10", "points_per_second": "560000"})
        points = [[0, 0, 0], [5, 0, 0], [79, 0, 0], [80, 0, 0]]
        histogram = self.cache.lidar_histogram(source)
        ns, _failures = load_lidar_functions()
        ns["decode_lidar_frame"](b"".join(struct.pack("<4f", *point, .5) for point in points), histogram=histogram)
        self.cache.record("lidar", source, SimpleNamespace(frame=7, timestamp=2.5), points=points, raw_count=126842, histogram=histogram)
        item = self.snapshot("lidar")
        self.assertEqual(item["values"]["point_count"], 126842)
        self.assertEqual(item["values"]["displayed_point_count"], 4)
        histogram = item["values"]["histogram"]
        self.assertEqual(len(histogram["bins"]), 16)
        self.assertEqual(sum(histogram["bins"]), 4)
        self.assertEqual(histogram["bins"][0:2], [1, 1])
        self.assertEqual(histogram["bins"][-1], 2)
        self.assertEqual(histogram["source"], "sampled_returns")
        self.assertEqual(item["config"]["channels"], 128)
        points.append([30, 0, 0])
        self.assertEqual(sum(self.snapshot("lidar")["values"]["histogram"]["bins"]), 4)
        self.assertNotIn("points", self.cache._frames["lidar"])

    def test_empty_lidar_scan_is_an_actual_live_measurement(self):
        source = self.register("lidar", {"range": "80"})
        self.cache.record("lidar", source, SimpleNamespace(frame=9), points=[], raw_count=0, histogram=self.cache.lidar_histogram(source))
        item = self.snapshot("lidar")
        self.assertEqual(item["status"], "live")
        self.assertEqual(item["values"]["point_count"], 0)
        self.assertEqual(sum(item["values"]["histogram"]["bins"]), 0)

    def test_radar_values_preserve_units_and_are_bounded(self):
        source = self.register("radar", {"range": "100", "sensor_tick": "0.1"})
        data = [SimpleNamespace(depth=i, velocity=-i, azimuth=.1, altitude=-.2) for i in range(100)]
        self.cache.record("radar", source, data)
        item = self.snapshot("radar")
        self.assertEqual(item["values"]["detection_count"], 100)
        self.assertEqual(len(item["values"]["returns"]), 32)
        self.assertEqual(item["values"]["returns"][0], {"depth_m": 0, "velocity_mps": 0, "azimuth_rad": .1, "altitude_rad": -.2})
        self.assertEqual(item["values"]["returns"][-1]["velocity_mps"], -31)
        self.cache.record("radar", source, [])
        self.assertEqual(self.snapshot("radar")["values"], {"detection_count": 0, "returns": []})

    def test_imu_measurements_preserve_radians_and_acceleration(self):
        source = self.register("imu")
        self.cache.record("imu", source, SimpleNamespace(accelerometer=SimpleNamespace(x=0, y=1, z=9.81),
                           gyroscope=SimpleNamespace(x=-.3, y=0, z=1), compass=math.pi))
        item = self.snapshot("imu")
        self.assertEqual(item["values"]["accelerometer_mps2"]["z"], 9.81)
        self.assertEqual(item["values"]["gyroscope_radps"]["x"], -.3)
        self.assertEqual(item["values"]["compass_rad"], math.pi)

    def test_arrival_rate_and_staleness_use_monotonic_clock(self):
        source = self.register("camera", {"image_size_x": "1280", "image_size_y": "720", "sensor_tick": "0.05"})
        image = SimpleNamespace(width=1280, height=720)
        self.assertEqual(self.snapshot("camera")["status"], "waiting")
        self.cache.record("camera", source, image)
        self.assertIsNone(self.snapshot("camera")["measured_hz"])
        self.now += .05
        self.cache.record("camera", source, image)
        self.assertAlmostEqual(self.snapshot("camera")["measured_hz"], 20)
        self.now += 3
        item = self.snapshot("camera")
        self.assertEqual(item["status"], "stale")
        self.assertGreaterEqual(item["age_ms"], 3000)
        self.assertNotIn("confidence", json.dumps(item))
        self.assertNotIn("detection", json.dumps(item))

    def test_generation_and_parent_ego_prevent_old_data_reuse(self):
        source = self.register("gnss")
        data = SimpleNamespace(latitude=30, longitude=120, altitude=3)
        self.cache.record("gnss", source, data)
        self.assertEqual(self.snapshot("gnss")["generation"], source[2])
        self.assertEqual(self.snapshot("gnss", ego_id=999)["values"], {})
        self.assertEqual(self.snapshot("gnss", connected=False)["status"], "waiting")
        replacement = self.cache.register("gnss", source[0], 10)
        self.assertNotEqual(source, replacement)
        self.assertFalse(self.cache.record("gnss", source, data))
        self.assertEqual(self.snapshot("gnss")["status"], "waiting")
        self.assertTrue(self.cache.record("gnss", replacement, data))
        self.assertEqual(self.snapshot("gnss")["generation"], replacement[2])
        self.cache.invalidate("gnss")
        self.assertFalse(self.cache.record("gnss", replacement, data))
        self.assertEqual(self.snapshot("gnss")["values"], {})

    def test_record_cannot_publish_after_replacement_during_processing(self):
        source = self.register("radar")
        class ReplacedDuringIteration:
            def __iter__(inner):
                self.cache.register("radar", source[0], source[1])
                yield SimpleNamespace(depth=5, velocity=2)
        self.assertFalse(self.cache.record("radar", source, ReplacedDuringIteration()))
        self.assertEqual(self.snapshot("radar")["values"], {})

    def test_out_of_order_measurement_does_not_replace_newest_frame(self):
        source = self.register("camera")
        self.cache.record("camera", source, SimpleNamespace(width=640, height=480, frame=4))
        self.assertFalse(self.cache.record("camera", source, SimpleNamespace(width=1280, height=720, frame=3)))
        item = self.snapshot("camera")
        self.assertEqual(item["frame"], 4)
        self.assertEqual(item["values"]["width"], 640)

    def test_nonfinite_measurement_and_configured_fault_are_explicit(self):
        source = self.register("gnss")
        self.cache.record("gnss", source, SimpleNamespace(latitude=math.nan, longitude=120, altitude=3))
        item = self.snapshot("gnss")
        self.assertEqual(item["status"], "fault")
        self.assertEqual(item["values"], {})
        self.cache.record("gnss", source, SimpleNamespace(latitude=0, longitude=0, altitude=0))
        self.assertEqual(self.snapshot("gnss")["status"], "live")
        self.configs["gnss"]["fault"] = "offline"
        self.assertEqual(self.snapshot("gnss")["status"], "fault")
        json.dumps(self.cache.snapshot(configs=self.configs, actor_ids=self.ids, ego_id=10, connected=True), allow_nan=False)

    def test_clear_invalidates_all_sources_and_snapshot_copies_nested_values(self):
        source = self.register("imu")
        data = SimpleNamespace(accelerometer=SimpleNamespace(x=1, y=2, z=3),
                               gyroscope=SimpleNamespace(x=0, y=0, z=0), compass=0)
        self.cache.record("imu", source, data)
        item = self.snapshot("imu")
        item["values"]["accelerometer_mps2"]["x"] = 999
        self.assertEqual(self.snapshot("imu")["values"]["accelerometer_mps2"]["x"], 1)
        self.cache.clear()
        self.assertFalse(self.cache.record("imu", source, data))
        self.assertEqual(self.snapshot("imu")["values"], {})

    def test_spectator_camera_is_identified_without_claiming_ego_mount(self):
        source = self.register("camera", parent=99, requires_ego=False)
        self.cache.record("camera", source, SimpleNamespace(width=640, height=480))
        item = self.snapshot("camera", ego_id=None)
        self.assertEqual(item["status"], "live")
        self.assertEqual(item["parent_id"], 99)

    def test_rolling_frequency_storage_is_bounded(self):
        source = self.register("camera")
        for _ in range(1000):
            self.now += .001
            self.cache.record("camera", source, SimpleNamespace(width=640, height=480))
        self.assertLessEqual(len(self.cache._arrivals["camera"]), 64)


class BootstrapTelemetryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.ns, self.failures = load_lidar_functions()
        self.state = self.ns["state"]
        self.cache = SensorTelemetry()
        self.ns["_sensor_telemetry"] = self.cache
        self.path = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
        load_functions(self.path, {"record_raw_sensor"}, self.ns)

    def test_spectator_media_has_its_own_world_parent_and_generation(self):
        from fastapi.responses import Response
        state = self.state
        state.world, state.camera, state.camera_anchor = (SimpleNamespace(id=n) for n in (77, 26, 25))
        state.ego, state.runtime_cache = None, {}
        token = self.cache.register("camera", 26, 25, requires_ego=False)
        state.camera_view_registration = ("77", token)
        self.ns.update(connection_health_snapshot=lambda *a, **k: {"connected": True},
                       latest_sensor_telemetry_snapshot=lambda **kwargs: {}, Response=Response,
                       _camera_detector=SimpleNamespace(snapshot=lambda **kwargs: {}))
        load_functions(self.path, {"telemetry_source_matches", "camera_view_source", "sensor_channel_snapshot"}, self.ns)
        channel = self.ns["sensor_channel_snapshot"]()["sensor_session"]
        self.assertFalse(channel["active"])
        self.assertEqual((channel["camera_mode"], channel["camera_parent_id"], channel["camera_generation"]),
                         ("spectator", 25, token[2]))
        node = next(n for n in ast.parse(self.path.read_text(encoding="utf-8-sig")).body
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "camera_observer_frame")
        node.decorator_list = []
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(self.path), "exec"), self.ns)
        endpoint = self.ns["camera_observer_frame"]
        def read(**kw):
            params = dict(world_id="77", camera_id=26, parent_id=25, generation=token[2])
            return asyncio.run(endpoint(**{**params, **kw}))
        self.ns["_live_video_encoder"] = SimpleNamespace(snapshot_jpeg=lambda source: None)
        self.assertEqual(read().status_code, 204)
        self.ns["_live_video_encoder"].snapshot_jpeg = lambda source: (112, b"pixels") if source == token else None
        self.assertEqual((read().body, read().headers["X-AIStar-Frame"]), (b"pixels", "112"))
        self.assertEqual(read(after_frame=111).body, b"pixels")
        async def wait_new_frame(source, cursor, wait_ms):
            self.assertEqual((source, cursor, wait_ms), (token, 112, 200))
            return 113, b"new pixels"
        self.ns["_live_video_encoder"].wait_snapshot_jpeg = wait_new_frame
        self.assertEqual(read(after_frame=112, wait_ms=200).body, b"new pixels")
        for cursor in (112, 113):
            response = read(after_frame=cursor)
            self.assertEqual((response.status_code, response.body), (204, b""))
        self.assertEqual(read(world_id="100", after_frame=112).status_code, 409)
        for other in ({"world_id": "100"}, {"parent_id": 13}, {"generation": token[2]+1}):
            self.assertEqual(read(**other).status_code, 409)
        state.ego = SimpleNamespace(id=37)
        self.assertEqual(read().status_code, 409)
        self.assertIsNone(self.ns["sensor_channel_snapshot"]()["sensor_session"]["camera_mode"])
        state.ego = None
        self.cache.invalidate("camera")
        self.assertEqual(read().status_code, 409)

    def test_lidar_reuses_decoded_points_and_invalidates_during_cleanup(self):
        source = self.cache.register("lidar", 20, 10, {"range": "80"})
        self.ns["lidar_callback"](SimpleNamespace(raw_data=struct.pack("<4f", 5, 0, 0, .5), frame=11), 20, 10, 1, telemetry_source=source)
        args = dict(configs={"lidar": {"enabled": True}}, actor_ids={"lidar": 20}, ego_id=10, connected=True)
        item = self.cache.snapshot(**args)["sensors"]["lidar"]
        self.assertEqual(item["frame"], 11)
        self.assertEqual(item["values"]["point_count"], 1)
        load_functions(self.path, {"cleanup_actor", "cleanup_sensor_actor"}, self.ns)
        self.ns["cleanup_sensor_actor"]("lidar")
        self.assertFalse(self.cache.accepts("lidar", source))
        self.assertEqual(self.cache.snapshot(**args)["sensors"]["lidar"]["values"], {})
        self.assertEqual(self.failures, [])

    def test_camera_arrivals_record_before_encoding_throttle_and_reject_old_parent(self):
        self.state.camera = SimpleNamespace(id=30)
        self.state.camera_anchor = None
        self.state.stream_config = {"fps": 20}
        self.state.last_frame_time = math.inf  # every frame skips encoding
        self.state.last_error = None
        load_functions(self.path, {"camera_callback", "telemetry_source_matches"}, self.ns)
        source = self.cache.register("camera", 30, 10)
        image = SimpleNamespace(width=1280, height=720, frame=123, timestamp=4)
        self.ns["camera_callback"](image, source)
        args = dict(configs={"camera": {"enabled": True}}, actor_ids={"camera": 30}, ego_id=10, connected=True)
        self.assertEqual(self.cache.snapshot(**args)["sensors"]["camera"]["frame"], 123)
        self.state.ego = SimpleNamespace(id=999)
        image.frame = 124
        self.ns["camera_callback"](image, source)
        self.assertEqual(self.cache.snapshot(**args)["sensors"]["camera"]["frame"], 123)

    def test_generic_callback_checks_current_actor_parent_before_recording(self):
        self.state.camera = None
        self.state.sensor_actors["gnss"] = SimpleNamespace(id=40)
        load_functions(self.path, {"sensor_telemetry_callback", "telemetry_source_matches"}, self.ns)
        source = self.cache.register("gnss", 40, 10)
        data = SimpleNamespace(latitude=30, longitude=120, altitude=8, frame=2)
        self.ns["sensor_telemetry_callback"]("gnss", data, source)
        args = dict(configs={"gnss": {"enabled": True}}, actor_ids={"gnss": 40}, ego_id=10, connected=True)
        self.assertEqual(self.cache.snapshot(**args)["sensors"]["gnss"]["frame"], 2)
        self.state.ego = None
        data.frame = 3
        self.ns["sensor_telemetry_callback"]("gnss", data, source)
        self.assertEqual(self.cache.snapshot(**args)["sensors"]["gnss"]["frame"], 2)

    def test_endpoint_returns_the_same_cached_contract_without_engine_calls(self):
        self.ns["sensor_telemetry_snapshot"] = lambda: {"received_at": 123, "sensors": {}}
        load_functions(self.path, {"sensors_telemetry"}, self.ns)
        self.assertEqual(self.ns["sensors_telemetry"](), {"received_at": 123, "sensors": {}})

    def test_independent_snapshot_masks_measurements_when_rpc_is_known_disconnected(self):
        self.state.camera = None
        self.state.world = object()
        self.state.phase = "摄像机流已就绪"
        self.state.sensors = {"lidar": {"enabled": True}}
        self.ns["runtime_status"] = lambda: {"rpc_port_open": False}
        load_functions(self.path, {"sensor_telemetry_snapshot"}, self.ns)
        source = self.cache.register("lidar", 20, 10, {"range": "80"})
        self.cache.record("lidar", source, SimpleNamespace(frame=2), points=[], raw_count=0,
                          histogram=self.cache.lidar_histogram(source))
        self.assertEqual(self.ns["sensor_telemetry_snapshot"]()["sensors"]["lidar"]["status"], "waiting")
        self.ns["runtime_status"] = lambda: {"rpc_port_open": True}
        self.assertEqual(self.ns["sensor_telemetry_snapshot"]()["sensors"]["lidar"]["status"], "live")
        self.state.phase = "等待 CARLA 重启"
        self.assertEqual(self.ns["sensor_telemetry_snapshot"]()["sensors"]["lidar"]["values"], {})

    def test_latest_callback_summary_uses_local_health_without_runtime_or_engine_probes(self):
        self.state.runtime_cache = {"rpc_port_open": True}
        self.ns["runtime_status"] = lambda: self.fail("Telemetry read must not probe processes or ports")
        received = []
        self.ns["connection_health_snapshot"] = lambda runtime, **kwargs: {"connected": runtime["rpc_port_open"]}
        self.ns["sensor_telemetry_snapshot"] = lambda **kwargs: received.append(kwargs) or {"sensors": {}}
        load_functions(self.path, {"latest_sensor_telemetry_snapshot"}, self.ns)
        self.assertEqual(self.ns["latest_sensor_telemetry_snapshot"](), {"sensors": {}})
        self.assertEqual(received, [{"connected": True, "session_only": False}])
        self.state.runtime_cache["rpc_port_open"] = False
        self.ns["latest_sensor_telemetry_snapshot"]()
        self.assertEqual(received[-1], {"connected": False, "session_only": False})

    def test_fast_session_requires_local_rpc_health_even_when_old_actors_remain(self):
        self.state.world = SimpleNamespace(id=123)
        self.state.camera = SimpleNamespace(id=30)
        self.state.runtime_cache = {"rpc_port_open": True}
        self.ns["runtime_status"] = lambda: self.fail("Fast channel must not probe the engine")
        self.ns["connection_health_snapshot"] = lambda runtime, **kwargs: {"connected": runtime["rpc_port_open"]}
        self.ns["latest_sensor_telemetry_snapshot"] = lambda **kwargs: {"sensors": {}}
        self.ns["_camera_detector"] = SimpleNamespace(snapshot=lambda **kwargs: {"status": "waiting"})
        self.ns["_realtime_cache"] = SimpleNamespace(read_vehicle=lambda: {
            "ego": {"id": 10}, "connected": True,
            "status_freshness": {"sequence": 7, "age_ms": 123}})
        load_functions(self.path, {"sensor_channel_snapshot", "camera_view_source"}, self.ns)
        channel = self.ns["sensor_channel_snapshot"]()
        self.assertTrue(channel["sensor_session"]["active"])
        self.assertEqual(channel["sensor_session"]["world_id"], "123")
        self.assertEqual(channel["engine_health"]["source"], "local_connection_health")
        self.assertEqual(channel["engine_health"]["world_id"], "123")
        self.assertEqual(channel["vehicle_status"]["ego"]["id"], 10)
        self.assertEqual(channel["vehicle_status"]["status_freshness"]["age_ms"], 123)
        self.state.runtime_cache["rpc_port_open"] = False
        inactive = self.ns["sensor_channel_snapshot"]()
        self.assertFalse(inactive["sensor_session"]["active"])
        self.assertIsNone(inactive["vehicle_status"]["ego"])
        self.assertFalse(inactive["vehicle_status"]["connected"])

    def test_camera_detector_admits_image_before_reading_large_raw_buffer(self):
        self.state.camera = SimpleNamespace(id=30)
        self.state.camera_anchor = None
        self.state.stream_config = {"fps": 15}
        self.state.last_frame_time = math.inf
        submitted = []
        self.ns["_camera_detector"] = SimpleNamespace(set_source=lambda token: None,
            submit_image=lambda image, token: submitted.append((image, token)))
        self.ns["camera_fault_config"] = lambda: {"enabled": True, "fault": "none"}
        load_functions(self.path, {"camera_callback", "telemetry_source_matches"}, self.ns)
        source = self.cache.register("camera", 30, 10)
        image = SimpleNamespace(width=2560, height=1440, frame=123, timestamp=4)
        self.ns["camera_callback"](image, source)
        self.assertEqual(submitted, [(image, source)])
        self.assertEqual(self.failures, [])

    def test_configured_period_sets_delay_and_stop_without_following_slow_actual_rate(self):
        cache = SensorTelemetry(clock=lambda: self.now + 1000, monotonic=lambda: self.now)
        self.now = 10.0
        source = cache.register("camera", 30, 10, {"sensor_tick": "0.05"})
        cache.record("camera", source, SimpleNamespace(width=1280, height=720))
        args = dict(configs={"camera": {"enabled": True}}, actor_ids={"camera": 30}, ego_id=10, connected=True)
        self.now = 10.5
        item = cache.snapshot(**args)["sensors"]["camera"]
        self.assertEqual(item["status"], "delayed")
        self.assertEqual(item["timing"]["expected_period_ms"], 50)
        self.now = 11.5
        self.assertEqual(cache.snapshot(**args)["sensors"]["camera"]["status"], "stale")


if __name__ == "__main__":
    unittest.main()
