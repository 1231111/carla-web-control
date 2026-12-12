"""Exact-frame native sensor algorithm transport with a real loopback server."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
import unittest
from unittest.mock import patch
import uuid
import weakref

from backend.application.runtime import sensor_algorithm as runtime
from backend.application.runtime.execution_kernel import ExecutionNotApplied
from backend.interfaces.http.peripheral_controller import ConfigureSensorRequest
from pydantic import ValidationError


SOURCE = {"worldId": "9342042340987654321", "egoId": 25, "cameraId": 26}
IDENTITIES = {"lidar": (SOURCE["worldId"], 27, 25, 1), "radar": (SOURCE["worldId"], 28, 25, 2)}
WIRE_FIXTURE = {"lidar": bytes(range(16)), "radar": bytes(range(32))}


def binding():
    return {"runId": str(uuid.uuid4()), "runRecordId": str(uuid.uuid4()), "algorithmVersionId": "test@v1",
            "gatewayId": str(uuid.uuid4()), "source": dict(SOURCE), "sensors": [
                {"kind": kind, "sensorId": sid, "parentId": parent, "generation": gen}
                for kind, (_, sid, parent, gen) in IDENTITIES.items()]}


def ego():
    return {**dict.fromkeys(runtime.EGO_FIELDS, 0.), "actorId": SOURCE["egoId"]}


def ingest(buffer, kind, *, identity=None, frame=100, timestamp=10., raw=None):
    return buffer.ingest(kind, identity or IDENTITIES[kind], frame, timestamp,
                         WIRE_FIXTURE[kind] if raw is None else raw, {"format": runtime.SENSOR_FORMATS[kind]})


class LiveSensorFramesTests(unittest.TestCase):
    def test_native_radar_cadence_is_configurable_without_changing_legacy_payload(self):
        self.assertNotIn("fps", ConfigureSensorRequest().model_dump(exclude_none=True))
        self.assertEqual(ConfigureSensorRequest(sensor_type="radar", fps=20).fps, 20)
        for kind, fps in (("camera", 20), ("radar", True), ("radar", 0), ("radar", 101)):
            with self.subTest(kind=kind, fps=fps), self.assertRaises(ValidationError):
                ConfigureSensorRequest(sensor_type=kind, fps=fps)

    def test_exact_frame_source_clock_and_new_run_reset(self):
        buffer = runtime.LiveSensorFrames()
        self.assertFalse(ingest(buffer, "lidar"))
        run = binding()
        buffer.begin(run, 100, ["radar", "lidar"])
        with self.assertRaises(RuntimeError):
            buffer.begin(run, 100, ["lidar"])
        self.assertFalse(ingest(buffer, "lidar", identity=(SOURCE["worldId"], 27, 25, 2)))
        self.assertFalse(ingest(buffer, "radar", identity=("12", 28, 25, 2)))
        self.assertFalse(ingest(buffer, "radar", frame=102, timestamp=10.1))
        self.assertFalse(ingest(buffer, "radar", frame=99, timestamp=9.95))
        self.assertFalse(ingest(buffer, "radar", raw=b"misaligned"))
        self.assertTrue(ingest(buffer, "radar", raw=b""))
        self.assertTrue(ingest(buffer, "lidar"))
        self.assertFalse(ingest(buffer, "lidar"))
        self.assertTrue(ingest(buffer, "lidar", frame=101, timestamp=10.05))
        self.assertTrue(ingest(buffer, "radar", frame=101, timestamp=10.05))
        packets = buffer.collect(100, 10., time.perf_counter() + .2)
        self.assertEqual([packet.kind for packet in packets], ["lidar", "radar"])
        self.assertEqual(packets[1].payload, b"")
        with self.assertRaisesRegex(runtime.SensorAlgorithmFault, "sensor-clock-mismatch"):
            buffer.collect(101, 10., time.perf_counter() + .2)
        with self.assertRaisesRegex(runtime.SensorAlgorithmFault, "sensor-frame-unavailable"):
            buffer.collect(100, 10., time.perf_counter() + .2)
        buffer.close()
        self.assertFalse(buffer.active)
        new_run = binding()
        buffer.begin(new_run, 101, ["lidar"])
        with self.assertRaisesRegex(runtime.SensorAlgorithmFault, "sensor-frame-unavailable"):
            buffer.collect(101, 10.05, time.perf_counter() + .01)
        self.assertFalse(ingest(buffer, "lidar", frame=101, timestamp=10.05,
                                raw=bytes(runtime.MAX_SENSOR_PACKET_BYTES + 16)))
        self.assertTrue(ingest(buffer, "lidar", frame=101, timestamp=10.05))
        with self.assertRaisesRegex(runtime.SensorAlgorithmFault, "sensor-frame-unavailable"):
            buffer.collect(101, 10.05, time.perf_counter() + .2, run_id=run["runId"])
        packets = buffer.collect(101, 10.05, time.perf_counter() + .2, run_id=new_run["runId"])
        self.assertEqual(packets[0].frame, 101)

    def test_waits_for_same_frame_and_close_releases_waiter(self):
        buffer = runtime.LiveSensorFrames()
        buffer.begin(binding(), 100, ["lidar", "radar"])
        self.assertTrue(ingest(buffer, "lidar"))
        self.assertTrue(ingest(buffer, "radar", frame=101, timestamp=10.05))
        completed = threading.Event()
        result = []

        def collect(frame):
            try:
                result.extend(buffer.collect(frame, 10., time.perf_counter() + 1.))
            except runtime.SensorAlgorithmFault as error:
                result.append(str(error))
            finally:
                completed.set()

        worker = threading.Thread(target=collect, args=(100,))
        worker.start()
        self.assertFalse(completed.wait(.01))
        self.assertTrue(ingest(buffer, "radar"))
        worker.join(1.)
        self.assertEqual([packet.frame for packet in result], [100, 100])
        completed.clear()
        result.clear()
        worker = threading.Thread(target=collect, args=(101,))
        worker.start()
        self.assertFalse(completed.wait(.01))
        buffer.close()
        worker.join(1.)
        self.assertEqual(result, ["sensor-frame-unavailable"])


class SensorAlgorithmTests(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.clients = []
        self.disconnected = threading.Event()
        self.reply_headers = []
        self.length_delta = 0
        self.drop_reply = False
        self.response = None
        self.release = threading.Event()
        self.trickling = threading.Event()
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def finish(self):
                try:
                    super().finish()
                finally:
                    fixture.disconnected.set()

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                length, = runtime.PACKET_LENGTH.unpack(raw[:4])
                request = json.loads(raw[4:4 + length])
                fixture.clients.append(self.client_address)
                fixture.received.append((self.path, self.headers, request, raw[4 + length:]))
                if fixture.drop_reply:
                    self.close_connection = True
                    return
                if self.path == "/slow":
                    fixture.release.wait(1.)
                if self.path == "/redirect":
                    self.send_response(307)
                    self.send_header("Location", "/algorithm")
                    self.end_headers()
                    return
                result = {key: request[key] for key in ("schemaVersion", "requestId", "frame")}
                result.update(control={"throttle": 0., "steer": .15, "brake": .2},
                              plan=[{"x": 2., "y": .25, "relativeTimeSec": 1.}])
                raw = fixture.response(result) if fixture.response else json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw) + fixture.length_delta))
                for key, value in fixture.reply_headers:
                    self.send_header(key, value)
                self.end_headers()
                if fixture.reply_headers or fixture.length_delta:
                    # Malformed framing fixtures deliberately end the stream.
                    self.close_connection = True
                try:
                    if self.path == "/trickle":
                        fixture.trickling.set()
                        for value in raw:
                            if fixture.release.wait(.01):
                                return
                            self.wfile.write(bytes([value]))
                    else:
                        self.wfile.write(raw)
                except OSError:
                    pass

        self.handler = Handler
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 1.)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)
        self.origin = f"http://127.0.0.1:{server.server_address[1]}"
        self.allowlist = patch.dict(os.environ, {runtime.SENSOR_ALGORITHM_ENDPOINTS: self.origin + "/algorithm," +
            self.origin + "/redirect," + self.origin + "/slow," + self.origin + "/trickle"})
        self.allowlist.start()
        self.addCleanup(self.allowlist.stop)
        self.binding = binding()
        self.buffer = runtime.LiveSensorFrames()
        self.buffer.begin(self.binding, 100, ["radar", "lidar"])
        self.addCleanup(self.buffer.close)
        self.assertTrue(ingest(self.buffer, "lidar"))
        self.assertTrue(ingest(self.buffer, "radar"))

    def config(self, path="/algorithm", *, kinds=None):
        return {"type": "control", "protocol": "http", "params": {"runtime": runtime.SENSOR_ALGORITHM_RUNTIME,
                "endpoint": self.origin + path, "sensors": ["radar", "lidar"] if kinds is None else kinds}}

    def algorithm(self, path="/algorithm"):
        algorithm = runtime.SensorAlgorithm(self.config(path), self.binding, self.buffer)
        self.addCleanup(algorithm.close)
        return algorithm

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_single_daemon_reused_until_close_or_failure_for_both_http_versions(self):
        workers = []
        post = runtime.SensorAlgorithm._post

        def record_thread(*args):
            workers.append(threading.current_thread())
            return post(*args)

        with patch.object(runtime.SensorAlgorithm, "_post", record_thread):
            for version in ("HTTP/1.0", "HTTP/1.1"):
                self.handler.protocol_version = version
                algorithm = self.algorithm()
                for _ in range(3):
                    result = algorithm.step(100, 10., ego())
                    self.assertEqual(result["observation"]["sensorAlgorithm"]["state"], "applied")
                self.assertEqual(len(set(workers[-3:])), 1)
                self.assertTrue(workers[-1].daemon)
                algorithm.close()
                workers[-1].join(1.)
                self.assertFalse(workers[-1].is_alive())
                self.response = lambda _: b"{}"
                self.assertEqual(algorithm.step(100, 10., ego())["control"], runtime.SAFE_STOP_CONTROL)
                self.response = None
                self.assertIsNot(workers[-2], workers[-1])
                workers[-1].join(1.)
                self.assertFalse(workers[-1].is_alive())
        self.assertEqual(len(set(workers)), 4)
        self.assertEqual(len(self.received), 8)

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_idle_worker_releases_run_and_socket_when_owner_is_dropped(self):
        self.handler.protocol_version = "HTTP/1.1"
        workers = []
        post = runtime.SensorAlgorithm._post

        def record_thread(*args):
            workers.append(threading.current_thread())
            return post(*args)

        with patch.object(runtime.SensorAlgorithm, "_post", record_thread):
            algorithm = runtime.SensorAlgorithm(self.config(), self.binding, self.buffer)
            owner = weakref.ref(algorithm)
            self.assertEqual(algorithm.step(100, 10., ego())["observation"]["sensorAlgorithm"]["state"], "applied")
            del algorithm
        workers[0].join(1.)
        self.assertIsNone(owner())
        self.assertFalse(workers[0].is_alive())
        self.assertTrue(self.disconnected.wait(1.))

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_worker_submission_failure_releases_slot_without_sending(self):
        algorithm = self.algorithm()
        with patch.object(runtime.SerialWorker, "submit", side_effect=RuntimeError("worker unavailable")):
            result = algorithm.step(100, 10., ego())
        self.assertEqual(result["control"], runtime.SAFE_STOP_CONTROL)
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "algorithm-transport-error")
        self.assertEqual(self.received, [])
        self.assertEqual(algorithm.step(100, 10., ego())["observation"]["sensorAlgorithm"]["state"], "applied")

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_http11_reuses_exact_run_only_and_close_releases_the_socket(self):
        self.handler.protocol_version = "HTTP/1.1"
        algorithm = self.algorithm()
        for kind in IDENTITIES:
            self.assertTrue(ingest(self.buffer, kind, frame=101, timestamp=10.05))
        for frame, sim in ((100, 10.), (101, 10.05)):
            result = algorithm.step(frame, sim, ego())
            self.assertEqual(result["observation"]["sensorAlgorithm"]["state"], "applied")
        self.assertEqual(self.clients[0], self.clients[1])
        self.assertNotEqual(self.received[0][2]["requestId"], self.received[1][2]["requestId"])
        self.assertEqual([row[2]["frame"] for row in self.received], [100, 101])
        algorithm.close()
        self.assertTrue(self.disconnected.wait(1.))
        algorithm.close()
        self.assertEqual(algorithm.step(101, 10.05, ego())["observation"]["sensorAlgorithm"]["state"], "applied")
        self.assertNotEqual(self.clients[1], self.clients[2])
        self.buffer.close()
        self.binding = binding()
        self.buffer.begin(self.binding, 100, ["lidar", "radar"])
        for kind in IDENTITIES:
            self.assertTrue(ingest(self.buffer, kind))
        self.assertEqual(self.algorithm().step(100, 10., ego())["observation"]["sensorAlgorithm"]["state"], "applied")
        self.assertNotEqual(self.clients[2], self.clients[3])
        self.assertNotEqual(self.received[2][2]["runId"], self.received[3][2]["runId"])

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_short_responses_keep_http10_and_connection_close_compatible(self):
        for version, headers in (("HTTP/1.0", []), ("HTTP/1.1", [("Connection", "close")])):
            self.handler.protocol_version = version
            self.reply_headers = headers
            algorithm = self.algorithm()
            for _ in range(2):
                result = algorithm.step(100, 10., ego())
                self.assertEqual(result["observation"]["sensorAlgorithm"]["state"], "applied")
            self.assertNotEqual(self.clients[-1], self.clients[-2])

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_http11_dropped_reply_does_not_retry_the_post(self):
        self.handler.protocol_version = "HTTP/1.1"
        algorithm = self.algorithm()
        self.assertEqual(algorithm.step(100, 10., ego())["observation"]["sensorAlgorithm"]["state"], "applied")
        self.drop_reply = True
        result = algorithm.step(100, 10., ego())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "algorithm-transport-error")
        self.assertEqual(result["control"], runtime.SAFE_STOP_CONTROL)
        self.assertEqual(len(self.received), 2)
        self.assertEqual(self.clients[0], self.clients[1])

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_http11_close_during_validation_invalidates_the_pending_decision(self):
        self.handler.protocol_version = "HTTP/1.1"
        algorithm = self.algorithm()
        validate = runtime._validate_reply

        def close_before_commit(reply, request):
            algorithm.close()
            return validate(reply, request)

        with patch.object(runtime, "_validate_reply", close_before_commit):
            result = algorithm.step(100, 10., ego())
        self.assertEqual(result["control"], runtime.SAFE_STOP_CONTROL)
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "algorithm-transport-error")
        self.assertTrue(self.disconnected.wait(1.))

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_late_validation_never_closes_the_resumed_generations_transport(self):
        self.handler.protocol_version = "HTTP/1.1"
        algorithm = self.algorithm()
        ready, release = threading.Event(), threading.Event()
        validate = runtime._validate_reply
        previous = []

        def pause_first_response(reply, request):
            if not ready.is_set():
                ready.set()
                release.wait(1.)
            return validate(reply, request)

        with patch.object(runtime, "_validate_reply", pause_first_response):
            caller = threading.Thread(target=lambda: previous.append(algorithm.step(100, 10., ego())))
            caller.start()
            try:
                self.assertTrue(ready.wait(1.))
                algorithm.close()
                current = algorithm.step(100, 10., ego())
                self.assertEqual(current["observation"]["sensorAlgorithm"]["state"], "applied")
            finally:
                release.set()
                caller.join(1.)
        self.assertEqual(previous[0]["observation"]["sensorAlgorithm"]["state"], "safe-stop")
        self.assertEqual(algorithm.step(100, 10., ego())["observation"]["sensorAlgorithm"]["state"], "applied")
        self.assertNotEqual(self.clients[0], self.clients[1])
        self.assertEqual(self.clients[1], self.clients[2])

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_truncated_body_with_otherwise_valid_json_is_rejected(self):
        self.handler.protocol_version = "HTTP/1.1"
        self.length_delta = 1
        result = self.algorithm().step(100, 10., ego())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "algorithm-response-invalid")
        self.assertEqual(result["control"], runtime.SAFE_STOP_CONTROL)
        self.assertEqual(len(self.clients), 1)

    @patch.object(runtime, "STEP_BUDGET_SEC", .5)
    def test_http11_invalid_decision_or_ambiguous_framing_discards_connection(self):
        self.handler.protocol_version = "HTTP/1.1"
        algorithm = self.algorithm()
        for headers in ([], [("Content-Length", "17")], [("Transfer-Encoding", "chunked")],
                        [("Content-Type", "application/json")]):
            self.disconnected.clear()
            self.reply_headers = headers
            self.response = None if headers else lambda reply: json.dumps({**reply, "frame": 99}).encode()
            result = algorithm.step(100, 10., ego())
            self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "algorithm-response-invalid")
            self.assertEqual(result["control"], runtime.SAFE_STOP_CONTROL)
            self.assertTrue(self.disconnected.wait(1.))
        self.assertEqual(len(set(self.clients)), 4)

    def test_http11_worker_finishing_after_deadline_cannot_publish_a_socket(self):
        self.handler.protocol_version = "HTTP/1.1"
        algorithm = self.algorithm()
        read = runtime.http.client.HTTPResponse.read
        complete = threading.Event()

        def delayed_read(response, *args):
            result = read(response, *args)
            complete.set()
            self.release.wait(1.)
            return result

        with patch.object(runtime.http.client.HTTPResponse, "read", delayed_read), patch.object(runtime, "STEP_BUDGET_SEC", .2):
            result = algorithm.step(100, 10., ego())
        self.assertTrue(complete.is_set())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "sensor-deadline-expired")
        self.release.set()
        self.assertTrue(runtime.SensorAlgorithm._inflight.acquire(timeout=1.))
        runtime.SensorAlgorithm._inflight.release()
        self.assertTrue(self.disconnected.wait(1.))
        with patch.object(runtime, "STEP_BUDGET_SEC", .5):
            result = algorithm.step(100, 10., ego())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["state"], "applied")
        self.assertNotEqual(self.clients[0], self.clients[1])

    def test_loopback_http_request_proves_bytes_and_returns_only_correlated_evidence(self):
        algorithm = self.algorithm()
        with patch.object(runtime, "STEP_BUDGET_SEC", .25):
            result = algorithm.step(100, 10., ego())
        path, headers, request, raw = self.received[0]
        self.assertEqual(path, "/algorithm")
        self.assertEqual(headers["Content-Type"], runtime.SENSOR_ALGORITHM_CONTENT_TYPE)
        self.assertIsNone(headers.get("Transfer-Encoding"))
        self.assertEqual(raw, WIRE_FIXTURE["lidar"] + WIRE_FIXTURE["radar"])
        self.assertEqual(request["schemaVersion"], runtime.SENSOR_ALGORITHM_SCHEMA)
        self.assertEqual(request["source"], {**SOURCE, "gatewayId": self.binding["gatewayId"]})
        self.assertEqual(request["runId"], self.binding["runId"])
        self.assertEqual(request["runRecordId"], self.binding["runRecordId"])
        self.assertEqual(request["algorithmVersionId"], self.binding["algorithmVersionId"])
        for row in request["sensors"]:
            self.assertEqual(row["sha256"], hashlib.sha256(WIRE_FIXTURE[row["kind"]]).hexdigest())
            self.assertEqual(row["frame"], 100)
            self.assertEqual(row["timestamp"], 10.)
        self.assertEqual(result["control"], {"throttle": 0., "steer": .15, "brake": .2})
        evidence = result["observation"]["sensorAlgorithm"]
        self.assertEqual(evidence["state"], "applied")
        self.assertEqual(evidence["requestId"], request["requestId"])
        self.assertEqual(evidence["inputSensors"], request["sensors"])
        self.assertEqual(evidence["plan"], [{"x": 2., "y": .25, "relativeTimeSec": 1.}])
        self.assertLessEqual(result["timing"]["transportMs"], result["timing"]["totalMs"])

    def test_invalid_reply_and_transport_are_never_used_as_vehicle_commands(self):
        algorithm = self.algorithm()
        variants = [lambda reply: json.dumps({**reply, "frame": 99}).encode(),
            lambda reply: json.dumps({**reply, "requestId": "stale"}).encode(),
            lambda reply: json.dumps({**reply, "control": {"throttle": .1, "steer": 0, "brake": .1}}).encode(),
            lambda reply: json.dumps({**reply, "control": {"throttle": 0, "steer": float("nan"), "brake": .1}}).encode(),
            lambda reply: json.dumps({**reply, "plan": reply["plan"] * 2}).encode(),
            lambda reply: json.dumps({**reply, "plan": []}).encode(),
            lambda reply: b'{"frame": 100, "frame": 100}',
            lambda reply: b" " * (runtime.MAX_REPLY_BYTES + 1)]
        with patch.object(runtime, "STEP_BUDGET_SEC", .25):
            for variant in variants:
                self.response = variant
                result = algorithm.step(100, 10., ego())
                self.assertEqual(result["control"], runtime.SAFE_STOP_CONTROL)
                self.assertEqual(result["observation"]["sensorAlgorithm"],
                                 {"state": "safe-stop", "reason": "algorithm-response-invalid"})
            result = self.algorithm("/redirect").step(100, 10., ego())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "algorithm-response-invalid")
        self.assertEqual(self.received[-1][0], "/redirect")
        self.assertEqual(len(self.received), len(variants) + 1)

    def test_no_wrong_ego_or_missing_sensor_is_sent_and_budget_is_shared(self):
        algorithm = self.algorithm()
        missing = algorithm.step(100, 10., None)
        self.assertEqual(missing["observation"]["sensorAlgorithm"]["reason"], "ego-state-missing")
        self.assertTrue(ingest(self.buffer, "lidar", frame=101, timestamp=10.05))
        unavailable = algorithm.step(101, 10.05, ego())
        self.assertEqual(unavailable["observation"]["sensorAlgorithm"]["reason"], "sensor-frame-unavailable")
        self.assertEqual(self.received, [])
        self.assertTrue(ingest(self.buffer, "radar", frame=101, timestamp=10.05))
        started = time.perf_counter()
        timed_out = self.algorithm("/slow").step(101, 10.05, ego())
        self.assertEqual(timed_out["observation"]["sensorAlgorithm"]["reason"], "sensor-deadline-expired")
        self.assertLess(time.perf_counter() - started, .4)
        self.assertEqual(timed_out["control"], runtime.SAFE_STOP_CONTROL)
        self.release.set()
        self.assertTrue(runtime.SensorAlgorithm._inflight.acquire(timeout=1.))
        runtime.SensorAlgorithm._inflight.release()

    def test_registration_and_exact_endpoint_allowlist_are_checked_before_acquisition(self):
        for path in ("/different-path", "/algorithm?query=1", "/algorithm#fragment"):
            with self.assertRaises(ExecutionNotApplied):
                self.algorithm(path)
        for kinds in ([], ["lidar", "lidar"], ["camera"], ["lidar", {}]):
            with self.assertRaises(ValueError):
                runtime.validate_sensor_algorithm_config(self.config(kinds=kinds))
        for endpoint in ("http://localhost:8000/run", "http://192.0.2.1/run", "https://example.test:0/run"):
            config = deepcopy(self.config())
            config["params"]["endpoint"] = endpoint
            with self.assertRaises(ValueError):
                runtime.validate_sensor_algorithm_config(config)
        self.binding["sensors"].pop()
        with self.assertRaises(ExecutionNotApplied):
            self.algorithm()
        self.assertEqual(self.received, [])

    def test_late_transport_reserves_the_single_slot_until_the_worker_exits(self):
        entered = threading.Event()
        algorithm = self.algorithm()

        def slow_transport(*_):
            entered.set()
            self.release.wait(1.)
            return b"late response"

        with patch.object(algorithm, "_post", side_effect=slow_transport):
            timed_out = algorithm.step(100, 10., ego())
            self.assertEqual(timed_out["observation"]["sensorAlgorithm"]["reason"], "sensor-deadline-expired")
            self.assertTrue(entered.is_set())
            blocked = self.algorithm().step(100, 10., ego())
            self.assertEqual(blocked["observation"]["sensorAlgorithm"]["reason"], "algorithm-busy")
        self.release.set()
        self.assertTrue(runtime.SensorAlgorithm._inflight.acquire(timeout=1.))
        runtime.SensorAlgorithm._inflight.release()
        with patch.object(runtime, "STEP_BUDGET_SEC", .25):
            result = self.algorithm().step(100, 10., ego())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["state"], "applied")
        self.assertEqual(len(self.received), 1)

    def test_deadline_interrupts_a_trickling_http_response(self):
        with patch.object(runtime, "STEP_BUDGET_SEC", .2):
            result = self.algorithm("/trickle").step(100, 10., ego())
        self.assertTrue(self.trickling.is_set())
        self.assertEqual(result["observation"]["sensorAlgorithm"]["reason"], "sensor-deadline-expired")
        self.assertTrue(runtime.SensorAlgorithm._inflight.acquire(timeout=.4))
        runtime.SensorAlgorithm._inflight.release()


if __name__ == "__main__":
    unittest.main()
