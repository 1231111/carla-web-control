"""Offline ASGI tests. No native gateway, HTTP listener, DNS or TCP connection."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_workstation_bridge.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import asyncio
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI, HTTPException

from app import workstation_bridge as bridge


def _permission(request, action):
    if request.headers.get("x-aw-user") == "viewer":
        raise HTTPException(403, "viewer")


class _GatewaySocket:
    def __init__(self, packets=(), end=False):
        self.packets = packets
        self.end = end
        self.closed = self.subscription_closed = False
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    async def send(self, packet):
        self.sent.append(packet)

    async def __aiter__(self):
        try:
            for packet in self.packets:
                yield packet
            if not self.end:
                await asyncio.Future()
        finally:
            self.subscription_closed = True


class WorkstationBridge(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, {
            "AW_HIL_CARLA_GATEWAY_URL": "http://127.0.0.1:8001",
            "AW_HIL_WORKSTATION_ORIGINS": "",
            "AW_HIL_WORKSTATION_TRUSTED_PROXIES": "",
            "AW_HIL_CARLA_EXECUTION_KEY": "secret-never-sent" * 3,
        }))
        self.permission = Mock(side_effect=_permission)
        self.app = FastAPI()
        self.app.include_router(bridge.workstation_router(self.permission))
        self.open = self.enterContext(patch.object(asyncio, "open_connection"))
        self.lookup = self.enterContext(patch.object(asyncio.get_running_loop(), "getaddrinfo"))
        self.socket = self.enterContext(patch.object(bridge, "_DirectSocket"))
        self.reply()

    def reply(self, status=200, body=b"{}", headers=b"Content-Type: application/json\r\n"):
        reader = asyncio.StreamReader()
        reader.feed_data(f"HTTP/1.1 {status} test\r\nContent-Length: {len(body)}\r\n".encode()
                         + headers + b"\r\n" + body)
        reader.feed_eof()
        self.writer = Mock(drain=AsyncMock())
        self.open.return_value = reader, self.writer

    def wire(self):
        return b"".join(call.args[0] for call in self.writer.write.call_args_list)

    async def call(self, path, *, method="GET", body=b"", headers=(), raw=None,
                   peer="127.0.0.1", host="127.0.0.1:8000", messages=()):
        ws = method == "WS"
        path, _, query = path.partition("?")
        prefix = "" if ws else "/engine-api/"
        scope = {"type": "websocket" if ws else "http", "scheme": "ws" if ws else "http",
                 "client": (peer, 40000), "path": prefix + path, "http_version": "1.1",
                 "raw_path": raw or (prefix + path).encode(), "query_string": query.encode(),
                 "headers": [(b"host", host.encode())] + [(k.encode(), v.encode()) for k, v in headers]}
        if ws:
            events = [{"type": "websocket.connect"}, *messages]
        else:
            scope["method"] = method
            if method == "POST" and not any(k == "content-type" for k, _ in headers):
                scope["headers"].append((b"content-type", b"application/json"))
            events = [{"type": "http.request", "body": body}]
        sent = []

        async def receive():
            if events:
                return events.pop(0)
            await asyncio.Future()

        async def send(event):
            sent.append(event)

        async with asyncio.timeout(2):
            await self.app(scope, receive, send)
        if ws:
            return sent
        return sent[0]["status"], dict(sent[0]["headers"]), sent[1]["body"]

    async def test_read_paths_and_cursor(self):
        for path in ("status", "engine/session", "runtime/status", "manual-driving/traffic-review",
                     "scenario/participants", "scenario/participants/blueprints", "lidar/road",
                     "lidar?after_scan=1234abcd-abcd%3A123%3A42%3A3",
                     "spawn/if-empty/check?expected_world_id=1&expected_connected_at=10.2&blueprint_filter=vehicle.tesla.model3",
                     "spawn/if-empty/operations/bf4dfe1a-7ea3-43d1-aed0-2106ea6d166c"):
            with self.subTest(path=path):
                self.reply()
                status, _, data = await self.call(path, headers=[("x-aw-user", "viewer")])
                self.assertEqual((status, data), (200, b"{}"))
                self.assertTrue(self.wire().startswith(f"GET /api/{path} HTTP/1.1\r\n".encode()))
                self.writer.close.assert_called_once()
        self.permission.assert_not_called()
        self.lookup.assert_not_awaited()

    async def test_writes_require_permission_and_strip_credentials(self):
        for path in ("connect", "runtime/start", "autopilot/true", "autopilot/false", "stream", "safety/reset",
                     "control", "keyboard-control", "spawn/if-empty/verified",
                     "scenario/participants/apply", "scenario/participants/stop"):
            with self.subTest(path=path):
                self.open.reset_mock()
                self.reply(409, b'{"ok":false}')
                denied = await self.call(path, method="POST", body=b"{}", headers=[("x-aw-user", "viewer")])
                self.assertEqual(denied[0], 403)
                self.open.assert_not_awaited()
                status, _, data = await self.call(path, method="POST", body=b'{"seq":2}',
                    headers=[("x-aw-user", "operator"), ("authorization", "secret"), ("cookie", "secret")])
                self.assertEqual((status, data), (409, b'{"ok":false}'))
                self.assertEqual(self.permission.call_args.args[1], "write")
                self.open.assert_awaited_once()
                self.assertTrue(self.wire().startswith(f"POST /api/{path} HTTP/1.1\r\n".encode()))
                self.assertTrue(self.wire().endswith(b'\r\n\r\n{"seq":2}'))
                for denied in (b"secret", b"x-aw-user", b"execution-key"):
                    self.assertNotIn(denied, self.wire().lower())

    async def test_media_metadata_large_payload_and_no_content(self):
        jpeg = b"\xff\xd8" + b"x" * 300000 + b"\xff\xd9"
        self.reply(200, jpeg, b"Content-Type: image/jpeg\r\nCache-Control: no-store\r\n"
                   b"X-AIStar-Frame: 50\r\nX-AIStar-Detection: e30=\r\nSet-Cookie: secret\r\n"
                   b"X-AIStar-Execution-Key: secret\r\n")
        status, headers, body = await self.call(
            "camera/detection/frame.jpg?world_id=12&frame=49&camera_id=3&parent_id=2&generation=1&latest=1")
        self.assertEqual((status, body), (200, jpeg))
        self.assertEqual(headers[b"x-aistar-frame"], b"50")
        self.assertEqual(headers[b"x-aistar-detection"], b"e30=")
        self.assertEqual(headers[b"content-type"], b"image/jpeg")
        self.assertNotIn(b"secret", headers.values())
        self.reply(204, b"", b"Cache-Control: no-store\r\n")
        status, _, body = await self.call(
            "camera/frame.jpg?world_id=12&camera_id=3&parent_id=2&generation=1&after_frame=50&wait_ms=200")
        self.assertEqual((status, body), (204, b""))

    async def test_denied_routes_queries_and_ambiguous_inputs(self):
        for path in ("runtime/stop", "engine/execution", "engine/execution/step", "engine/session/../execution",
                     "/status", "camera.mjpg", "http://127.0.0.1", "spawn/if-empty/operations/12345678",
                     "status?url=http://localhost", "lidar?after_scan=1&after_scan=2", "lidar?after_scan=1%0A",
                     "control", "status?key=secret"):
            self.assertIn((await self.call(path))[0], (400, 404), path)
        self.assertEqual((await self.call("status", raw=b"/engine-api/%73tatus"))[0], 404)
        self.assertEqual((await self.call("status", method="POST", body=b"{}"))[0], 404)
        self.assertEqual((await self.call("status", body=b"{}"))[0], 400)
        for body in (b"[]", b"{}", b'{"v":NaN}', b'{"v":1e999}', b'{"a":0,"a":1}', b"x" * 65537):
            headers = [("content-type", "text/plain")] if body == b"{}" else []
            self.assertIn((await self.call("control", method="POST", headers=headers, body=body))[0], (400, 413, 415))
        self.open.assert_not_awaited()

    async def test_source_checks(self):
        for header in ("forwarded", "x-forwarded-for", "x-real-ip", "via", "x-aistar-execution-key", "origin"):
            self.assertEqual((await self.call("status", headers=[(header, "https://untrusted.example")]))[0], 403)
        self.assertEqual((await self.call("status", headers=[("x-aw-user", "admin"), ("x-aw-user", "viewer")]))[0], 403)
        self.assertEqual((await self.call("status", host="untrusted.example"))[0], 403)
        self.assertEqual((await self.call("status", peer="192.168.1.1"))[0], 403)
        self.open.assert_not_awaited()

    async def test_deployment_pins_private_addresses_and_origin(self):
        os.environ.update(AW_HIL_WORKSTATION_TRUSTED_PROXIES="sim-workstation",
                          AW_HIL_WORKSTATION_ORIGINS="https://operator.lan:4173",
                          AW_HIL_CARLA_GATEWAY_URL="http://host.docker.internal:8001")
        self.lookup.side_effect = lambda name, *_args, **_kw: [(0, 0, 0, "", (
            {"sim-workstation": "172.16.0.2", "host.docker.internal": "192.168.65.1"}[name], 0))]
        args = dict(host="platform-api:8000", peer="172.16.0.2", method="POST", body=b"{}")
        self.assertEqual((await self.call("connect", **args))[0], 403)
        self.assertEqual((await self.call("connect", headers=[("origin", "https://operator.lan:4173")], **args))[0], 200)
        self.assertEqual(self.open.call_args.args, ("192.168.65.1", 8001))
        self.assertIn(b"Host: host.docker.internal:8001", self.wire())

    async def test_no_redirect_untrusted_destination_or_oversized_response(self):
        for value in ("", "http://169.254.169.254", "https://8.8.8.8", "http://127.0.0.1@host",
                      "http://127.0.0.1/path", "file://localhost", "http://localhost/?target=other"):
            os.environ["AW_HIL_CARLA_GATEWAY_URL"] = value
            self.assertEqual((await self.call("status"))[0], 502)
        self.open.assert_not_awaited()
        os.environ["AW_HIL_CARLA_GATEWAY_URL"] = "http://[::1]:8001"
        self.reply(307, b"", b"Location: http://untrusted.example/\r\n")
        self.assertEqual((await self.call("control", method="POST", body=b"{}"))[0], 502)
        self.open.assert_awaited_once()
        self.assertIn(b"Host: [::1]:8001", self.wire())
        self.reply()
        with patch.object(bridge, "_MAX_RESPONSE", 1):
            self.assertEqual((await self.call("status"))[0], 502)

    async def test_timeout_does_not_retry_and_closes_socket(self):
        self.writer.drain.side_effect = TimeoutError
        status, _, data = await self.call("keyboard-control", method="POST", body=b"{}")
        self.assertEqual(status, 504)
        self.assertIn("结果未知", data.decode())
        self.open.assert_awaited_once()
        self.writer.close.assert_called_once()

    async def test_ws_receive_only_and_upstream_disconnect(self):
        self.socket.return_value = remote = _GatewaySocket(['{"type":"state"}', b"binary"], end=True)
        sent = await self.call("/engine-ws", method="WS", headers=[("origin", "http://localhost:5173")])
        self.assertEqual(sent[1]["text"], '{"type":"state"}')
        self.assertEqual(sent[2]["bytes"], b"binary")
        self.assertEqual(sent[-1]["code"], 1000)
        self.assertTrue(remote.closed and remote.subscription_closed)
        self.assertEqual(self.socket.call_args.args, ("ws://127.0.0.1:8001/ws",))
        self.assertIsNone(self.socket.call_args.kwargs["proxy"])

    async def test_ws_control_cannot_bypass_permissions(self):
        for msg in ({"text": '{"type":"control","payload":{}}'}, {"bytes": b"control"},
                    {"text": '{"type":"control","type":"ping"}'}):
            self.socket.return_value = remote = _GatewaySocket()
            sent = await self.call("/engine-ws", method="WS", messages=[
                {"type": "websocket.receive", "text": '{"type": "ping"}'},
                {"type": "websocket.receive", **msg}])
            self.assertEqual(sent[-1]["code"], 1008)
            self.assertEqual(remote.sent, ['{"type":"ping"}'])
            self.assertTrue(remote.closed and remote.subscription_closed)

    async def test_ws_source_and_downstream_disconnect(self):
        for path, headers in (("/engine-ws?path=/engine/execution", []),
                              ("/engine-ws", [("origin", "http://other.example")])):
            sent = await self.call(path, method="WS", headers=headers)
            self.assertEqual(sent, [{"type": "websocket.close", "code": 1008, "reason": ""}])
        self.socket.assert_not_called()
        self.socket.return_value = remote = _GatewaySocket()
        sent = await self.call("/engine-ws", method="WS", messages=[{"type": "websocket.disconnect"}])
        self.assertEqual([event["type"] for event in sent], ["websocket.accept"])
        self.assertTrue(remote.closed and remote.subscription_closed)
