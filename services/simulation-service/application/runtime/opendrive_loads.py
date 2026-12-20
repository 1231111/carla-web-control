"""Bounded native OpenDRIVE admission, readback and process-local receipts."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import logging
import math
import re
from threading import Lock
import xml.etree.ElementTree as ET

from .carla_runtime_provider import sensor_listener_state
from .execution_kernel import ExecutionError, _identity
from .execution_service import _uuid
from .mutation_gate import MutationDenied


MAX_OPENDRIVE_BYTES = 2 * 1024 * 1024
MAX_RECEIPTS = 128
MAX_ROADS = 512
MAX_ROAD_METRES = 100_000
MAX_ELEMENTS = 32_768
logger = logging.getLogger(__name__)


def opendrive_identity(value):
    if not isinstance(value, dict) or set(value) != {"gatewayId", "source", "sensors"}:
        raise ExecutionError("invalid_identity", "Exact expected gateway source is required", 400)
    return _identity(value["gatewayId"], value["source"], value["sensors"], allow_missing_ego=True)


def _request_identity(request_id, digest):
    if not _uuid(request_id) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ExecutionError("invalid_opendrive_request", "A canonical request UUID and SHA-256 are required", 400)


def _metric(element, key, limit):
    value = float(element.attrib[key])
    if not math.isfinite(value) or abs(value) > limit:
        raise ValueError("OpenDRIVE numeric limit exceeded")
    return value


def inspect_opendrive(raw):
    """Return the UTF-8 input and canonical XML digest after bounded validation."""
    if not 0 < len(raw) <= MAX_OPENDRIVE_BYTES:
        raise ExecutionError("invalid_opendrive_size", "Expected OpenDRIVE XML of up to 2 MiB", 413)
    try:
        text = raw.decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
            raise ValueError("OpenDRIVE DTD and entity declarations are forbidden")
        declaration = re.match(r"<\?xml\s+[^?]*\bencoding\s*=\s*['\"]([^'\"]+)['\"]", text)
        if declaration and declaration[1].lower() not in {"utf-8", "utf8"}:
            raise ValueError("OpenDRIVE must use UTF-8")
        root = ET.fromstring(text)
        roads, headers = root.findall("road"), root.findall("header")
        if (root.tag != "OpenDRIVE" or len(headers) != 1 or not 0 < len(roads) <= MAX_ROADS
                or headers[0].get("revMajor") != "1"
                or not re.fullmatch(r"[0-9]{1,2}", headers[0].get("revMinor", ""))):
            raise ValueError("Expected OpenDRIVE 1.x with a single header and a non-empty bounded road set")
        nodes, total = [(root, 1)], 0
        while nodes:
            node, depth = nodes.pop()
            total += 1
            if total > MAX_ELEMENTS or depth > 48 or len(node.attrib) > 64:
                raise ValueError("OpenDRIVE structural limit exceeded")
            if node.tag in {"include", "externalReference", "dataQuality"}:
                raise ValueError("Referenced resources and unsupported extensions cannot be loaded")
            nodes.extend((child, depth + 1) for child in node)
        road_ids, total_length = set(), 0.
        for road in roads:
            road_id, length = road.attrib["id"], _metric(road, "length", MAX_ROAD_METRES)
            geometry = road.findall("planView/geometry")
            if (not re.fullmatch(r"[0-9]{1,10}", road_id) or int(road_id) > (1 << 31) - 1
                    or int(road_id) in road_ids or length <= 0 or not geometry
                    or len(road.findall("lanes/laneSection")) == 0):
                raise ValueError("Road identifiers, lengths, plan views and lane sections must be valid")
            road_ids.add(int(road_id))
            total_length += length
            last_s = -1.
            last_end = 0.
            for segment in geometry:
                s = _metric(segment, "s", MAX_ROAD_METRES)
                size = _metric(segment, "length", MAX_ROAD_METRES)
                for key in ("x", "y", "hdg"):
                    _metric(segment, key, 1_000_000)
                if (size <= 0 or s <= last_s or abs(s - last_end) > .01
                        or s + size > length + .01
                        or len(segment) != 1 or segment[0].tag not in {"line", "arc", "spiral", "poly3", "paramPoly3"}):
                    raise ValueError("OpenDRIVE plan geometry must be contiguous and supported")
                last_s, last_end = s, s + size
            if abs(last_end - length) > .01:
                raise ValueError("Road length differs from its plan geometry")
        if total_length > MAX_ROAD_METRES:
            raise ValueError("Aggregate road length exceeds 100 km")
        return text, hashlib.sha256(ET.canonicalize(text, strip_text=True).encode("utf-8")).hexdigest()
    except (UnicodeError, ET.ParseError, KeyError, ValueError, OverflowError, TypeError, RecursionError) as exc:
        raise ExecutionError("invalid_opendrive", str(exc), 400) from exc


def replace_generated_world(client, previous_world, xml_text, raw_sha256, semantic_sha256, adopt_world, *,
                            guard=None, prepare_streams=None):
    """Preflight without writes, then retire local subscriptions and replace once.

    The first attempted unsubscribe begins the uncertain-outcome region. A
    partially retired world cannot be advertised as the original live session.
    """
    def verify_owner(world_id):
        active = client.get_world()
        if active.id != world_id:
            raise ExecutionError("source_changed", "World changed during OpenDRIVE handoff")
        if active.get_settings().synchronous_mode is not False:
            raise ExecutionError("opendrive_world_busy", "World must remain idle and asynchronous")
        guard()

    stage = "resolve_generation_api"
    try:
        native_generate = getattr(client, "generate_opendrive_world", None)
        if not callable(native_generate):
            raise ExecutionError("opendrive_generation_unavailable", "CARLA OpenDRIVE generation is unavailable", 503)
        stage = "read_current_world"
        current = client.get_world()
        old_id = current.id
        if old_id != previous_world.id:
            raise ExecutionError("source_changed", "Native world changed before OpenDRIVE generation")
        stage = "read_current_settings"
        if current.get_settings().synchronous_mode is not False:
            raise ExecutionError("opendrive_world_busy", "World must be idle and asynchronous")
        if guard is not None:
            stage = "verify_world_owner"
            guard()
        streams = ()
        if prepare_streams is not None:
            stage = "verify_streams"
            if guard is None:
                raise ExecutionError("source_changed", "Stream retirement requires the current world owner")
            streams = tuple(prepare_streams(current))
            verify_owner(old_id)
    except (ExecutionError, MutationDenied):
        raise
    except Exception as exc:
        logger.warning("Could not prepare OpenDRIVE generation at %s (%s)", stage, type(exc).__name__)
        raise ExecutionError("opendrive_native_precheck_failed", "Could not verify the current native world") from exc

    try:
        # Stop the subscribing proxies, never freshly looked-up sensor objects.
        # A native world replacement invalidates stream tokens; afterwards even
        # a seemingly identical actor ID is no longer safe to address.
        for sensor in streams:
            stage = "unsubscribe_sensor"
            sensor.stop()
            if sensor_listener_state(sensor) is not False:
                raise RuntimeError("Sensor did not confirm unsubscribe")
            stage = "verify_world_after_unsubscribe"
            verify_owner(old_id)
        stage = "generate_world"
        created = native_generate(xml_text)
        stage = "verify_generated_world"
        observed = client.get_world()
        world_id = observed.id
        if (type(world_id) is not int or not 0 <= world_id < (1 << 64)
                or world_id == old_id or world_id != created.id):
            raise RuntimeError("CARLA returned no matching replacement world")
        native_map = observed.get_map()
        name = native_map.name
        if not isinstance(name, str) or not 0 < len(name) <= 256:
            raise RuntimeError("CARLA map identity is unavailable")
        readback = native_map.to_opendrive().encode("utf-8")
        if not 0 < len(readback) <= MAX_OPENDRIVE_BYTES:
            raise RuntimeError("Replacement world OpenDRIVE response exceeds the verification budget")
        readback_digest = hashlib.sha256(readback).hexdigest()
        if readback_digest != raw_sha256:
            _, observed_semantics = inspect_opendrive(readback)
            if semantic_sha256 != observed_semantics:
                raise RuntimeError("Generated world OpenDRIVE content differs from the request")
        if observed.get_settings().synchronous_mode is not False:
            raise RuntimeError("Replacement world is not confirmed asynchronous")
        adopt_world(observed, name)
        return {"worldId": str(world_id), "mapName": name,
                "opendriveSha256": readback_digest}
    except Exception as exc:
        # The native request may have replaced the world even when its reply
        # was lost. Never reuse the pre-operation actor handles on uncertainty.
        logger.warning("OpenDRIVE handoff unconfirmed at %s (%s)", stage, type(exc).__name__)
        adopt_world(None, None)
        return None


class OpenDriveLoads:
    def __init__(self, read_session, submit_operation, replace_world):
        self._session, self._submit, self._replace = read_session, submit_operation, replace_world
        self._lock, self._entries = Lock(), {}
        self._closed = False

    def _check_source(self, expected):
        session = self._session()
        actual = {key: session.get(key) for key in ("gatewayId", "source", "sensors")}
        try:
            if (opendrive_identity(actual) == expected
                    and (expected["source"]["egoId"] is None or session.get("connected") is True)):
                return
        except ExecutionError:
            pass
        raise ExecutionError("source_changed", "Current gateway source differs from the explicit OpenDRIVE request")

    def submit(self, request_id, digest, raw, expected):
        _request_identity(request_id, digest)
        if not 0 < len(raw) <= MAX_OPENDRIVE_BYTES:
            raise ExecutionError("invalid_opendrive_size", "Expected OpenDRIVE XML of up to 2 MiB", 413)
        identity = opendrive_identity(expected)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ExecutionError("opendrive_digest_mismatch", "File bytes do not match the source SHA-256", 400)
        with self._lock:
            entry = self._entries.get(request_id)
            if entry is not None:
                if entry["sha256"] != digest or entry["identity"] != identity:
                    raise ExecutionError("idempotency_conflict", "Request ID was already used for another load")
                return self._receipt(entry)
        xodr, semantic_sha256 = inspect_opendrive(raw)
        with self._lock:
            # Recheck after parsing without holding the operation lock.
            entry = self._entries.get(request_id)
            if entry is not None:
                if entry["sha256"] != digest or entry["identity"] != identity:
                    raise ExecutionError("idempotency_conflict", "Request ID was already used for another load")
                return self._receipt(entry)
            if self._closed:
                raise ExecutionError("opendrive_outcome_unknown", "Reconcile the prior native load before another write")
            if any(item["operation"]["status"] in {"queued", "running"} for item in self._entries.values()):
                raise ExecutionError("opendrive_world_busy", "An OpenDRIVE load is already pending")
            if len(self._entries) >= MAX_RECEIPTS:
                raise ExecutionError("opendrive_receipt_capacity", "OpenDRIVE receipt capacity exhausted", 503)
            self._check_source(identity)
            def job():
                try:
                    self._check_source(identity)
                    world = self._replace(identity, xodr, digest, semantic_sha256)
                except (ExecutionError, MutationDenied) as exc:
                    return {"ok": False, "status": "rejected", "code": exc.code}
                except Exception as exc:
                    logger.warning("OpenDRIVE world operation failed (%s)", type(exc).__name__)
                    world = None
                if world is None:
                    self._closed = True
                    return {"ok": False, "status": "unknown", "code": "opendrive_outcome_unknown"}
                return {"ok": True, "status": "succeeded", "world": world}
            operation = self._submit("opendrive", "加载 OpenDRIVE 路网", job)["operation"]
            entry = {"requestId": request_id, "sha256": digest, "identity": identity, "operation": operation}
            self._entries[request_id] = entry
            return self._receipt(entry)

    def get(self, request_id, digest):
        _request_identity(request_id, digest)
        with self._lock:
            entry = self._entries.get(request_id)
            return self._receipt(entry) if entry is not None and entry["sha256"] == digest else None

    @staticmethod
    def _receipt(entry):
        operation = entry["operation"]
        status = operation["status"]
        result = operation.get("result") or {}
        status = {"queued": "pending", "cancelled": "rejected", "failed": "rejected"}.get(status, status)
        return {"requestId": entry["requestId"], "operationId": operation["id"], "sha256": entry["sha256"],
                "status": result.get("status", status), "code": result.get("code"),
                "world": deepcopy(result.get("world"))}
