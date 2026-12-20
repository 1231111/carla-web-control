"""Gateway contract regression with isolated caches; never import live bootstrap."""
from __future__ import annotations

import ast
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
import uuid

from fastapi import FastAPI

from backend.application.runtime.engine_session import EngineSessionService, EngineSessionUnavailable
from backend.application.runtime.execution_service import ExecutionService
from backend.infrastructure.carla.proximity_sensor import ProximitySensor
from backend.infrastructure.carla.sensor_telemetry import SensorTelemetry
from backend.infrastructure.perception.camera_detector import CameraDetector
from backend.interfaces.http import engine_session_controller as controller


WORLD = "18446744073709551615"


def channel():
    return {"sensor_session": {"world_id": WORLD, "ego_id": 34, "camera_id": 42, "active": True},
        "engine_health": {"world_id": WORLD, "connected": True},
        "vehicle_status": {"world_id": WORLD, "connected": True, "ego": {"id": 34},
            "frame_id": 789120, "simulation_time": 88024.32749214023,
            "status_freshness": {"state": "live", "age_ms": 73.5, "updated_at": 100.}},
        "sensor_telemetry": {"sensors": {
            "camera": {"sensor_id": 42, "parent_id": 34, "generation": 3,
                "frame": 789119, "age_ms": 150., "status": "delayed"},
            "lidar": {"sensor_id": 28, "parent_id": 34, "generation": 4,
                "frame": 789120, "age_ms": 21., "status": "live"},
            "ultrasonic": {"sensor_id": None, "parent_id": 34, "source_identity": {
                "world_id": WORLD, "parent_id": 34, "generation": 6},
                "frame": 789100, "age_ms": 1000., "status": "delayed"}}},
        "camera_detection": {"model": "YOLOX-S COCO", "model_id": "yolox_s",
            "input_width": 640, "input_height": 640, "confidence_threshold": .35,
            "camera_id": 42, "parent_id": 34, "generation": 3,
            "inference_ms": 285.31, "measured_hz": 2.21, "status": "live"}}


class SessionContractTests(unittest.TestCase):
    def test_exact_contract_keeps_64_bit_world_and_real_observation_values(self):
        data = channel()
        before = deepcopy(data)
        service = EngineSessionService(lambda: data, clock=lambda: 123.5)
        result = service.snapshot()
        self.assertEqual(set(result), {"schemaVersion", "gatewayId", "engine", "connected", "observedAt",
            "source", "clock", "sensors", "detector", "capabilities", "limitations"})
        self.assertEqual(result["schemaVersion"], "1.0")
        self.assertEqual(str(uuid.UUID(result["gatewayId"])), result["gatewayId"])
        self.assertEqual(result["engine"], "carla")
        self.assertTrue(result["connected"])
        self.assertEqual(result["source"], {"worldId": WORLD, "egoId": 34, "cameraId": 42})
        self.assertEqual(result["observedAt"], 123.5)
        self.assertEqual(result["clock"], {"frame": 789120, "simulationTime": 88024.32749214023, "ageMs": 73.5})
        self.assertEqual(result["detector"], {"model": "YOLOX-S COCO", "modelId": "yolox_s",
            "inputWidth": 640, "inputHeight": 640, "confidenceThreshold": .35,
            "inferenceMs": 285.31, "measuredHz": 2.21})
        for sensor in result["sensors"]:
            self.assertEqual(set(sensor), {"kind", "sensorId", "parentId", "generation", "frame", "ageMs", "status"})
        self.assertEqual(result["sensors"][2]["generation"], 6)
        self.assertIsNone(result["sensors"][2]["sensorId"])
        self.assertEqual(data, before)
        self.assertEqual(service.snapshot()["gatewayId"], result["gatewayId"])
        self.assertNotEqual(EngineSessionService(channel).gateway_id, result["gatewayId"])

    def test_health_and_session_source_must_both_confirm_connection(self):
        for mutate in (
            lambda d: d["engine_health"].update(connected=False),
            lambda d: d["engine_health"].update(connected=1),
            lambda d: d["engine_health"].update(world_id="100"),
            lambda d: d["sensor_session"].update(active=False),
            lambda d: d["sensor_session"].update(ego_id=None),
            lambda d: d["sensor_session"].update(world_id="world-a"),
        ):
            with self.subTest(mutate=mutate):
                data = channel(); mutate(data)
                result = EngineSessionService(lambda: data).snapshot()
                self.assertFalse(result["connected"])
                self.assertEqual(result["clock"], {"frame": None, "simulationTime": None, "ageMs": None})
                for sensor in result["sensors"]:
                    self.assertIsNone(sensor["frame"])
                    self.assertIsNone(sensor["ageMs"])
                    self.assertIsNone(sensor["sensorId"])
                self.assertIsNone(result["detector"]["inferenceMs"])

    def test_old_vehicle_world_ego_or_cache_fault_never_supplies_current_clock(self):
        for mutate in (
            lambda d: d["vehicle_status"].update(world_id="1"),
            lambda d: d["vehicle_status"].update(ego={"id": 99}),
            lambda d: d["vehicle_status"].update(connected=False),
            lambda d: d["vehicle_status"]["status_freshness"].update(age_ms=None),
            lambda d: d["vehicle_status"]["status_freshness"].update(state="fault"),
            lambda d: d["vehicle_status"].pop("world_id"),
        ):
            with self.subTest(mutate=mutate):
                data = channel(); mutate(data)
                result = EngineSessionService(lambda: data).snapshot()
                self.assertTrue(result["connected"], "Engine health and vehicle cache freshness are distinct")
                self.assertIsNone(result["clock"]["frame"])

    def test_independent_sensor_and_detector_remain_current_when_vehicle_clock_is_unavailable(self):
        data = channel()
        data["vehicle_status"] = {"status_freshness": {"state": "waiting", "age_ms": None}}
        result = EngineSessionService(lambda: data).snapshot()
        self.assertTrue(result["connected"])
        self.assertEqual(result["clock"], {"frame": None, "simulationTime": None, "ageMs": None})
        sensors = {item["kind"]: item for item in result["sensors"]}
        self.assertEqual(sensors["lidar"]["frame"], 789120)
        self.assertEqual(sensors["lidar"]["status"], "live")
        self.assertEqual(sensors["lidar"]["ageMs"], 21.)
        self.assertEqual(result["detector"]["inferenceMs"], 285.31)
        self.assertEqual(result["detector"]["measuredHz"], 2.21)

    def test_unchanged_cached_age_is_never_renewed_by_new_http_observation(self):
        data = channel()
        now = [1000.]
        service = EngineSessionService(lambda: data, clock=lambda: now[0])
        first = service.snapshot()
        now[0] = 2000.
        second = service.snapshot()
        self.assertEqual(first["clock"], second["clock"])
        self.assertNotEqual(first["observedAt"], second["observedAt"])
        data["vehicle_status"]["status_freshness"].update(state="stale", age_ms=4000.)
        self.assertEqual(service.snapshot()["clock"]["ageMs"], 4000.)

    def test_switched_camera_generation_parent_and_ray_world_are_source_bound(self):
        for mutate in (
            lambda d: d["sensor_telemetry"]["sensors"]["camera"].update(sensor_id=41),
            lambda d: d["camera_detection"].update(generation=2),
            lambda d: d["camera_detection"].update(parent_id=35),
        ):
            data = channel(); mutate(data)
            self.assertIsNone(EngineSessionService(lambda: data).snapshot()["detector"]["inferenceMs"])
        data = channel()
        data["sensor_telemetry"]["sensors"]["lidar"]["parent_id"] = 99
        data["sensor_telemetry"]["sensors"]["ultrasonic"]["source_identity"]["world_id"] = "1"
        sensors = {item["kind"]: item for item in EngineSessionService(lambda: data).snapshot()["sensors"]}
        self.assertIsNone(sensors["lidar"]["frame"])
        self.assertIsNone(sensors["ultrasonic"]["frame"])
        self.assertEqual(sensors["camera"]["frame"], 789119)
        for invalid in ({"parent_id": 99}, {"generation": True}):
            data = channel()
            data["sensor_telemetry"]["sensors"]["ultrasonic"]["source_identity"].update(invalid)
            sensors = {item["kind"]: item for item in EngineSessionService(lambda: data).snapshot()["sensors"]}
            self.assertIsNone(sensors["ultrasonic"]["frame"])

    def test_all_missing_values_are_null_without_fabricated_model_clock_or_live_state(self):
        result = EngineSessionService(lambda: {}).snapshot()
        self.assertFalse(result["connected"])
        self.assertEqual(result["source"], {"worldId": None, "egoId": None, "cameraId": None})
        self.assertTrue(all(value is None for value in result["clock"].values()))
        self.assertTrue(all(value is None for value in result["detector"].values()))
        self.assertEqual(result["sensors"], [])
        data = channel(); data["camera_detection"] = {}
        self.assertTrue(all(value is None for value in EngineSessionService(lambda: data).snapshot()["detector"].values()))

    def test_bool_nonfinite_negative_or_numeric_string_measurements_are_not_real_values(self):
        for invalid in (True, False, -1, "5", float("nan"), float("inf")):
            data = channel()
            data["vehicle_status"]["frame_id"] = invalid
            data["vehicle_status"]["simulation_time"] = invalid
            data["camera_detection"]["inference_ms"] = invalid
            data["sensor_telemetry"]["sensors"]["camera"]["frame"] = invalid
            result = EngineSessionService(lambda: data).snapshot()
            self.assertIsNone(result["clock"]["frame"])
            self.assertIsNone(result["clock"]["simulationTime"])
            self.assertIsNone(result["detector"]["inferenceMs"])
            self.assertIsNone(result["sensors"][0]["frame"])
            self.assertEqual(result["sensors"][0]["status"], "waiting")
        data = channel(); data["sensor_session"].update(world_id=True, ego_id=True, camera_id=False)
        result = EngineSessionService(lambda: data).snapshot()
        self.assertEqual(result["source"], {"worldId": None, "egoId": None, "cameraId": None})
        self.assertFalse(result["connected"])
        data = channel(); data["vehicle_status"].update(frame_id=0, simulation_time=0)
        data["vehicle_status"]["status_freshness"]["age_ms"] = 0
        self.assertEqual(EngineSessionService(lambda: data).snapshot()["clock"], {"frame": 0, "simulationTime": 0, "ageMs": 0})
        data["camera_detection"]["inference_ms"] = 10 ** 1000
        self.assertIsNone(EngineSessionService(lambda: data).snapshot()["detector"]["inferenceMs"])

    def test_numeric_ids_are_js_safe_and_world_id_is_uint64_decimal(self):
        for value in (1 << 53, -1, True, 42.0):
            data = channel()
            data["sensor_session"].update(ego_id=value, camera_id=value)
            result = EngineSessionService(lambda: data).snapshot()
            self.assertIsNone(result["source"]["egoId"])
            self.assertIsNone(result["source"]["cameraId"])
            self.assertFalse(result["connected"])
        for value in (1 << 64, str(1 << 64), "9" * 1000, -1, "-1", "1.0", True, 1.0):
            data = channel()
            data["sensor_session"]["world_id"] = value
            result = EngineSessionService(lambda: data).snapshot()
            self.assertIsNone(result["source"]["worldId"])
            self.assertFalse(result["connected"])
        data = channel()
        data["sensor_session"]["world_id"] = int(WORLD)
        data["engine_health"]["world_id"] = "00" + WORLD
        self.assertEqual(EngineSessionService(lambda: data).snapshot()["source"]["worldId"], WORLD)

    def test_callback_fault_or_invalid_channel_is_explicit_unavailable(self):
        def fail():
            raise RuntimeError("cache failed")
        for reader in (fail, lambda: [], lambda: None):
            with self.assertRaises(EngineSessionUnavailable):
                EngineSessionService(reader).snapshot()

    def test_only_observation_is_supported_and_limitations_name_unimplemented_execution(self):
        result = EngineSessionService(channel).snapshot()
        self.assertEqual(result["capabilities"], {"observe": True, "runLifecycle": False,
            "synchronousStep": False, "pause": False, "rawRecording": False, "algorithmExecution": False})
        self.assertTrue(all(isinstance(value, bool) for value in result["capabilities"].values()))
        joined = " ".join(result["limitations"])
        for expected in ("Run", "20Hz", "归档", "超声近似"):
            self.assertIn(expected, joined)

    def test_opted_in_capabilities_still_do_not_claim_algorithm_or_recording(self):
        for enabled in (False, True):
            result = EngineSessionService(channel, execution_status=lambda: {
                "enabled": enabled, "providerCapabilities": {"runLifecycle": True, "pause": True,
                    "synchronousStep": True, "rawRecording": True, "algorithmExecution": True}}).snapshot()
            self.assertEqual(result["capabilities"]["runLifecycle"], enabled)
            self.assertEqual(result["capabilities"]["pause"], enabled)
            self.assertEqual(result["capabilities"]["synchronousStep"], enabled)
            self.assertFalse(result["capabilities"]["rawRecording"])
            self.assertFalse(result["capabilities"]["algorithmExecution"])
            self.assertEqual(result["clock"]["frame"], 789120)
        self.assertIn("external-step", " ".join(result["limitations"]))

    def test_execution_capability_reader_fault_does_not_publish_enabled_state(self):
        def fail():
            raise RuntimeError("fixture unavailable")
        with self.assertRaises(EngineSessionUnavailable):
            EngineSessionService(channel, execution_status=fail).snapshot()

    def test_existing_local_sensor_channel_path_does_not_invoke_engine_getters(self):
        path = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == "sensor_channel_snapshot")
        class LocalWorld:
            id = int(WORLD)
            def __getattr__(self, name):
                raise AssertionError("No engine getter is permitted: " + name)
        data = channel()
        state = NS(world=LocalWorld(), ego=NS(id=34), camera=NS(id=42), runtime_cache={})
        namespace = {"state": state, "time": NS(time=lambda: 123.), "camera_view_source": lambda: None,
            "connection_health_snapshot": lambda *args, **kwargs: deepcopy(data["engine_health"]),
            "_fast_vehicle_cache": NS(read_vehicle=lambda: deepcopy(data["vehicle_status"])),
            "latest_sensor_telemetry_snapshot": lambda **kw: deepcopy(data["sensor_telemetry"]),
            "_camera_detector": NS(snapshot=lambda **kw: deepcopy(data["camera_detection"]))}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
        result = EngineSessionService(namespace["sensor_channel_snapshot"]).snapshot()
        self.assertTrue(result["connected"])
        self.assertEqual(result["clock"]["frame"], 789120)

    def test_capability_observations_do_not_copy_leases_or_scan_receipts(self):
        provider = NS(capabilities=lambda: {"runLifecycle": True, "pause": True, "synchronousStep": True})
        service = ExecutionService(channel, provider, NS(snapshot=lambda: {}), enabled=True)
        status = service.status()
        service.kernel.snapshot = lambda: self.fail("Session reads must not copy the full command ledger")
        self.assertEqual(service.capability_status(), {key: status[key] for key in ("enabled", "providerCapabilities")})
        service.enabled = False
        self.assertFalse(service.capability_status()["enabled"])

    def test_session_projection_preserves_source_clock_age_and_faults_without_copying_display_payloads(self):
        fixture = session_fixture()
        def snapshot(compact):
            return EngineSessionService(lambda: fixture["sensor_channel_snapshot"](session_only=compact),
                clock=lambda: 100., gateway_id="test-gateway").snapshot()

        expected = snapshot(False)
        self.assertEqual(snapshot(True), expected)
        self.assertEqual(expected["detector"]["inferenceMs"], 12.)
        rows = {item["kind"]: item for item in expected["sensors"]}
        self.assertEqual(rows["radar"]["status"], "live")
        self.assertEqual(rows["ultrasonic"]["frame"], 99)
        self.assertIsNotNone(rows["ultrasonic"]["generation"])
        class DisplayOnly:
            def __deepcopy__(self, memo):
                raise AssertionError("Display payload copied during a session check")
        fixture["_sensor_telemetry"]._frames["radar"]["values"] = DisplayOnly()
        fixture["_camera_detector"]._result["detections"] = DisplayOnly()
        fixture["_proximity_sensor"]._sample["values"]["readings"] = DisplayOnly()
        self.assertEqual(snapshot(True), expected)
        fixture["time"].now += 4
        fixture["_sensor_telemetry"].mark_error("radar", "test fault")
        rows = {item["kind"]: item for item in snapshot(True)["sensors"]}
        self.assertEqual(rows["radar"]["status"], "fault")
        self.assertEqual(rows["ultrasonic"]["status"], "stale")
        fixture["_sensor_telemetry"].register("radar", 31, 34)
        self.assertNotEqual(snapshot(True)["sensors"], expected["sensors"])
        fixture["state"].ego = NS(id=35)
        changed = snapshot(True)
        self.assertIsNone(changed["clock"]["frame"])
        self.assertTrue(all(row["generation"] is None for row in changed["sensors"]))


def session_fixture():
    """Local cache and real session readers. No gateway process, device or socket."""
    path = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    names = {"sensor_channel_snapshot", "sensor_telemetry_snapshot", "latest_sensor_telemetry_snapshot"}
    nodes = [node for node in ast.parse(path.read_text(encoding="utf-8-sig")).body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    clock = NS(now=100.)
    clock.time = lambda: clock.now
    state = NS(world=NS(id=int(WORLD)), ego=NS(id=34), camera=NS(id=42), runtime_cache={}, phase="running",
               sensors={"radar": {}, "camera": {}}, sensor_actors={"radar": NS(id=31)})
    cache = SensorTelemetry(clock=clock.time, monotonic=clock.time)
    camera = cache.register("camera", 42, 34)
    radar = cache.register("radar", 31, 34)
    class Returns(list):
        frame, timestamp = 100, 5.
    cache.record("radar", radar, Returns(NS(depth=10., velocity=2., azimuth=0., altitude=0.) for _ in range(32)))
    proximity = ProximitySensor(scan=lambda: None, clock=clock.time, monotonic=clock.time)
    proximity.bind(state.world, state.ego)
    proximity._enabled = True
    proximity._sample_at = 100.
    proximity._sample = {"frame": 99, "values": {"readings": {key: {"distance_m": 1.} for key in "abcdef"}}}
    detector = CameraDetector(clock=clock.time, monotonic=clock.time)
    detector.set_source(camera)
    detector._result_at = 100.
    detector._result = {"inference_ms": 12., "detections": [{"bbox": [10, 15, 25, 28]} for _ in range(16)]}
    vehicle = channel()["vehicle_status"]
    ns = {"state": state, "time": clock, "camera_view_source": lambda: (state.camera, camera),
          "connection_health_snapshot": lambda *a, **kw: {"connected": True},
          "_fast_vehicle_cache": NS(read_vehicle=lambda: deepcopy(vehicle)),
          "_sensor_telemetry": cache, "_camera_detector": detector, "_proximity_sensor": proximity}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), ns)
    return ns


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.previous = controller.engine_session_controller_dependencies
        self.app = FastAPI()
        self.app.include_router(controller.router)

    def tearDown(self):
        controller.engine_session_controller_dependencies = self.previous

    def request(self, method="GET"):
        """Exercise ASGI routing without an extra HTTP client dependency."""
        async def invoke():
            messages = []
            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}
            async def send(message):
                messages.append(message)
            await self.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                "method": method, "scheme": "http", "path": "/api/engine/session",
                "raw_path": b"/api/engine/session", "query_string": b"", "root_path": "",
                "headers": [], "client": ("test", 1), "server": ("test", 80)}, receive, send)
            status = next(item["status"] for item in messages if item["type"] == "http.response.start")
            body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            return status, json.loads(body)
        return asyncio.run(invoke())

    def test_get_reads_once_without_any_run_or_mutating_route(self):
        calls = []
        def reader():
            calls.append("cache")
            return channel()
        service = EngineSessionService(reader)
        controller.configure_dependencies(controller.EngineSessionControllerDependencies(service.snapshot))
        status, result = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(result["source"]["worldId"], WORLD)
        self.assertEqual(calls, ["cache"])
        self.assertEqual(self.request("POST")[0], 405)

    def test_cache_or_dependency_failure_returns_503_fault_not_successful_empty_observation(self):
        def fail():
            raise RuntimeError("cache unavailable")
        for dependencies in (None, controller.EngineSessionControllerDependencies(fail)):
            controller.engine_session_controller_dependencies = dependencies
            with self.assertLogs("aistar.backend.engine_session", level="WARNING"):
                status, result = self.request()
            self.assertEqual(status, 503)
            self.assertEqual(result["status"], "fault")
            self.assertEqual(result["code"], "engine_session_unavailable")
            self.assertNotIn("connected", result)


if __name__ == "__main__":
    unittest.main()
