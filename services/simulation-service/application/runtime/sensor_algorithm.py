"""Leased native sensor frames and the bounded external CARLA algorithm transport."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import http.client
from ipaddress import ip_address
import json
import logging
import math
import os
from socket import SHUT_RDWR
from struct import Struct
import threading
import time
from urllib.parse import urlsplit
import uuid
import weakref

from .execution_kernel import ExecutionNotApplied
from .serial_worker import SerialWorker


SENSOR_ALGORITHM_RUNTIME = "carla-sensor-rest/v1"
SENSOR_ALGORITHM_SCHEMA = "aw-hil.carla-sensor-rest/1"
SENSOR_ALGORITHM_CONTENT_TYPE = "application/vnd.aw-hil.carla-sensor-frame"
SENSOR_ALGORITHM_ENDPOINTS = "AW_HIL_SENSOR_ALGORITHM_ENDPOINTS"
STEP_BUDGET_SEC = .05
SENSOR_CLOCK_TOLERANCE_SEC = 1e-6
MAX_SENSOR_PACKET_BYTES = 4 * 1024 * 1024
MAX_HEADER_BYTES = 16 * 1024
MAX_REPLY_BYTES = 16 * 1024
MAX_SAFE_INTEGER = 2**53 - 1
PACKET_LENGTH = Struct("!I")
SENSOR_FORMATS = {"lidar": "carla-lidar-xyzi-f32le",
                  "radar": "carla-radar-velocity-azimuth-altitude-depth-f32le"}
EGO_FIELDS = {"actorId", "x", "y", "z", "pitch", "yaw", "roll",
              "vx", "vy", "vz", "ax", "ay", "az", "wx", "wy", "wz"}
SAFE_STOP_CONTROL = {"throttle": 0., "steer": 0., "brake": 1.}
logger = logging.getLogger(__name__)


class SensorAlgorithmFault(Exception):
    """A bounded reason safe to include in the recorded receipt."""


def _number(value, low=-math.inf, high=math.inf):
    try:
        return type(value) in (int, float) and low <= value <= high and math.isfinite(value)
    except OverflowError:
        return False


def _frame(value):
    return type(value) is int and 0 <= value <= MAX_SAFE_INTEGER


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"),
                      sort_keys=True).encode("utf-8")


def _endpoint(value):
    if (type(value) is not str or not 0 < len(value) <= 2048 or
            any(not 33 <= ord(char) <= 126 or char in "\\?#" for char in value)):
        raise ValueError("Invalid sensor algorithm endpoint")
    target = urlsplit(value)
    if (target.scheme not in {"http", "https"} or not target.hostname or
            target.username is not None or target.password is not None or target.port == 0 or
            "%" in target.netloc or target.netloc.endswith(":") or not target.path.startswith("/")):
        raise ValueError("Expected a credential-free HTTP(S) sensor algorithm endpoint")
    if target.scheme == "http" and not ip_address(target.hostname).is_loopback:
        raise ValueError("Plain HTTP requires a numeric loopback address")
    return target


def validate_sensor_algorithm_config(snapshot):
    params = snapshot.get("params") if isinstance(snapshot, dict) else None
    if (not isinstance(params, dict) or set(params) != {"runtime", "endpoint", "sensors"} or
            params["runtime"] != SENSOR_ALGORITHM_RUNTIME or snapshot.get("type") != "control" or
            snapshot.get("protocol") != "http"):
        raise ValueError("Sensor algorithm requires an explicit control/http configuration")
    kinds = params["sensors"]
    if (not isinstance(kinds, list) or not 0 < len(kinds) <= len(SENSOR_FORMATS) or
            any(type(kind) is not str or kind not in SENSOR_FORMATS for kind in kinds) or
            len(set(kinds)) != len(kinds)):
        raise ValueError("Sensor algorithm requires distinct lidar and/or radar inputs")
    _endpoint(params["endpoint"])
    return tuple(sorted(kinds))


def _sensor_identities(binding, kinds):
    source = binding["source"]
    world, ego = source["worldId"], source["egoId"]
    if not isinstance(world, str) or not _frame(ego) or not ego:
        raise ValueError("Expected a bound native CARLA vehicle")
    sensors = {}
    for row in binding["sensors"]:
        kind = row["kind"]
        if kind not in kinds:
            continue
        sid, parent, generation = (row[key] for key in ("sensorId", "parentId", "generation"))
        if kind in sensors or not _frame(sid) or not sid or not _frame(parent) or parent != ego or not _frame(generation):
            raise ValueError("Expected one native sensor identity per configured kind")
        sensors[kind] = (world, sid, parent, generation)
    if set(sensors) != set(kinds):
        raise ValueError("Required sensor identity is missing from the leased world")
    return sensors


@dataclass(frozen=True)
class _Packet:
    kind: str
    identity: tuple
    frame: int
    timestamp: float
    metadata: bytes
    payload: bytes

    def descriptor(self):
        _, sensor_id, parent_id, generation = self.identity
        return {"kind": self.kind, "sensorId": sensor_id, "parentId": parent_id,
                "generation": generation, "frame": self.frame, "timestamp": self.timestamp,
                "metadata": json.loads(self.metadata), "bytes": len(self.payload),
                "sha256": hashlib.sha256(self.payload).hexdigest()}


class LiveSensorFrames:
    """Store at most two world frames from the exact leased sensor registrations."""

    def __init__(self):
        self._condition = threading.Condition()
        self._sensors = None
        self._run_id = None
        self._floor = None
        self._packets = {}

    @property
    def active(self):
        return self._sensors is not None

    def begin(self, binding, floor, kinds):
        if (not _frame(floor) or not isinstance(kinds, (tuple, list)) or not kinds or
                any(not isinstance(kind, str) or kind not in SENSOR_FORMATS for kind in kinds) or
                len(set(kinds)) != len(kinds)):
            raise ValueError("Invalid live sensor frame window")
        run_id = binding.get("runId")
        if type(run_id) is not str or not run_id:
            raise ValueError("Live sensor frame window requires a Run identity")
        sensors = _sensor_identities(binding, kinds)
        with self._condition:
            if self._sensors is not None:
                raise RuntimeError("Live sensor frames already belong to an active Run")
            self._run_id, self._floor = run_id, floor
            self._sensors = sensors

    def ingest(self, kind, identity, frame, timestamp, payload, metadata):
        if (not self.active or kind not in SENSOR_FORMATS or not _frame(frame) or
                not _number(timestamp, 0, MAX_SAFE_INTEGER) or not isinstance(metadata, dict) or
                metadata.get("format") != SENSOR_FORMATS[kind]):
            return False
        key = frame, kind
        with self._condition:
            if (self._sensors is None or self._sensors.get(kind) != identity or
                    not self._floor <= frame <= self._floor + 1 or key in self._packets):
                return False
            try:
                view = memoryview(payload)
                if not 0 <= view.nbytes <= MAX_SENSOR_PACKET_BYTES or view.nbytes % 16:
                    return False
                encoded = _json(metadata)
                if len(encoded) > 2048:
                    return False
                raw = payload if isinstance(payload, bytes) else view.tobytes()
            except (TypeError, ValueError, BufferError, OverflowError, RecursionError):
                return False
            self._packets[key] = _Packet(kind, identity, frame, float(timestamp), encoded, raw)
            self._condition.notify_all()
            return True

    def collect(self, frame, simulation_time, deadline, *, run_id=None):
        if not _frame(frame) or not _number(simulation_time, 0, MAX_SAFE_INTEGER) or not _number(deadline):
            raise SensorAlgorithmFault("sensor-clock-mismatch")
        with self._condition:
            sensors = self._sensors
            if (sensors is None or (run_id is not None and self._run_id != run_id) or
                    not self._floor <= frame <= self._floor + 1):
                raise SensorAlgorithmFault("sensor-frame-unavailable")
            self._floor = frame
            self._packets = {key: packet for key, packet in self._packets.items() if key[0] >= frame}
            while self._sensors is sensors:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    raise SensorAlgorithmFault("sensor-frame-unavailable")
                packets = tuple(self._packets.get((frame, kind)) for kind in sorted(sensors))
                if all(packet is not None for packet in packets):
                    if any(abs(packet.timestamp - simulation_time) > SENSOR_CLOCK_TOLERANCE_SEC
                           for packet in packets):
                        raise SensorAlgorithmFault("sensor-clock-mismatch")
                    return packets
                self._condition.wait(remaining)
        raise SensorAlgorithmFault("sensor-frame-unavailable")

    def close(self):
        with self._condition:
            self._sensors = self._run_id = self._floor = None
            self._packets.clear()
            self._condition.notify_all()


def _reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SensorAlgorithmFault("algorithm-response-invalid")
        result[key] = value
    return result


def _validate_reply(reply, request):
    if (not isinstance(reply, dict) or set(reply) != {"schemaVersion", "requestId", "frame", "control", "plan"} or
            reply["schemaVersion"] != SENSOR_ALGORITHM_SCHEMA or reply["requestId"] != request["requestId"] or
            not _frame(reply["frame"]) or reply["frame"] != request["frame"]):
        raise SensorAlgorithmFault("algorithm-response-invalid")
    control, plan = reply["control"], reply["plan"]
    if (not isinstance(control, dict) or set(control) != set(SAFE_STOP_CONTROL) or
            not _number(control["throttle"], 0, 1) or not _number(control["steer"], -1, 1) or
            not _number(control["brake"], 0, 1) or (control["throttle"] > 0 and control["brake"] > 0) or
            not isinstance(plan, list) or not 0 < len(plan) <= 32):
        raise SensorAlgorithmFault("algorithm-response-invalid")
    previous = 0
    for point in plan:
        if (not isinstance(point, dict) or set(point) != {"x", "y", "relativeTimeSec"} or
                not all(_number(point[key], -1000, 1000) for key in ("x", "y")) or
                not _number(point["relativeTimeSec"], 0, 10) or point["relativeTimeSec"] <= previous):
            raise SensorAlgorithmFault("algorithm-response-invalid")
        previous = point["relativeTimeSec"]
    return control, plan


class _Transport:
    """One Run's HTTP worker and sockets, detached from the Run's lifetime."""

    def __init__(self):
        self.worker = SerialWorker("carla-sensor-algorithm")
        self.idle = self.candidate = None

    def close(self):
        # No join: a resolver or server may still be blocked past the deadline.
        self.worker.close()
        for connection in (self.idle, self.candidate):
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    logger.exception("Failed to close sensor algorithm HTTP connection")
        self.idle = self.candidate = None


class SensorAlgorithm:
    # A delayed resolver or socket still owns the only network request slot.
    _inflight = threading.Lock()

    def __init__(self, snapshot, binding, live):
        try:
            self.kinds = validate_sensor_algorithm_config(snapshot)
            _sensor_identities(binding, self.kinds)
            endpoint = snapshot["params"]["endpoint"]
            self._target = _endpoint(endpoint)
            self._identity = {key: binding[key] for key in ("runId", "runRecordId", "algorithmVersionId")}
            self._identity["source"] = {**binding["source"], "gatewayId": binding["gatewayId"]}
            if not all(type(value) is str and value for key, value in self._identity.items() if key != "source"):
                raise ValueError("Expected a frozen Run and algorithm version")
        except (KeyError, TypeError, ValueError) as error:
            raise ExecutionNotApplied("invalid_sensor_algorithm_configuration", str(error)) from error
        allowed = {item.strip() for item in os.environ.get(SENSOR_ALGORITHM_ENDPOINTS, "").split(",") if item.strip()}
        if endpoint not in allowed:
            raise ExecutionNotApplied("sensor_algorithm_endpoint_not_allowed",
                                      "The exact endpoint is absent from the deployment allowlist")
        self._live = live
        self.fault = None
        # A connection belongs only to this frozen Run and endpoint. The HTTP
        # worker may finish after the caller's deadline, even during teardown.
        self._transport_lock = threading.Lock()
        self._generation = 0
        self._transport = self._cleanup = None

    def close(self):
        self._discard_transport()

    def _discard_transport(self, generation=None):
        with self._transport_lock:
            if generation is not None and generation != self._generation:
                return
            self._generation += 1
            shutdown = self._cleanup
            self._transport = self._cleanup = None
        if shutdown is not None:
            shutdown()

    @staticmethod
    def _remaining(deadline):
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            raise SensorAlgorithmFault("sensor-deadline-expired")
        return remaining

    def _post(self, parts, deadline, connected_sockets, generation):
        target = self._target
        with self._transport_lock:
            transport = self._transport
            if generation != self._generation or transport is None or transport.candidate is not None:
                raise SensorAlgorithmFault("algorithm-transport-error")
            connection, transport.idle = transport.idle, None
        try:
            if connection is None:
                factory = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
                connection = factory(target.hostname, target.port, timeout=self._remaining(deadline))
                connection.connect()
            # A stale persistent socket fails the step. Never replay a POST.
            if connection.sock is None:
                raise SensorAlgorithmFault("algorithm-transport-error")
            connected_sockets.append(connection.sock)
            connection.sock.settimeout(self._remaining(deadline))
            headers = {"Content-Type": SENSOR_ALGORITHM_CONTENT_TYPE, "Accept": "application/json",
                       "Content-Length": str(sum(len(item) for item in parts))}
            connection.request("POST", target.path or "/", parts, headers=headers)
            connection.sock.settimeout(self._remaining(deadline))
            response = connection.getresponse()
            with response:
                lengths = response.headers.get_all("Content-Length", [])
                encodings = response.headers.get_all("Transfer-Encoding", [])
                length = lengths[0].strip(" \t") if lengths else ""
                if (response.status != 200 or response.headers.defects or
                        len(response.headers.get_all("Content-Type", [])) != 1 or
                        response.headers.get_content_type() != "application/json" or
                        len(response.headers.get_all("Content-Encoding", [])) > 1 or
                        response.headers.get("Content-Encoding", "identity").lower() != "identity" or
                        len(lengths) > 1 or (lengths and (not length.isascii() or not length.isdecimal()
                                                         or response.length is None)) or
                        (encodings and (lengths or len(encodings) != 1 or not response.chunked)) or
                        (response.length is not None and response.length > MAX_REPLY_BYTES)):
                    raise SensorAlgorithmFault("algorithm-response-invalid")
                expected = response.length
                raw = response.read(MAX_REPLY_BYTES + 1)
                if expected is not None and len(raw) != expected:
                    raise SensorAlgorithmFault("algorithm-response-invalid")
                reusable = (response.version == 11 and not response.will_close and expected is not None
                            and response.isclosed() and connection.sock is not None
                            and not any("close" in value.lower() for value in response.headers.get_all("Connection", [])))
            if reusable:
                # Do not make the socket available to another request until
                # the caller verifies the exact frame, request ID and decision.
                with self._transport_lock:
                    if generation == self._generation:
                        transport.candidate, connection = connection, None
            return raw
        finally:
            if connection is not None:
                connection.close()

    def _send(self, parts, deadline, generation):
        self._remaining(deadline)
        if not self._inflight.acquire(blocking=False):
            raise SensorAlgorithmFault("algorithm-busy")
        done, result = threading.Event(), {}
        connected_sockets = []

        def post():
            try:
                result["reply"] = self._post(parts, deadline, connected_sockets, generation)
            except SensorAlgorithmFault as error:
                result["error"] = str(error)
            except TimeoutError:
                result["error"] = "sensor-deadline-expired"
            except (OSError, ValueError, http.client.HTTPException):
                result["error"] = "algorithm-transport-error"
            finally:
                self._inflight.release()
                done.set()

        try:
            with self._transport_lock:
                if generation != self._generation:
                    raise RuntimeError("Closed HTTP transport")
                if self._transport is None:
                    self._transport = _Transport()
                    self._cleanup = weakref.finalize(self, self._transport.close)
                self._transport.worker.submit(post)
        except (RuntimeError, OSError) as error:
            self._inflight.release()
            raise SensorAlgorithmFault("algorithm-transport-error") from error
        if not done.wait(max(0., deadline - time.perf_counter())):
            # A peer can send bytes just before each socket timeout. Interrupt
            # connected I/O at the absolute deadline, keeping the slot until
            # the worker actually exits. DNS may not yet have a socket.
            for sock in connected_sockets:
                try:
                    sock.shutdown(SHUT_RDWR)
                except OSError:
                    pass
            raise SensorAlgorithmFault("sensor-deadline-expired")
        self._remaining(deadline)
        if "error" in result:
            raise SensorAlgorithmFault(result["error"])
        raw = result.get("reply")
        if raw is None:
            raise SensorAlgorithmFault("algorithm-transport-error")
        return raw

    def step(self, frame, simulation_time, ego):
        started = time.perf_counter()
        deadline = started + STEP_BUDGET_SEC
        observation = {"frame": frame, "simulationTime": simulation_time}
        timing = {"acquisitionMs": 0., "requestBuildMs": 0., "transportMs": 0., "validationMs": 0.}
        stage, stage_started = "acquisitionMs", started
        fault = None
        with self._transport_lock:
            generation = self._generation
        try:
            if (not isinstance(ego, dict) or set(ego) != EGO_FIELDS or
                    type(ego["actorId"]) is not int or ego["actorId"] != self._identity["source"]["egoId"] or
                    not all(_number(ego[key]) for key in EGO_FIELDS - {"actorId"})):
                raise SensorAlgorithmFault("ego-state-missing")
            packets = self._live.collect(frame, simulation_time, deadline, run_id=self._identity["runId"])
            stage, stage_started = self._record_stage(timing, stage, stage_started, "requestBuildMs")
            if self.fault is not None:
                try:
                    packets, fault = self.fault.inject(frame, packets, deadline=deadline)
                except (ValueError, TypeError, ArithmeticError) as exc:
                    raise SensorAlgorithmFault("sensor-fault-invalid") from exc
                if fault and fault["injected"] is None:
                    raise SensorAlgorithmFault("injected-" + fault["effect"])
                self._remaining(deadline)
                if os.environ.get("AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS") != "1":
                    raise SensorAlgorithmFault("sensor-fault-invalid")
            descriptors = [packet.descriptor() for packet in packets]
            request = {"schemaVersion": SENSOR_ALGORITHM_SCHEMA, "requestId": str(uuid.uuid4()),
                       **self._identity, "frame": frame, "simulationTime": simulation_time,
                       "ego": ego, "sensors": descriptors}
            encoded = _json(request)
            if len(encoded) > MAX_HEADER_BYTES:
                raise SensorAlgorithmFault("algorithm-transport-error")
            parts = (PACKET_LENGTH.pack(len(encoded)), encoded, *(packet.payload for packet in packets))
            stage, stage_started = self._record_stage(timing, stage, stage_started, "transportMs")
            raw = self._send(parts, deadline, generation)
            stage, stage_started = self._record_stage(timing, stage, stage_started, "validationMs")
            if len(raw) > MAX_REPLY_BYTES:
                raise SensorAlgorithmFault("algorithm-response-invalid")
            try:
                reply = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
            except (ValueError, RecursionError) as error:
                raise SensorAlgorithmFault("algorithm-response-invalid") from error
            control, plan = _validate_reply(reply, request)
            with self._transport_lock:
                self._remaining(deadline)
                transport = self._transport
                if generation != self._generation or transport is None:
                    raise SensorAlgorithmFault("algorithm-transport-error")
                transport.idle, transport.candidate = transport.candidate, None
            evidence = {"state": "applied", "requestId": request["requestId"],
                        "inputSensors": descriptors, "plan": plan}
        except SensorAlgorithmFault as error:
            self._discard_transport(generation)
            control = dict(SAFE_STOP_CONTROL)
            evidence = {"state": "safe-stop", "reason": str(error)}
        finished = time.perf_counter()
        timing[stage] = (finished - stage_started) * 1000
        timing["totalMs"] = (finished - started) * 1000
        timing["decisionMs"] = max(0., timing["totalMs"] - timing["acquisitionMs"])
        if fault is not None:
            evidence["fault"] = fault
        observation["sensorAlgorithm"] = evidence
        return {"control": control, "observation": observation, "timing": timing}

    @staticmethod
    def _record_stage(timing, stage, started, next_stage):
        now = time.perf_counter()
        timing[stage] = (now - started) * 1000
        return next_stage, now
