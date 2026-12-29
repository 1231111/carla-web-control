"""Bounded, observation-only client for the CARLA gateway's versioned contract.

This module never imports a CARLA adapter, stores a session, follows redirects,
or sends engine commands. Native asyncio sockets keep a slow gateway out of the
business event loop; there is one request slot and no waiting queue.
"""
from __future__ import annotations

import asyncio
import copy
from contextlib import contextmanager
from contextvars import ContextVar
import ipaddress
import json
import math
import os
import re
import socket
import ssl
import time
import uuid
from urllib.parse import urlsplit


MAX_RESPONSE_BYTES = 256 * 1024
MAX_EXECUTION_REQUEST_BYTES = 64 * 1024
MAX_OPENDRIVE_EXECUTION_BYTES = 2 * 1024 * 1024
MAX_HEADER_BYTES = 16 * 1024
MAX_SAFE_INTEGER = 2**53 - 1
NATIVE_CAPTURE_PATH = "/api/engine/execution/capture"
AUTHORING_PREPARATION_PATH = "/api/engine/execution/preparation-source"
CONTENT_PACK_OBSERVE_PATH = "/api/engine/execution/content-packs/observe"
CAPABILITIES = {"observe", "runLifecycle", "synchronousStep", "pause",
                "rawRecording", "algorithmExecution"}


class EngineGatewayError(Exception):
    """A failed observation, never a request to switch to a fallback engine."""

    def __init__(self, reason: str, message: str):
        super().__init__(f"{reason}: {message}")
        self.reason = reason


class GatewayOutcomeUnknown(EngineGatewayError):
    """An execution write may have reached its owner; never retry it blindly."""

    def __init__(self):
        super().__init__("gateway_outcome_unknown", "写请求已发送但无可信回执，禁止重发，请先只读对账")


class GatewayInputRejected(EngineGatewayError):
    """A content-addressed staging request was definitively rejected."""


def validate_preparation_source(value):
    fields = {"schemaVersion", "gatewayId", "worldConnected", "source", "sensors", "clock", "map",
              "inventorySha256", "ownedStreamIds", "capabilities", "evidenceSha256"}
    _object(value, fields, "preparation-source")
    if value["schemaVersion"] != "aw-hil.authoring-preparation-source/1" or type(value["worldConnected"]) is not bool:
        _invalid("unsupported authoring preparation source")
    try:
        if str(uuid.UUID(value["gatewayId"])) != value["gatewayId"]:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        _invalid("preparation gateway identity must be UUID")
    source = value["source"]
    _object(source, {"worldId", "egoId", "cameraId"}, "preparation.source")
    if source["worldId"] is not None:
        if (type(source["worldId"]) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", source["worldId"])
                or int(source["worldId"]) > 2**64 - 1):
            _invalid("preparation world identity must be uint64 text")
    if value["worldConnected"] and source["worldId"] is None:
        _invalid("connected preparation source needs a world")
    for key in ("egoId", "cameraId"):
        _number(source[key], "preparation.source." + key, integer=True)
    _object(value["clock"], {"frame", "simulationTime"}, "preparation.clock")
    _number(value["clock"]["frame"], "preparation.clock.frame", integer=True)
    _number(value["clock"]["simulationTime"], "preparation.clock.simulationTime")
    _object(value["map"], {"name", "opendriveSha256"}, "preparation.map")
    _text(value["map"]["name"], "preparation.map.name", nullable=True)
    hashes = [value["inventorySha256"], value["evidenceSha256"]]
    if value["map"]["opendriveSha256"] is not None:
        hashes.append(value["map"]["opendriveSha256"])
    if any(type(item) is not str or not re.fullmatch(r"[0-9a-f]{64}", item) for item in hashes):
        _invalid("preparation source hashes are invalid")
    if type(value["ownedStreamIds"]) is not list or len(value["ownedStreamIds"]) > 32:
        _invalid("preparation stream identities are invalid")
    for item in value["ownedStreamIds"]:
        _number(item, "preparation.streamId", nullable=False, integer=True)
    if len(set(value["ownedStreamIds"])) != len(value["ownedStreamIds"]):
        _invalid("preparation stream identities are duplicated")
    sensors = value["sensors"]
    if type(sensors) is not list or len(sensors) > 32:
        _invalid("preparation sensor inventory is invalid")
    kinds = set()
    for sensor in sensors:
        _object(sensor, {"kind", "sensorId", "parentId", "generation"}, "preparation.sensor")
        _text(sensor["kind"], "preparation.sensor.kind", max_length=64)
        if sensor["kind"] in kinds:
            _invalid("duplicate preparation sensor kind")
        kinds.add(sensor["kind"])
        for key in ("sensorId", "parentId", "generation"):
            _number(sensor[key], "preparation.sensor." + key, integer=True)
        if sensor["sensorId"] is not None and (sensor["parentId"] != source["egoId"] or sensor["generation"] is None):
            _invalid("preparation sensor parent or generation differs")
    capabilities = value["capabilities"]
    required = {"authoringPreparation", "runLifecycle", "synchronousStep", "pause", "support"}
    if type(capabilities) is not dict or not required <= capabilities.keys() or capabilities.keys() - required - {"segmentedAuthoringSupport2"}:
        _invalid("preparation capabilities contain missing or unknown fields")
    if any(type(capabilities[key]) is not bool for key in required - {"support"}) or type(capabilities["support"]) is not dict:
        _invalid("preparation capabilities require strict booleans and a support contract")
    if "segmentedAuthoringSupport2" in capabilities:
        from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import SEGMENTED_AUTHORING_SUPPORT
        if capabilities["segmentedAuthoringSupport2"] != SEGMENTED_AUTHORING_SUPPORT:
            _invalid("segmented authoring capability differs from the published support domain")
    try:
        raw = json.dumps({key: item for key, item in value.items() if key != "evidenceSha256"},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        _invalid("preparation source is not finite JSON")
    import hashlib
    if hashlib.sha256(raw).hexdigest() != value["evidenceSha256"]:
        _invalid("preparation source evidence hash differs")
    return copy.deepcopy(value)

class GatewayAdmissionRefused(EngineGatewayError):
    """Only a validated response from the admission boundary can prove refusal."""


class GatewayCommandCapacity(GatewayAdmissionRefused):
    """The command was refused before the gateway allocated an ID."""

    def __init__(self):
        super().__init__("command_capacity", "命令账本已满，请求未受理，请安全停止并释放")


class GatewayMapRejected(EngineGatewayError):
    def __init__(self, code, status):
        super().__init__(code, "gateway rejected the OpenDRIVE operation")
        self.status = status


class GatewayCaptureRejected(EngineGatewayError):
    def __init__(self, code, status):
        super().__init__(code, "gateway rejected the read-only native capture")
        self.status = status


def encode_execution_body(payload):
    try:
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise EngineGatewayError("gateway_execution_body", "execution body must be finite JSON") from None
    if len(body) > MAX_EXECUTION_REQUEST_BYTES:
        raise EngineGatewayError("gateway_execution_body", "execution request exceeds 64 KiB")
    return body


def _invalid(message):
    raise EngineGatewayError("gateway_invalid_response", message)


def _object(value, fields, path):
    if not isinstance(value, dict) or set(value) != set(fields):
        _invalid(f"{path}: expected exactly {', '.join(sorted(fields))}")


def _text(value, path, *, nullable=False, max_length=1024):
    if nullable and value is None:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        _invalid(f"{path}: expected a nonempty bounded string")


def _number(value, path, *, nullable=True, integer=False, minimum=0, maximum=None):
    if nullable and value is None:
        return
    ceiling = maximum if maximum is not None else MAX_SAFE_INTEGER
    if (type(value) not in ((int,) if integer else (int, float))
            or value < minimum or value > ceiling or not math.isfinite(value)):
        _invalid(f"{path}: expected a finite {'integer' if integer else 'number'} in range")


def validate_session(value):
    """Validate without coercion: notably bool IDs and numeric world IDs fail."""
    _object(value, {"schemaVersion", "gatewayId", "engine", "connected", "observedAt",
                    "source", "clock", "sensors", "detector", "capabilities", "limitations"}, "session")
    if value["schemaVersion"] != "1.0":
        raise EngineGatewayError("gateway_unsupported_contract", "schemaVersion must be 1.0")
    if value["engine"] != "carla" or type(value["connected"]) is not bool:
        _invalid("engine must be carla and connected must be boolean")
    try:
        identity = value["gatewayId"]
        if not isinstance(identity, str) or str(uuid.UUID(identity)) != identity.lower():
            raise ValueError
    except (ValueError, AttributeError):
        _invalid("gatewayId must be a UUID string")
    _number(value["observedAt"], "observedAt", nullable=False)
    source = value["source"]
    _object(source, {"worldId", "egoId", "cameraId"}, "source")
    world = source["worldId"]
    if world is not None and (not isinstance(world, str)
            or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", world)
            or int(world) > 2**64 - 1):
        _invalid("source.worldId must be a decimal uint64 string or null")
    for key in ("egoId", "cameraId"):
        _number(source[key], f"source.{key}", integer=True, maximum=MAX_SAFE_INTEGER)
    if value["connected"] and (source["worldId"] is None or source["egoId"] is None):
        _invalid("connected session requires a worldId and egoId")
    clock = value["clock"]
    _object(clock, {"frame", "simulationTime", "ageMs"}, "clock")
    _number(clock["frame"], "clock.frame", integer=True, maximum=MAX_SAFE_INTEGER)
    for key in ("simulationTime", "ageMs"):
        _number(clock[key], f"clock.{key}")
    sensors = value["sensors"]
    if not isinstance(sensors, list) or len(sensors) > 32:
        _invalid("sensors must be an array of at most 32 rows")
    kinds = set()
    for row in sensors:
        _object(row, {"kind", "sensorId", "parentId", "generation", "frame", "ageMs", "status"}, "sensor")
        _text(row["kind"], "sensor.kind", max_length=64)
        _text(row["status"], "sensor.status", max_length=64)
        if row["kind"] in kinds:
            _invalid("sensor kinds must be unique")
        kinds.add(row["kind"])
        for key in ("sensorId", "parentId", "generation", "frame"):
            _number(row[key], f"sensor.{key}", integer=True, maximum=MAX_SAFE_INTEGER)
        _number(row["ageMs"], "sensor.ageMs")
    detector = value["detector"]
    _object(detector, {"model", "modelId", "inputWidth", "inputHeight", "confidenceThreshold",
                       "inferenceMs", "measuredHz"}, "detector")
    for key in ("model", "modelId"):
        _text(detector[key], f"detector.{key}", nullable=True)
    for key in ("inputWidth", "inputHeight"):
        _number(detector[key], f"detector.{key}", integer=True, minimum=1, maximum=MAX_SAFE_INTEGER)
    _number(detector["confidenceThreshold"], "detector.confidenceThreshold", maximum=1)
    for key in ("inferenceMs", "measuredHz"):
        _number(detector[key], f"detector.{key}")
    capabilities = value["capabilities"]
    _object(capabilities, CAPABILITIES, "capabilities")
    if any(type(flag) is not bool for flag in capabilities.values()):
        _invalid("capabilities must contain strict booleans")
    limitations = value["limitations"]
    if not isinstance(limitations, list) or len(limitations) > 64:
        _invalid("limitations must be an array of at most 64 strings")
    for text in limitations:
        _text(text, "limitation")
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _origin(url):
    try:
        if not isinstance(url, str) or any(char.isspace() or ord(char) < 32 for char in url):
            raise ValueError
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or "?" in url or "#" in url or parsed.path not in ("", "/")):
            raise ValueError
        host = parsed.hostname.encode("idna").decode("ascii")
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
        if not 1 <= port <= 65535 or "%" in host:
            raise ValueError
        return parsed.scheme, host, port
    except (ValueError, UnicodeError):
        raise EngineGatewayError("gateway_configuration", "AW_HIL_CARLA_GATEWAY_URL must be an HTTP(S) origin without credentials, path, query or fragment") from None


def _execution_key():
    key = os.environ.get("AW_HIL_CARLA_EXECUTION_KEY", "")
    if not 32 <= len(key) <= 4096 or not key.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in key):
        raise EngineGatewayError("gateway_execution_key", "a valid deployment execution key is required")
    return key


_step_connection = ContextVar("continuous_gateway_connection", default=None)
_advance_batch = ContextVar("continuous_gateway_batch", default=None)


def _close_stream(writer):
    # Synchronous cancellation must not wait for a peer to close.
    writer.close()
    writer.transport.abort()


class _StepConnection:
    """One local HTTP stream, usable only inside the owner's advance."""
    def __init__(self, binding=None):
        self.owner = asyncio.current_task()
        self.binding = copy.deepcopy(binding)
        self.origin = None
        self.stream = None

    def close(self):
        if self.stream is not None:
            _close_stream(self.stream[1])
            self.stream = None

    def accepts(self, client, scheme, host, port, method, path):
        if self.owner is not asyncio.current_task() or scheme != "http":
            return False
        if (method, path) not in {("GET", "/api/engine/session"), ("GET", "/api/engine/execution/status"),
                                  ("POST", "/api/engine/execution/command")}:
            return False
        if self.origin is None:
            try:
                if not ipaddress.ip_address(host).is_loopback:
                    return False
            except ValueError:
                return False
            self.origin = (client, host, port)
        return self.origin == (client, host, port)

    def take(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            reader, writer = stream
            if reader.at_eof() or reader.exception() or writer.is_closing():
                _close_stream(writer)
                return None
            # Never consume unsolicited bytes as the next command's receipt.
            # StreamReader has no public, non-consuming buffered-byte count.
            if getattr(reader, "_buffer", None) != b"":
                _close_stream(writer)
                _invalid("unexpected bytes before the next gateway request")
        return stream


@contextmanager
def continuous_advance_batch(binding):
    """Own a stream across steps without enabling it during checkpointing."""
    batch = _StepConnection(binding)
    token = _advance_batch.set(batch)
    try:
        yield
    finally:
        _advance_batch.reset(token)
        batch.close()


@contextmanager
def continuous_step_connection(*, binding=None):
    batch = _advance_batch.get()
    if batch is None or binding is None or batch.owner is not asyncio.current_task():
        step = _StepConnection()
    elif batch.binding != binding:
        raise EngineGatewayError("gateway_execution_rejected", "continuous Run binding changed during the batch")
    else:
        step = batch
    token = _step_connection.set(step)
    try:
        yield
    finally:
        _step_connection.reset(token)
        if step is not batch:
            step.close()


def _response_headers(header, method, path, map_operation, authoring_kind):
    if len(header) > MAX_HEADER_BYTES:
        _invalid("response headers exceed 16 KiB")
    lines = header.decode("iso-8859-1").split("\r\n")
    status_line = lines[0].split(" ", 2)
    if len(status_line) < 2 or status_line[0] not in ("HTTP/1.0", "HTTP/1.1") or not re.fullmatch(r"[0-9]{3}", status_line[1]):
        _invalid("invalid HTTP status")
    status = int(status_line[1])
    receipt_query = method == "GET" and path.startswith((
        "/api/engine/execution/lease-request/", "/api/engine/execution/receipt/"))
    if status == 404 and not map_operation and not receipt_query:
        raise EngineGatewayError("gateway_unsupported_contract", f"网关未提供 {path}，请检查部署版本和契约")
    capture_rejection = path == NATIVE_CAPTURE_PATH and status in {400, 401, 409, 413, 503}
    map_rejection = map_operation and status in {400, 401, 403, 404, 409, 413, 415, 422, 503}
    input_rejection = authoring_kind is not None and status in {400, 401, 403, 404, 409, 413, 415, 422, 503}
    admission_error = (status in (409, 503) and method == "POST" and path in {
        "/api/engine/execution/command", "/api/engine/execution/lease",
        "/api/engine/execution/lease/renew", "/api/engine/execution/lease/release"})
    if status != 200 and not (capture_rejection or map_rejection or input_rejection or admission_error or receipt_query and status == 404):
        raise EngineGatewayError("gateway_http_error", f"gateway returned HTTP {status}; redirects are not followed")
    headers = {}
    for line in lines[1:-2]:
        if ":" not in line or line[:1].isspace():
            _invalid("malformed response header")
        key, value = line.split(":", 1)
        key = key.lower()
        if key in headers:
            _invalid("duplicate response header")
        headers[key] = value.strip()
    if headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        _invalid("content-type must be application/json")
    return status, status_line[0], headers, (receipt_query, capture_rejection, map_rejection, input_rejection, admission_error)


def _response_refusal(value, status, flags, payload, path, method):
    receipt_query, capture_rejection, map_rejection, input_rejection, admission_error = flags
    if receipt_query and status == 404:
        identifier = path.rsplit("/", 1)[1]
        if (isinstance(value, dict) and value.get("code") == "receipt_not_found"
                and value.get("requestId", identifier) == identifier):
            raise EngineGatewayError("receipt_not_found", f"未找到请求 {identifier} 的回执，请核对租约代次，禁止盲目重发")
        raise EngineGatewayError("gateway_receipt_unavailable", f"请求 {identifier} 的查询响应无法核验，请人工核对网关")
    if input_rejection:
        if (type(value) is dict and set(value) == {"status", "code"} and value["status"] == "rejected"
                and type(value["code"]) is str and re.fullmatch(r"[a-z0-9_]{1,64}", value["code"])):
            raise GatewayInputRejected(value["code"], "authoring input staging was rejected before native execution")
        _invalid("invalid authoring staging rejection receipt")
    if admission_error:
        code = value.get("code") if isinstance(value, dict) else None
        expected = "command_capacity" if path.endswith("/command") else "request_capacity"
        envelope = json.loads(payload)
        if (not isinstance(value, dict) or value.get("status") != "rejected" or
                not (set(value) == {"code", "status"} or
                     set(value) == {"code", "status", "requestId", "fence", "reason", "nextAction"}
                     and value["requestId"] == (envelope.get("commandId") or envelope.get("requestId"))
                     and value["fence"] == envelope.get("fence")
                     and type(value["fence"]) is type(envelope.get("fence")))):
            _invalid("unconfirmed gateway refusal")
        if status == 409 and code == "receipt_expired":
            raise GatewayAdmissionRefused(code, "回执已超出保留窗口，禁止重放，请核对当前持有者")
        if status != 503 or code != expected:
            _invalid("unconfirmed gateway refusal")
        if expected == "command_capacity":
            raise GatewayCommandCapacity()
        raise GatewayAdmissionRefused(code, "租约账本已满，请求未受理，请安全停止并释放")
    if capture_rejection or map_rejection:
        if (isinstance(value, dict) and set(value) == {"status", "code"} and value["status"] == "rejected"
                and isinstance(value.get("code"), str) and re.fullmatch(r"[a-z0-9_]{1,64}", value["code"])):
            if capture_rejection:
                raise GatewayCaptureRejected(value["code"], status)
            raise GatewayMapRejected(value["code"], status)
        if status == 404 and method == "GET":
            raise GatewayMapRejected("opendrive_operation_not_found", 404)
        if status == 404 and value == {"detail": "Not Found"}:
            raise GatewayMapRejected("opendrive_gateway_unsupported", 503)
        _invalid("invalid gateway rejection receipt")


class EngineGatewayClient:
    def __init__(self, url=None, *, timeout=2.0):
        # Fixed deployment configuration, never a request-supplied URL.
        self.url = url if url is not None else os.environ.get("AW_HIL_CARLA_GATEWAY_URL", "http://127.0.0.1:8001")
        self.timeout = timeout
        self._busy = False
        self._resolver = None

    async def _addresses(self, host, port):
        try:
            ipaddress.ip_address(host)
            return [(host, port)]
        except ValueError:
            # Shield only DNS, retaining its slot until getaddrinfo really
            # completes. Cancellation cannot accumulate resolver threads.
            loop = asyncio.get_running_loop()
            self._resolver = asyncio.create_task(loop.getaddrinfo(host, port, type=socket.SOCK_STREAM))
            self._resolver.add_done_callback(lambda task: None if task.cancelled() else task.exception())
            rows = await asyncio.shield(self._resolver)
            return list(dict.fromkeys((row[4][0], row[4][1]) for row in rows))

    async def _read_body(self, reader, headers, limit=MAX_RESPONSE_BYTES):
        if "content-encoding" in headers and headers["content-encoding"].lower() != "identity":
            _invalid("compressed responses are unsupported")
        transfer = headers.get("transfer-encoding", "").lower()
        length = headers.get("content-length")
        if transfer:
            if transfer != "chunked" or length is not None:
                _invalid("unsupported or ambiguous response framing")
            body = bytearray()
            chunks = 0
            while True:
                line = await reader.readuntil(b"\r\n")
                chunks += 1
                if len(line) > 128 or chunks > 4096:
                    _invalid("excessive chunk metadata")
                token = line[:-2].split(b";", 1)[0]
                if not re.fullmatch(rb"[0-9a-fA-F]{1,8}", token):
                    _invalid("invalid chunk size")
                size = int(token, 16)
                if len(body) + size > limit:
                    _invalid("response exceeds 256 KiB")
                if size == 0:
                    # No trailers are needed by this JSON contract. Reject
                    # rather than read an unbounded trailer section.
                    if await reader.readexactly(2) != b"\r\n":
                        _invalid("response trailers are unsupported")
                    return bytes(body)
                body.extend(await reader.readexactly(size))
                if await reader.readexactly(2) != b"\r\n":
                    _invalid("invalid chunk delimiter")
        if length is not None:
            if not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > limit:
                _invalid("invalid content-length or response exceeds 256 KiB")
            return await reader.readexactly(int(length))
        body = bytearray()
        while True:
            part = await reader.read(min(65536, limit + 1 - len(body)))
            if not part:
                return bytes(body)
            body.extend(part)
            if len(body) > limit:
                _invalid("response exceeds 256 KiB")

    async def _request(self, scheme, host, port, *, method="GET", path="/api/engine/session", body=None,
                       execution=False, sent=None, map_identity=None, map_operation=False, authoring_kind=None):
        writer = None
        try:
            step = _step_connection.get()
            if step is not None and not step.accepts(self, scheme, host, port, method, path):
                step = None
            stream = step.take() if step is not None else None
            if stream is not None:
                reader, writer = stream
            addresses = [] if stream is not None else await self._addresses(host, port)
            last_error = None
            for address, address_port in addresses:
                try:
                    reader, writer = await asyncio.open_connection(address, address_port,
                        ssl=ssl.create_default_context() if scheme == "https" else None,
                        server_hostname=host if scheme == "https" else None,
                        limit=MAX_HEADER_BYTES)
                    break
                except OSError as exc:
                    last_error = exc
            if writer is None:
                raise last_error or OSError("gateway host has no addresses")
            authority = f"[{host}]" if ":" in host else host
            key_header = ""
            if execution:
                key = _execution_key()
                key_header = f"X-AIStar-Execution-Key: {key}\r\n"
            payload = body or b""
            media = "application/xml" if map_operation or authoring_kind == "road" else "application/json"
            body_header = f"Content-Type: {media}\r\nContent-Length: {len(payload)}\r\n" if method in {"POST", "PUT"} else ""
            if map_identity is not None:
                body_header += f"X-AIStar-Expected-Gateway: {map_identity}\r\n"
            keep = step is not None and (method == "GET" or step.binding is not None)
            request = (f"{method} {path} HTTP/1.1\r\nHost: {authority}:{port}\r\n"
                       f"Accept: application/json\r\nAccept-Encoding: identity\r\n{key_header}{body_header}"
                       f"Connection: {'keep-alive' if keep else 'close'}\r\n\r\n")
            if sent is not None and method in {"POST", "PUT"} and path != AUTHORING_PREPARATION_PATH:
                sent["value"] = True
            if (map_operation or authoring_kind is not None) and payload:
                writer.write(request.encode("ascii"))
                for offset in range(0, len(payload), 64 * 1024):
                    writer.write(payload[offset:offset + 64 * 1024])
                    await writer.drain()
            else:
                writer.write(request.encode("ascii") + payload)
                await writer.drain()
            header = await reader.readuntil(b"\r\n\r\n")
            status, protocol, headers, flags = _response_headers(header, method, path, map_operation, authoring_kind)
            response_limit = (16 * 1024 * 1024 if path == "/api/engine/exam/map-geometry/readback" else
                              4 * 1024 * 1024 if path == "/api/engine/exam/native-source" else MAX_RESPONSE_BYTES)
            body = await self._read_body(reader, headers, response_limit)
            try:
                value = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object,
                    parse_constant=lambda _: _invalid("nonfinite JSON number"))
            except (ValueError, UnicodeError, RecursionError):
                _invalid("response is not valid bounded UTF-8 JSON")
            _response_refusal(value, status, flags, payload, path, method)
            result = validate_session(value) if not execution else value
            if (keep and protocol == "HTTP/1.1" and "content-length" in headers
                    and "transfer-encoding" not in headers and "upgrade" not in headers
                    and headers.get("connection", "").lower() in {"", "keep-alive"}
                    and not reader.at_eof() and getattr(reader, "_buffer", None) == b""):
                step.stream = reader, writer
                writer = None
            return result
        finally:
            if writer is not None:
                _close_stream(writer)

    async def observe(self):
        if self._busy or (self._resolver is not None and not self._resolver.done()):
            raise EngineGatewayError("gateway_busy", "one observation is already in flight; no request was queued")
        scheme, host, port = _origin(self.url)
        self._busy = True
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self.timeout):
                session = await self._request(scheme, host, port)
            return {"status": "available", "session": session, "checkedAt": time.time(),
                    "roundTripMs": round((time.perf_counter() - started) * 1000, 3),
                    "executionReady": False}
        except TimeoutError:
            raise EngineGatewayError("gateway_timeout", "observation exceeded its total deadline; no cached session or fallback was returned") from None
        except EngineGatewayError:
            raise
        except (OSError, EOFError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            raise EngineGatewayError("gateway_unreachable", "could not read a complete valid gateway response") from None
        finally:
            self._busy = False

    async def execute_request(self, method, path, payload=None):
        """Fixed deployment-origin execution routes, one flight and no retries."""
        fixed_post = {"/api/engine/execution/lease", "/api/engine/execution/lease/renew",
                      "/api/engine/execution/lease/release", "/api/engine/execution/command",
                      NATIVE_CAPTURE_PATH, AUTHORING_PREPARATION_PATH, CONTENT_PACK_OBSERVE_PATH}
        fixed_get = {"/api/engine/execution/status"}
        uuid_path = re.fullmatch(r"/api/engine/execution/(?:receipt|lease-request|content-packs/receipt)/([0-9a-f-]{36})", path) if isinstance(path, str) else None
        try:
            allowed_get = path in fixed_get or uuid_path is not None and str(uuid.UUID(uuid_path[1])) == uuid_path[1]
        except ValueError:
            allowed_get = False
        if (method == "POST" and path not in fixed_post or method == "GET" and not allowed_get
                or method not in {"GET", "POST"}):
            raise EngineGatewayError("gateway_execution_route", "execution route is not allowlisted")
        if method == "POST" and path == "/api/engine/execution/command":
            step = _step_connection.get()
            if (step is not None and step.binding is not None and step.owner is asyncio.current_task()
                    and (not isinstance(payload, dict) or payload.get("action") != "advance"
                         or payload.get("binding") != step.binding)):
                raise EngineGatewayError("gateway_execution_rejected", "expected a bound continuous advance")
        body = encode_execution_body(payload) if method == "POST" else None
        return await self._execution_request(method, path, body)

    async def content_pack_observation(self):
        return await self.execute_request("POST", CONTENT_PACK_OBSERVE_PATH, {})

    async def content_pack_receipt(self, command_id):
        try:
            if not isinstance(command_id, str) or str(uuid.UUID(command_id)) != command_id:
                raise ValueError
        except ValueError:
            raise EngineGatewayError("gateway_execution_route", "invalid content pack operation identity") from None
        return await self.execute_request("GET", "/api/engine/execution/content-packs/receipt/" + command_id)

    async def opendrive_request(self, method, sha256, request_id, *, body=None, expected_gateway=None):
        try:
            canonical_request_id = isinstance(request_id, str) and str(uuid.UUID(request_id)) == request_id
        except ValueError:
            canonical_request_id = False
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256) or not canonical_request_id:
            raise EngineGatewayError("gateway_execution_route", "invalid OpenDRIVE operation identity")
        identity = None
        if method == "POST" and isinstance(body, bytes) and 0 < len(body) <= MAX_OPENDRIVE_EXECUTION_BYTES:
            try:
                identity = json.dumps(expected_gateway, sort_keys=True, separators=(",", ":"), allow_nan=False)
                if not 1 <= len(identity) <= 4096:
                    raise ValueError
            except (TypeError, ValueError, RecursionError):
                raise EngineGatewayError("gateway_execution_body", "invalid bounded gateway identity") from None
        elif method != "GET" or body is not None or expected_gateway is not None:
            raise EngineGatewayError("gateway_execution_body", "invalid OpenDRIVE request body")
        path = f"/api/engine/execution/maps/opendrive/{sha256}/{request_id}"
        return await self._execution_request(method, path, body, map_identity=identity, map_operation=True)

    async def preparation_source(self):
        """Observe native preparation handles without forging session.connected."""
        result = await self.execute_request("POST", AUTHORING_PREPARATION_PATH, {})
        return validate_preparation_source(result)

    async def exam_request(self, method, run_id, action=None, payload=None):
        """Exam commands share the fixed gateway origin and uncertain-write handling."""
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", run_id):
            raise EngineGatewayError("gateway_execution_route", "invalid exam Run identity")
        if (method, action) not in {("GET", None), ("POST", "start"), ("POST", "stop"), ("POST", "shadow"), ("POST", "shadow-activate"), ("POST", "shadow-cancel")}:
            raise EngineGatewayError("gateway_execution_route", "unsupported exam operation")
        raw = None if method == "GET" else json.dumps(payload or {},sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        if raw is not None and len(raw) > 4*1024*1024:
            raise EngineGatewayError("gateway_execution_body", "exam plan exceeds 4 MiB")
        path = "/api/engine/exam/runs/" + run_id + ("/" + action if action else "")
        return await self._execution_request(method, path, raw)

    async def exam_native_source(self):
        return await self._execution_request("GET","/api/engine/exam/native-source",None)

    async def native_map_geometry(self):
        from cluster_runtime.native_map_geometry import validate_map_geometry
        return validate_map_geometry(await self._execution_request(
            "GET", "/api/engine/exam/map-geometry/readback", None))

    async def stage_authoring_input(self, lease_id, fence, sha256, kind, raw):
        try:
            lease_valid = type(lease_id) is str and str(uuid.UUID(lease_id)) == lease_id
        except ValueError:
            lease_valid = False
        limit = 4 * 1024 * 1024 if kind == "plan" else MAX_OPENDRIVE_EXECUTION_BYTES
        if (not lease_valid or type(fence) is not int or not 0 <= fence <= MAX_SAFE_INTEGER
                or type(sha256) is not str or not re.fullmatch(r"[0-9a-f]{64}", sha256)
                or kind not in {"plan", "road"} or type(raw) is not bytes or not 0 < len(raw) <= limit):
            raise EngineGatewayError("gateway_execution_body", "invalid bounded authoring input identity or bytes")
        import hashlib
        if hashlib.sha256(raw).hexdigest() != sha256:
            raise EngineGatewayError("gateway_execution_body", "authoring input digest differs from bytes")
        path = f"/api/engine/execution/authoring-inputs/{lease_id}/{fence}/{sha256}?kind={kind}"
        result = await self._execution_request("PUT", path, raw, authoring_kind=kind)
        if (type(result) is not dict or set(result) != {"kind", "sha256", "bytes", "stored", "replayed"}
                or result["kind"] != kind or result["sha256"] != sha256 or type(result["bytes"]) is not int
                or result["bytes"] != len(raw) or result["stored"] is not True or type(result["replayed"]) is not bool):
            raise GatewayOutcomeUnknown()
        return result

    async def _execution_request(self, method, path, body, *, map_identity=None, map_operation=False, authoring_kind=None):
        _execution_key()
        if self._busy or (self._resolver is not None and not self._resolver.done()):
            raise EngineGatewayError("gateway_busy", "one gateway request is already in flight; nothing was queued")
        scheme, host, port = _origin(self.url)
        if map_operation:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False
            if not loopback:
                raise EngineGatewayError("gateway_configuration", "OpenDRIVE execution requires a numeric loopback gateway")
        self._busy = True
        sent = {"value": False}
        try:
            async with asyncio.timeout(self.timeout):
                if authoring_kind is not None:
                    return await self._request(scheme, host, port, method=method, path=path, body=body,
                        execution=True, sent=sent, authoring_kind=authoring_kind)
                if map_operation:
                    return await self._request(scheme, host, port, method=method, path=path, body=body,
                        execution=True, sent=sent, map_identity=map_identity, map_operation=True)
                return await self._request(scheme, host, port, method=method, path=path, body=body, execution=True, sent=sent)
        except BaseException as exc:
            if isinstance(exc, (GatewayCaptureRejected, GatewayMapRejected, GatewayAdmissionRefused, GatewayInputRejected)):
                raise
            if sent["value"]:
                raise GatewayOutcomeUnknown() from None
            if isinstance(exc, (EngineGatewayError, asyncio.CancelledError)):
                raise
            if isinstance(exc, (OSError, EOFError, ValueError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError)):
                raise EngineGatewayError("gateway_execution_unreachable", "execution request did not receive a response before its deadline") from None
            raise
        finally:
            self._busy = False


# One deployment-scoped client is shared by observation and execution
# preflight. Creating a new client per request would bypass its flight limit.
gateway_client = EngineGatewayClient()
