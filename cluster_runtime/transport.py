"""Bounded internal HTTPS, with one client connection per worker and no implicit retry."""
from __future__ import annotations

import hmac
import http.client
import json
import math
import os
import re
from pathlib import Path
import ssl
import threading
import time
from urllib.parse import urlsplit
import uuid


VERSION = "aw-hil.cluster/1"
VERSION_HEADER = "X-AW-Cluster-Version"


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate JSON field")
    return obj


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON value")
    return number


def strict_json(data):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique,
                          parse_float=_finite, parse_constant=_finite)
    except RecursionError as exc:
        raise ValueError("JSON nesting exceeds limit") from exc


def token_from_env(name):
    path = os.environ.get(name)
    if not path:
        raise ValueError(f"{name} must name a service credential file")
    value = Path(path).read_text(encoding="ascii").strip()
    if not 32 <= len(value) <= 4096 or not all(33 <= ord(c) <= 126 for c in value):
        raise ValueError(f"Invalid service credential in {name}")
    return value


class ServiceUnavailable(ConnectionError):
    """A missing response is not evidence that a write did not happen."""


class Endpoint:
    def __init__(self, origin, context, token):
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.path not in ("", "/")
                or url.username is not None or any(c in origin for c in "?#\\") or not url.port
                or any(not 33 <= ord(c) <= 126 for c in origin)
                or not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED):
            raise ValueError("Expected a verified HTTPS service origin with an explicit port")
        self.origin = origin.rstrip("/")
        self._host, self._port = url.hostname, url.port
        self._context, self._token = context, token
        self._local = threading.local()

    @classmethod
    def from_env(cls, prefix):
        def field(name):
            key = prefix + "_" + name
            if not os.environ.get(key):
                raise ValueError(f"Missing service setting {key}")
            return os.environ[key]

        context = ssl.create_default_context(cafile=field("CA_FILE"))
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(field("CERT_FILE"), field("KEY_FILE"))
        return cls(field("URL"), context, token_from_env(prefix + "_TOKEN_FILE"))

    def close(self):
        self._local.role = None
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            connection.close()
            self._local.connection = None

    def require_distinct(self, other):
        if (self._host.lower(), self._port) == (other._host.lower(), other._port) or hmac.compare_digest(
                self._token, other._token):
            raise ValueError("Independent service addresses and credentials required")

    def require_read_peer(self, other):
        if (self._host.lower(), self._port) != (other._host.lower(), other._port) or hmac.compare_digest(
                self._token, other._token):
            raise ValueError("Cold verification requires the same archive with separate read credentials")

    def request(self, method, path, body=None, *, timeout=1.5, max_bytes=65536,
                headers=None, accept="application/json"):
        receipt_path = bool(re.fullmatch(r"/internal/v1/exam/slots/[A-Za-z0-9_.-]+/(?:frame|shadow/[A-Za-z0-9_.-]+/frame)", path))
        maximum_timeout = 30.5 if receipt_path else 30
        if not path.startswith("/internal/v1/") or not 0 < timeout <= maximum_timeout or max_bytes < 0:
            raise ValueError("Invalid internal service request")
        deadline = time.monotonic() + timeout
        if time.monotonic() - getattr(self._local, "last_used", 0) > 10:
            self.close()
        conn = getattr(self._local, "connection", None)
        if conn is None:
            conn = self._local.connection = http.client.HTTPSConnection(
                self._host, self._port, context=self._context, timeout=timeout)

        def bound():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Service deadline elapsed")
            conn.timeout = remaining
            if conn.sock is not None:
                conn.sock.settimeout(remaining)

        request_headers = {"Content-Type": "application/json", **(headers or {}),
                           VERSION_HEADER: VERSION,
                           "Authorization": "Bearer " + self._token, "Accept": accept}
        try:
            bound()
            conn.request(method, path, body=body, headers=request_headers)
            bound()
            with conn.getresponse() as response:
                if response.status != 200:
                    self.close()
                    if response.status == 404:
                        raise FileNotFoundError("No matching stored evidence")
                    if response.status == 409:
                        raise FileExistsError("Conflicting service operation")
                    raise ServiceUnavailable(f"Internal service returned HTTP {response.status}")
                if (response.headers.get_content_type() != accept or response.length is None
                        or len(response.headers.get_all("Content-Length", [])) != 1
                        or len(response.headers.get_all("Content-Type", [])) != 1
                        or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                        or response.length > max_bytes):
                    raise ServiceUnavailable("Unexpected response type or size")
                size = response.length
                data = bytearray()
                while len(data) < size:
                    bound()
                    part = response.read1(min(256 * 1024, size - len(data)))
                    if not part:
                        raise ServiceUnavailable("Truncated internal response")
                    data.extend(part)
                bound()
                self._local.last_used = time.monotonic()
                return bytes(data)
        except (FileNotFoundError, FileExistsError, TimeoutError, ServiceUnavailable):
            self.close()
            raise
        except (OSError, http.client.HTTPException) as exc:
            self.close()
            raise ServiceUnavailable("Internal service request was not confirmed") from exc

    def json(self, method, path, body=None, **options):
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
        try:
            document = strict_json(self.request(method, path, body, **options))
        except ValueError as exc:
            raise ServiceUnavailable("Invalid service JSON") from exc
        if type(document) is not dict:
            raise ServiceUnavailable("Expected a service response object")
        return document

    def verify(self, service, *, timeout=1.5):
        info = self.json("GET", "/internal/v1/capabilities", timeout=timeout)
        instance = info.get("instanceId")
        try:
            valid_identity = type(instance) is str and str(uuid.UUID(instance)) == instance
        except ValueError:
            valid_identity = False
        if (info.get("service") != service or info.get("ready") is not True
                or not valid_identity or info.get("productionAccepted") is not False
                or info.get("contractVersion", VERSION) != VERSION
                or not isinstance(info.get("contractVersions"), list) or VERSION not in info["contractVersions"]):
            self.close()
            raise ServiceUnavailable("Service role, readiness or version mismatch")
        self._local.role = service
        return info

    def ensure_role(self, service, *, timeout=.5):
        connection = getattr(self._local, "connection", None)
        if (getattr(self._local, "role", None) != service or not connection or not connection.sock
                or time.monotonic() - self._local.last_used >= 9):
            self.verify(service, timeout=timeout)


def service_app(service, token, *, ready=None, read_token=None, sensor_token=None):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    if not token or read_token is not None and (not read_token or token == read_token):
        raise ValueError("Independent service credentials required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    instance = str(uuid.uuid4())
    capability = "/internal/v1/capabilities"
    writer = ("Bearer " + token).encode("ascii")
    reader = ("Bearer " + (read_token or token)).encode("ascii")
    if sensor_token is not None and sensor_token in {token,read_token}:
        raise ValueError("Sensor-only credentials must be independent of evidence credentials")
    sensor_reader = ("Bearer " + sensor_token).encode("ascii") if sensor_token else None
    slots = threading.BoundedSemaphore(12)

    @app.middleware("http")
    async def authorize(request, call_next):
        if (request.scope.get("scheme") != "https" or any(
                name.startswith("x-forwarded-") or name in {"forwarded", "via", "x-real-ip",
                                                            "x-client-cert", "x-ssl-client-cert"}
                for name in request.headers)):
            return JSONResponse({"error": "direct_tls_required"}, 403)
        if request.headers.getlist(VERSION_HEADER.lower()) != [VERSION]:
            return JSONResponse({"error": "contract_version_mismatch"}, 400)
        path = request.url.path
        credentials = request.headers.getlist("authorization")
        value = credentials[0].encode("latin1") if len(credentials) == 1 else b""
        can_write = hmac.compare_digest(value, writer)
        if request.method == "GET" and not path.endswith("/watermarks"):
            allowed = hmac.compare_digest(value, reader) or (path == capability and can_write)
            if service == "archive" and re.fullmatch(
                    r"/internal/v1/exam/(?:runs/[A-Za-z0-9][A-Za-z0-9_.-]{0,127}/execution|execution-worlds/[0-9]{1,20})", path):
                # Runtime writers need only their bounded execution receipts
                # to reconcile unknown ACKs. Full archive/blob reads retain
                # their independent reader/sensor-only capabilities.
                allowed = allowed or can_write
            if sensor_reader is not None and re.fullmatch(r"/internal/v1/exam/runs/[A-Za-z0-9][A-Za-z0-9_.-]{0,127}/blobs/[0-9a-f]{64}",path):
                allowed = allowed or hmac.compare_digest(value,sensor_reader)
        else:
            allowed = can_write
        if not allowed:
            return JSONResponse({"error": "unauthorized"}, 401)
        if not slots.acquire(blocking=False):
            return JSONResponse({"error": "busy"}, 503)
        try:
            result = await call_next(request)
            result.headers["Cache-Control"] = "no-store"
            return result
        finally:
            slots.release()

    async def failure(request, exc):
        status = (403 if isinstance(exc, PermissionError) else 404 if isinstance(exc, FileNotFoundError)
                  else 409 if isinstance(exc, FileExistsError) else 400 if isinstance(exc, ValueError) else 503)
        return JSONResponse({"error": "request_rejected" if status < 500 else "storage_unavailable"}, status)

    for kind in (OSError, ValueError):
        app.add_exception_handler(kind, failure)

    @app.get(capability)
    async def capabilities():
        try:
            available = ready is None or await run_in_threadpool(ready) is True
        except (OSError, ValueError):
            available = False
        return JSONResponse({"service": service, "instanceId": instance, "contractVersion": VERSION,
                             "contractVersions": [VERSION],
                             "features": [service], "limits": {"requests": 12}, "configRevision": "1",
                             "ready": available, "productionAccepted": False}, 200 if available else 503)
    return app


def serve(app, *, default_port):
    """One foreground process with its own address, server identity and client CA."""
    import uvicorn
    uvicorn.run(app, host=os.getenv("AW_HIL_BIND_HOST", "127.0.0.1"),
                port=int(os.getenv("AW_HIL_BIND_PORT", str(default_port))),
                ssl_certfile=os.environ["AW_HIL_TLS_CERT_FILE"], ssl_keyfile=os.environ["AW_HIL_TLS_KEY_FILE"],
                ssl_ca_certs=os.environ["AW_HIL_TLS_CA_FILE"], ssl_cert_reqs=ssl.CERT_REQUIRED,
                workers=1, proxy_headers=False, ws="none", server_header=False,
                limit_concurrency=32, timeout_keep_alive=15, timeout_graceful_shutdown=10)
