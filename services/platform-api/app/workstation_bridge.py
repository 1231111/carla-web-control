"""Allowlisted workstation transport. Run execution stays in engine_gateway."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import ssl
from contextlib import suppress
from urllib.parse import urlencode

import h11
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .engine_gateway import EngineGatewayError, _origin


_READ = {
    "status", "runtime/status", "engine/session", "manual-driving/traffic-review",
    "scenario/participants", "scenario/participants/blueprints", "lidar/road",
}
_QUERY = {
    "lidar": {"after_scan"},
    "spawn/if-empty/check": {"expected_world_id", "expected_connected_at", "blueprint_filter"},
    "camera/frame.jpg": {"world_id", "camera_id", "parent_id", "generation", "after_frame", "wait_ms"},
    "camera/detection/frame.jpg": {"world_id", "camera_id", "parent_id", "generation", "frame", "latest"},
}
_READ.update(_QUERY)
_OPERATION = re.compile(r"spawn/if-empty/operations/[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")
_WRITE = {
    "runtime/start", "connect", "keyboard-control", "control", "autopilot/true",
    "autopilot/false", "stream", "safety/reset", "spawn/if-empty/verified",
    "scenario/participants/apply", "scenario/participants/stop",
}
_TIMEOUTS = {"keyboard-control": .8, "lidar/road": 15, "spawn/if-empty/verified": 30}
_MAX_REQUEST = 64 * 1024
_MAX_RESPONSE = 32 * 1024 * 1024
_PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))


def _address(value):
    ip = ipaddress.ip_address(value)
    return getattr(ip, "ipv4_mapped", None) or ip


def _private(ip):
    return ip.is_loopback or any(ip in block for block in _PRIVATE)


async def _addresses(host):
    try:
        return [_address(host)]
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", host):
            raise ValueError("invalid host") from None
    rows = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [_address(row[4][0]) for row in rows]


def _settings(name):
    return [v.strip() for v in os.getenv(name, "").split(",") if v.strip()]


async def _trusted_proxy(ip):
    if not _private(ip):
        return False
    for entry in _settings("AW_HIL_WORKSTATION_TRUSTED_PROXIES"):
        try:
            if ip in ipaddress.ip_network(entry):
                return True
        except ValueError:
            if ip in await _addresses(entry):
                return True
    return False


def _local(host):
    if host == "localhost":
        return True
    try:
        return _address(host).is_loopback
    except ValueError:
        return False


async def _check_source(conn):
    # Never rely on client forwarding headers to establish locality. The
    # workstation proxy must preserve Origin and omit forwarded headers.
    headers = conn.headers
    denied = HTTPException(403, "工作站来源未获授权")
    if (not conn.client or len(headers.getlist("host")) != 1
            or any(len(headers.getlist(key)) > 1 for key in ("origin", "x-aw-user", "content-type"))
            or any(k in {"forwarded", "via", "x-real-ip", "x-aistar-execution-key"}
                   or k.startswith("x-forwarded-") for k in headers)):
        raise denied
    try:
        peer = _address(conn.client.host)
        origin = headers.get("origin")
        allowed = [_origin(url) for url in _settings("AW_HIL_WORKSTATION_ORIGINS")]
        if origin is not None:
            supplied = _origin(origin)
            if not _local(supplied[1]) and supplied not in allowed:
                raise denied
        if peer.is_loopback:
            # A page on a rebinding domain can omit Origin on same-site GET.
            host = _origin("http://" + headers["host"])[1]
            if not _local(host) and all(host != entry[1] for entry in allowed):
                raise denied
        elif (not origin and conn.scope.get("method") != "GET") or not await _trusted_proxy(peer):
            raise denied
    except (ValueError, EngineGatewayError, OSError):
        raise denied from None


async def _target():
    url = os.getenv("AW_HIL_CARLA_GATEWAY_URL", "http://127.0.0.1:8001")
    scheme, host, port = _origin(url)
    addresses = await _addresses(host)
    if not addresses or not all(_private(ip) for ip in addresses):
        raise ValueError("workstation gateway must be private")
    # Pin the checked address for this request, retaining original Host and SNI.
    authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    return scheme, host, port, authority, str(min(addresses, key=lambda ip: ip.version))


def _route(request, path):
    raw = request.scope.get("raw_path", request.scope["path"].encode())
    if (raw != ("/engine-api/" + path).encode()
            or (request.method == "POST" and path not in _WRITE)
            or (request.method == "GET" and path not in _READ and not _OPERATION.fullmatch(path))):
        raise HTTPException(404, "工作站接口未开放")
    if len(request.scope["query_string"]) > 2048:
        raise HTTPException(414, "请求参数过长")
    query = request.query_params
    if (len(query.multi_items()) != len(query) or set(query) - _QUERY.get(path, set())
            or any(not re.fullmatch(r"[A-Za-z0-9_.:-]{1,256}", v) for v in query.values())):
        raise HTTPException(400, "请求参数不受支持")
    return "/api/" + path + ("?" + urlencode(query) if query else "")


def _unique_object(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate JSON key")
    return result


async def _body(request):
    if request.method == "POST":
        if (request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json"
                or request.headers.get("content-encoding", "identity").lower() != "identity"):
            raise HTTPException(415, "仅接受 JSON 请求")
    data = bytearray()
    async for chunk in request.stream():
        if chunk and request.method != "POST":
            raise HTTPException(400, "只读请求不接受请求体")
        if len(data) + len(chunk) > _MAX_REQUEST:
            raise HTTPException(413, "请求体过大")
        data.extend(chunk)
    if request.method == "GET":
        return b""
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(value, dict):
            raise ValueError
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    except (ValueError, RecursionError):
        raise HTTPException(400, "请求体必须为有效的 JSON 对象") from None


async def _response(protocol, reader):
    content = bytearray()
    headers = {"cache-control": "no-store", "x-content-type-options": "nosniff"}
    while True:
        event = protocol.next_event()
        if event is h11.NEED_DATA:
            protocol.receive_data(await reader.read(64 * 1024))
        elif isinstance(event, h11.Response):
            status = event.status_code
            if 300 <= status < 400 or status >= 600:
                raise ValueError("unexpected status")
            fields = {name for name, _ in event.headers}
            if {b"transfer-encoding", b"content-length"} <= fields:
                raise ValueError("ambiguous response framing")
            for name, value in event.headers:
                if name == b"content-length" and int(value) > _MAX_RESPONSE:
                    raise ValueError("response too large")
                if name == b"content-encoding" and value.lower() != b"identity":
                    raise ValueError("unexpected response encoding")
                if name == b"content-type" and value.partition(b";")[0].lower() not in {
                        b"application/json", b"image/jpeg", b"text/plain"}:
                    raise ValueError("unexpected response type")
                if name in (b"content-type", b"x-aistar-frame", b"x-aistar-detection"):
                    key = name.decode("ascii")
                    if key in headers:
                        raise ValueError("ambiguous frame metadata")
                    headers[key] = value.decode("latin-1")
        elif isinstance(event, h11.Data):
            if len(content) + len(event.data) > _MAX_RESPONSE:
                raise ValueError("response too large")
            content.extend(event.data)
        elif isinstance(event, h11.EndOfMessage):
            return Response(memoryview(content), status_code=status, headers=headers)
        else:
            raise ValueError("unexpected HTTP event")


async def _exchange(method, route, body):
    scheme, host, port, authority, address = await _target()
    secure = scheme == "https"
    reader, writer = await asyncio.open_connection(
        address, port, ssl=ssl.create_default_context() if secure else None,
        server_hostname=host if secure else None)
    try:
        # Build a fresh request. No browser cookies, identity, execution key,
        # proxy, or hop-by-hop fields are forwarded to the gateway.
        headers = [(b"Host", authority.encode()), (b"Connection", b"close"), (b"Accept-Encoding", b"identity")]
        if method == "POST":
            headers.extend([(b"Content-Type", b"application/json"), (b"Content-Length", str(len(body)).encode())])
        protocol = h11.Connection(h11.CLIENT, max_incomplete_event_size=64 * 1024)
        writer.write(protocol.send(h11.Request(method=method, target=route, headers=headers)))
        if body:
            writer.write(protocol.send(h11.Data(data=body)))
        writer.write(protocol.send(h11.EndOfMessage()))
        await writer.drain()
        return await _response(protocol, reader)
    finally:
        writer.close()


class _DirectSocket(connect):
    def process_redirect(self, exc):
        # websockets follows HTTP redirects by default, even without a proxy.
        return exc


async def _relay(ws, upstream):
    async def observe():
        async for packet in upstream:
            async with asyncio.timeout(2):
                if isinstance(packet, str):
                    await ws.send_text(packet)
                else:
                    await ws.send_bytes(packet)
        return 1000

    async def listen():
        while True:
            event = await ws.receive()
            if event["type"] == "websocket.disconnect":
                return None
            text = event.get("text")
            try:
                if not text or len(text) > 64 or json.loads(text, object_pairs_hook=_unique_object) != {"type": "ping"}:
                    return 1008
            except ValueError:
                return 1008
            # The upstream also implements control. Never pass arbitrary messages.
            async with asyncio.timeout(2):
                await upstream.send('{"type":"ping"}')

    tasks = [asyncio.create_task(listen()), asyncio.create_task(observe())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        return next(task.result() for task in tasks if task in done)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def workstation_router(require_perm):
    router = APIRouter(include_in_schema=False)

    @router.api_route("/engine-api/{path:path}", methods=["GET", "POST"])
    async def bridge(request: Request, path: str):
        route = _route(request, path)
        detail = "引擎网关请求失败"
        if request.method == "POST":
            detail += "，操作结果未知，请只读核对，未自动重发"
        try:
            async with asyncio.timeout(_TIMEOUTS.get(path, 8)):
                await _check_source(request)
                if request.method == "POST":
                    require_perm(request, "write")
                body = await _body(request)
                return await _exchange(request.method, route, body)
        except TimeoutError:
            raise HTTPException(504, detail) from None
        except (OSError, ValueError, EngineGatewayError, h11.ProtocolError):
            raise HTTPException(502, detail) from None

    @router.websocket("/engine-ws")
    async def realtime(ws: WebSocket):
        code = 1011
        try:
            async with asyncio.timeout(4):
                if ws.scope.get("raw_path", b"/engine-ws") != b"/engine-ws" or ws.scope["query_string"]:
                    raise HTTPException(403)
                await _check_source(ws)
                scheme, _, port, authority, address = await _target()
            protocol = "wss" if scheme == "https" else "ws"
            async with _DirectSocket(f"{protocol}://{authority}/ws", host=address, port=port,
                                     proxy=None, open_timeout=4, close_timeout=1,
                                     max_size=4 * 1024 * 1024, max_queue=4) as upstream:
                await ws.accept()
                code = await _relay(ws, upstream)
        except HTTPException:
            code = 1008
        except (OSError, ValueError, EngineGatewayError, WebSocketException, WebSocketDisconnect):
            pass
        finally:
            if code is not None:
                with suppress(OSError, RuntimeError, WebSocketDisconnect):
                    await ws.close(code=code)

    return router
