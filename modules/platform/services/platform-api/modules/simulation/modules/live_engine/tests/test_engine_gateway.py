"""R01 contract + bounded TCP/ASGI fixtures; never contacts CARLA or live APIs."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_engine_gateway.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import asyncio
import copy
import json
import socket
import time
import unittest
import uuid
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from app.engine_gateway import (
    EngineGatewayClient, EngineGatewayError, GatewayCaptureRejected, GatewayMapRejected, GatewayOutcomeUnknown,
    MAX_RESPONSE_BYTES, continuous_advance_batch, continuous_step_connection, validate_session,
)
from app.engine_gateway_controller import create_engine_gateway_router


def descriptor():
    return {"schemaVersion": "1.0", "gatewayId": str(uuid.uuid4()), "engine": "carla",
        "connected": True, "observedAt": time.time(),
        "source": {"worldId": "13359419336507122940", "egoId": 34, "cameraId": 42},
        "clock": {"frame": 101, "simulationTime": 5.05, "ageMs": 25.5},
        "sensors": [{"kind": "camera", "sensorId": 42, "parentId": 34,
            "generation": 11, "frame": 101, "ageMs": 26, "status": "live"}],
        "detector": {"model": "YOLOX-S COCO", "modelId": "yolox_s",
            "inputWidth": 640, "inputHeight": 640, "confidenceThreshold": .35,
            "inferenceMs": 280.5, "measuredHz": 3.1},
        "capabilities": {"observe": True, "runLifecycle": False, "synchronousStep": False,
            "pause": False, "rawRecording": False, "algorithmExecution": False},
        "limitations": ["Observation only; no Run lifecycle."]}


class ContractTests(unittest.TestCase):
    def test_precise_world_identity_and_nullable_measurements_are_preserved(self):
        value = descriptor()
        self.assertIs(validate_session(value), value)
        self.assertEqual(value["source"]["worldId"], "13359419336507122940")
        value["connected"] = False
        value["source"] = dict.fromkeys(value["source"])
        value["clock"] = dict.fromkeys(value["clock"])
        value["detector"] = dict.fromkeys(value["detector"])
        value["sensors"][0].update(sensorId=None, parentId=None, generation=None, frame=None, ageMs=None, status="waiting")
        validate_session(value)

    def test_invalid_types_versions_capabilities_and_nonfinite_values_are_rejected(self):
        mutations = [
            ("numeric uint64 world", lambda v: v["source"].update(worldId=13359419336507122940)),
            ("world overflow", lambda v: v["source"].update(worldId="18446744073709551616")),
            ("world leading zero", lambda v: v["source"].update(worldId="01")),
            ("boolean ego", lambda v: v["source"].update(egoId=True)),
            ("unsafe camera", lambda v: v["source"].update(cameraId=2**53)),
            ("boolean sensor", lambda v: v["sensors"][0].update(sensorId=False)),
            ("negative generation", lambda v: v["sensors"][0].update(generation=-1)),
            ("boolean frame", lambda v: v["clock"].update(frame=True)),
            ("nan time", lambda v: v["clock"].update(simulationTime=float("nan"))),
            ("infinite age", lambda v: v["sensors"][0].update(ageMs=float("inf"))),
            ("huge observed time", lambda v: v.update(observedAt=10**500)),
            ("invalid threshold", lambda v: v["detector"].update(confidenceThreshold=1.1)),
            ("boolean detector size", lambda v: v["detector"].update(inputWidth=True)),
            ("wrong version", lambda v: v.update(schemaVersion="2.0")),
            ("non-carla source", lambda v: v.update(engine="demo")),
            ("invalid uuid", lambda v: v.update(gatewayId="cached-instance")),
            ("connected number", lambda v: v.update(connected=1)),
            ("capability coercion", lambda v: v["capabilities"].update(observe=1)),
            ("connected without world", lambda v: v["source"].update(worldId=None)),
            ("connected without ego", lambda v: v["source"].update(egoId=None)),
            ("missing capability", lambda v: v["capabilities"].pop("pause")),
            ("duplicate sensor", lambda v: v["sensors"].append(copy.deepcopy(v["sensors"][0]))),
            ("unexpected field", lambda v: v.update(map="Town10")),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name):
                value = descriptor(); mutate(value)
                with self.assertRaises(EngineGatewayError): validate_session(value)


class ContinuousStepConnectionTests(unittest.IsolatedAsyncioTestCase):
    """A local HTTP peer that leaves sockets open until the client closes."""
    status_path = "/api/engine/execution/status"
    command_path = "/api/engine/execution/command"

    async def asyncSetUp(self):
        self.enterContext(patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": "isolated-step-" + "x" * 32}))
        self.session = descriptor()
        self.binding = {"runRecordId": str(uuid.uuid4()), "runId": str(uuid.uuid4()),
                        "gatewayId": self.session["gatewayId"], "source": self.session["source"].copy()}
        self.mode = "normal"
        self.blocked = asyncio.Event()
        self.requests, self.closed, self.handlers = [], [], set()
        self.client = EngineGatewayClient(await self.peer(), timeout=1)

    async def peer(self):
        server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        return f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"

    async def asyncTearDown(self):
        for task in list(self.handlers):
            task.cancel()
        await asyncio.gather(*self.handlers, return_exceptions=True)

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.handlers.add(task)
        index = len(self.closed)
        self.closed.append(asyncio.Event())
        try:
            while True:
                header = (await reader.readuntil(b"\r\n\r\n")).decode("ascii")
                method, path, _ = header.split("\r\n", 1)[0].split()
                headers = dict(line.split(": ", 1) for line in header.split("\r\n")[1:-2])
                payload = await reader.readexactly(int(headers.get("Content-Length", "0")))
                self.requests.append((index, method, path, headers, payload))
                if self.mode == "drop" and method == "POST":
                    return
                if self.mode == "block" and path == self.status_path:
                    self.blocked.set()
                    await reader.read()
                    return
                body = json.dumps(self.session if path == "/api/engine/session" else {"ok": True}).encode()
                version = "1.0" if self.mode == "legacy" else "1.1"
                connection = "close" if self.mode == "close" else "keep-alive"
                if self.mode == "upgrade":
                    connection += "\r\nUpgrade: fixture"
                if self.mode == "invalid":
                    body = b"broken"
                if self.mode == "chunked":
                    framing = "Transfer-Encoding: chunked"
                    body = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
                else:
                    framing = f"Content-Length: {len(body)}"
                if self.mode == "extra" and method == "POST":
                    body += b"unexpected"
                writer.write((f"HTTP/{version} 200 OK\r\nContent-Type: application/json\r\n"
                              f"Connection: {connection}\r\n{framing}\r\n\r\n").encode() + body)
                await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            self.closed[index].set()
            self.handlers.discard(task)

    async def test_session_status_and_command_reuse_one_socket_then_command_closes(self):
        with continuous_step_connection():
            self.assertEqual((await self.client.observe())["session"], self.session)
            self.assertEqual(await self.client.execute_request("GET", self.status_path), {"ok": True})
            await self.client.execute_request("POST", self.command_path, {"action": "advance"})
            await asyncio.wait_for(self.closed[0].wait(), 1)
        self.assertEqual([row[:3] for row in self.requests], [
            (0, "GET", "/api/engine/session"), (0, "GET", self.status_path), (0, "POST", self.command_path)])
        self.assertNotIn("X-AIStar-Execution-Key", self.requests[0][3])
        self.assertIn("X-AIStar-Execution-Key", self.requests[1][3])
        self.assertEqual(self.requests[2][3]["Connection"], "close")
        self.assertEqual(json.loads(self.requests[2][4]), {"action": "advance"})

    async def test_lost_command_response_is_unknown_and_never_resent(self):
        self.mode = "drop"
        with continuous_step_connection():
            await self.client.observe()
            await self.client.execute_request("GET", self.status_path)
            with self.assertRaises(GatewayOutcomeUnknown):
                await self.client.execute_request("POST", self.command_path, {"action": "advance"})
        self.assertEqual([row[:2] for row in self.requests], [(0, "GET"), (0, "GET"), (0, "POST")])

    async def advance(self):
        with continuous_step_connection(binding=self.binding):
            await self.client.observe()
            await self.client.execute_request("GET", self.status_path)
            await self.client.execute_request("POST", self.command_path,
                {"action": "advance", "commandId": str(uuid.uuid4()), "binding": self.binding})

    async def test_batch_reuses_only_bound_advances_with_fresh_reads_and_authentication(self):
        with continuous_advance_batch(self.binding):
            await self.advance()
            self.assertEqual(len(self.requests), 3)
            # Even an owner-task read between advances must be independent.
            await self.client.execute_request("GET", self.status_path)
            await asyncio.wait_for(self.closed[1].wait(), 1)
            await self.advance()
        await asyncio.wait_for(self.closed[0].wait(), 1)
        self.assertEqual([row[0] for row in self.requests], [0, 0, 0, 1, 0, 0, 0])
        bound = [row for row in self.requests if row[0] == 0]
        self.assertEqual([row[2] for row in bound], ["/api/engine/session", self.status_path, self.command_path] * 2)
        self.assertEqual(["X-AIStar-Execution-Key" in row[3] for row in bound], [False, True, True] * 2)
        self.assertTrue(all(row[3]["Connection"] == "keep-alive" for row in bound))
        self.assertNotEqual(json.loads(bound[2][4])["commandId"], json.loads(bound[5][4])["commandId"])
        with continuous_advance_batch(self.binding):
            await self.advance()
        self.assertEqual([row[0] for row in self.requests[-3:]], [2, 2, 2])

    async def test_batch_does_not_cross_tasks_origins_runs_or_command_types(self):
        with continuous_advance_batch(self.binding):
            await self.advance()
            await asyncio.create_task(self.advance())
            self.assertEqual(self.requests[-1][3]["Connection"], "close")
            self.client.url = await self.peer()
            await self.advance()
            self.assertEqual([row[0] for row in self.requests], [0, 0, 0, 1, 1, 1, 2, 3, 4])
            with continuous_step_connection(binding=self.binding):
                for command in ({"action": "stop", "binding": self.binding},
                                {"action": "advance", "binding": {**self.binding, "runId": str(uuid.uuid4())}}):
                    with self.assertRaises(EngineGatewayError):
                        await self.client.execute_request("POST", self.command_path, command)
            self.binding["source"]["egoId"] += 1
            with self.assertRaises(EngineGatewayError):
                await self.advance()
            self.assertEqual(len(self.requests), 9)
        for closed in self.closed:
            await asyncio.wait_for(closed.wait(), 1)

    async def test_batch_never_reuses_unframed_or_nonpersistent_command_streams(self):
        for mode in ("legacy", "close", "chunked", "upgrade", "extra"):
            with self.subTest(mode=mode), continuous_advance_batch(self.binding):
                self.mode = mode
                await self.advance()
                await asyncio.wait_for(self.closed[-1].wait(), 1)

    async def test_bytes_arriving_between_advances_abort_before_next_request(self):
        open_connection = asyncio.open_connection
        readers = []

        async def capture_reader(*args, **kwargs):
            reader, writer = await open_connection(*args, **kwargs)
            readers.append(reader)
            return reader, writer

        with patch("asyncio.open_connection", side_effect=capture_reader), continuous_advance_batch(self.binding):
            await self.advance()
            readers[0].feed_data(b"HTTP/1.1 200 unsolicited\r\n")
            with self.assertRaisesRegex(EngineGatewayError, "unexpected bytes"):
                await self.advance()
            await asyncio.wait_for(self.closed[0].wait(), 1)
        self.assertEqual(len(self.requests), 3)

    async def test_manager_ends_batch_before_pause_stop_and_first_step_interruption(self):
        from app import main

        manager = main.EngineManager()
        record = manager.run_record = {"id": self.binding["runRecordId"], "runId": self.binding["runId"],
            "executionTarget": "carla-gateway", "state": "RUNNING", "gatewayExecution": {
                "clock": {"frame": 101, "simulationTime": 5.05}, "lease": {"binding": self.binding}}}

        async def perform(record, action, payload=None, *, continuous=False):
            await self.client.observe()
            await self.client.execute_request("GET", self.status_path)
            await self.client.execute_request("POST", self.command_path, {"action": action, "binding": self.binding})
            return {"action": action, "receipt": {"result": {}}}

        async def confirmed(record, result):
            if result["action"] == "advance":
                clock = record["gatewayExecution"]["clock"]
                clock["frame"] += 1
                clock["simulationTime"] += .05
                if clock["frame"] == 103:
                    manager._gateway_loop_requested_action = "pause"

        with patch.dict("os.environ", {"AW_HIL_ENABLE_GATEWAY_EXECUTION": "1"}), \
                patch.object(manager._gateway_adapter(), "perform", side_effect=perform), \
                patch.object(manager, "_gateway_confirmed", side_effect=confirmed):
            manager._start_gateway_loop(record, 3, "algorithmLoop", "isolated fixture")
            await manager._gateway_loop_task
            self.assertEqual(record["algorithmLoop"]["state"], "paused")
            self.assertEqual([row[0] for row in self.requests], [0] * 6 + [1, 2, 3])
            manager._start_gateway_loop(record, 3, "algorithmLoop", "isolated fixture")
            manager._gateway_loop_requested_action = "stop"
            await manager._gateway_loop_task
            self.assertEqual(record["algorithmLoop"]["completedSteps"], 0)
            self.assertEqual([row[0] for row in self.requests[-3:]], [4, 5, 6])
        self.assertEqual([json.loads(row[4])["action"] for row in self.requests if row[1] == "POST"],
                         ["advance", "advance", "pause", "stop"])
        for closed in self.closed:
            await asyncio.wait_for(closed.wait(), 1)

    async def test_second_advance_loss_is_unknown_and_reconciliation_uses_another_socket(self):
        with self.assertRaises(GatewayOutcomeUnknown), continuous_advance_batch(self.binding):
            await self.advance()
            self.mode = "drop"
            await self.advance()
        await asyncio.wait_for(self.closed[0].wait(), 1)
        await self.client.execute_request("GET", "/api/engine/execution/receipt/" + str(uuid.uuid4()))
        self.assertEqual([row[0] for row in self.requests], [0] * 6 + [1])
        self.assertEqual([row[1] for row in self.requests].count("POST"), 2)

    async def test_content_pack_observation_and_receipt_are_fixed_authenticated_gateway_routes(self):
        with patch.dict('os.environ', {'AW_HIL_CARLA_EXECUTION_KEY':'isolated-content-pack-'+'x'*32}):
            observed=await self.client.content_pack_observation()
            command_id=str(uuid.uuid4())
            receipt=await self.client.content_pack_receipt(command_id)
            self.assertEqual({'ok':True},observed)
            self.assertEqual({'ok':True},receipt)
            with self.assertRaises(EngineGatewayError):
                await self.client.content_pack_receipt('not-a-uuid')
            with self.assertRaises(EngineGatewayError):
                await self.client.execute_request('GET','/api/engine/execution/content-packs/receipt/../status')
        self.assertEqual([('POST','/api/engine/execution/content-packs/observe'),
                          ('GET','/api/engine/execution/content-packs/receipt/'+command_id)],
                         [(row[1],row[2]) for row in self.requests])
        self.assertTrue(all(row[3].get('X-AIStar-Execution-Key')=='isolated-content-pack-'+'x'*32
                            for row in self.requests))

    async def test_cancel_between_advances_closes_idle_batch_socket(self):
        async def batch():
            with continuous_advance_batch(self.binding):
                await self.advance()
                self.blocked.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(batch())
        await asyncio.wait_for(self.blocked.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(self.closed[0].wait(), 1)
        self.assertEqual(len(self.requests), 3)

    async def test_scope_cannot_lend_connection_to_child_task_another_client_or_changed_origin(self):
        with continuous_step_connection():
            await self.client.observe()
            await asyncio.create_task(self.client.execute_request("GET", self.status_path))
            await EngineGatewayClient(self.client.url).observe()
            self.client.url = await self.peer()
            await self.client.observe()
        self.assertEqual(len({row[0] for row in self.requests}), 4)
        for closed in self.closed:
            await asyncio.wait_for(closed.wait(), 1)
        await self.client.observe()
        self.assertEqual(self.requests[-1][3]["Connection"], "close")
        await asyncio.wait_for(self.closed[-1].wait(), 1)

    async def test_only_valid_fixed_length_http11_responses_are_kept(self):
        for mode in ("legacy", "close", "chunked", "upgrade", "invalid"):
            with self.subTest(mode=mode), continuous_step_connection():
                self.mode = mode
                if mode == "invalid":
                    with self.assertRaises(EngineGatewayError):
                        await self.client.observe()
                else:
                    await self.client.observe()
                await asyncio.wait_for(self.closed[-1].wait(), 1)

    async def test_only_numeric_loopback_origins_can_enable_reuse(self):
        port = int(self.client.url.rsplit(":", 1)[1])
        for host in ("localhost", "192.0.2.1"):
            self.client.url = f"http://{host}:{port}"
            with self.subTest(host=host), continuous_step_connection(), \
                    patch.object(self.client, "_addresses", return_value=[("127.0.0.1", port)]):
                await self.client.observe()
                await asyncio.wait_for(self.closed[-1].wait(), 1)
                self.assertEqual(self.requests[-1][3]["Connection"], "close")

    async def test_cancel_in_flight_status_closes_reused_socket_and_releases_client(self):
        self.mode = "block"

        async def step():
            with continuous_step_connection():
                await self.client.observe()
                await self.client.execute_request("GET", self.status_path)

        task = asyncio.create_task(step())
        await asyncio.wait_for(self.blocked.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(self.closed[0].wait(), 1)
        self.assertEqual([row[0] for row in self.requests], [0, 0])
        self.assertEqual((await self.client.observe())["session"], self.session)


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.mode = "good"
        self.value = descriptor()
        self.received_map_payloads = []
        self.accepted = asyncio.Event()
        self.gate = asyncio.Event()
        self.handlers = set()
        self.disconnected = asyncio.Event()
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.client = EngineGatewayClient(f"http://127.0.0.1:{self.port}", timeout=.2)

    async def asyncTearDown(self):
        self.gate.set()
        self.server.close(); await self.server.wait_closed()
        for task in list(self.handlers): task.cancel()
        if self.handlers: await asyncio.gather(*self.handlers, return_exceptions=True)

    async def handle(self, reader, writer):
        task = asyncio.current_task(); self.handlers.add(task)
        try:
            header = (await reader.readuntil(b"\r\n\r\n")).decode()
            self.requests.append(header)
            self.accepted.set()
            mode = self.mode
            if header.startswith("POST /api/engine/execution/maps/opendrive/"):
                length = next(int(line.split(":", 1)[1]) for line in header.splitlines() if line.startswith("Content-Length:"))
                self.received_map_payloads.append(await reader.readexactly(length))
            if mode == "blocked":
                await self.gate.wait()
            if mode == "disconnect":
                await reader.read(); self.disconnected.set(); return
            if mode == "404":
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
            elif mode == "redirect":
                writer.write(b"HTTP/1.1 302 Found\r\nLocation: /api/connect\r\nContent-Length: 0\r\n\r\n")
            elif mode in {"map_rejected", "map_ambiguous_rejection"}:
                value = {"status": "rejected", "code": "source_changed"}
                if mode == "map_ambiguous_rejection":
                    value["world"] = {"worldId": "123"}
                body = json.dumps(value).encode()
                writer.write(f"HTTP/1.1 409 Conflict\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            elif mode == "ambiguous_capacity":
                body = b'{"status":"rejected","code":"command_capacity","extra":true}'
                writer.write(f"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            elif mode in {"capture_rejected", "capture_ambiguous_rejection"}:
                value = {"status": "rejected", "code": "native_capture_timeout"}
                if mode == "capture_ambiguous_rejection":
                    value["snapshot"] = {"map": "old"}
                body = json.dumps(value).encode()
                writer.write(f"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            elif mode == "oversize":
                writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {MAX_RESPONSE_BYTES + 1}\r\n\r\n".encode())
            elif mode == "headers":
                writer.write(b"HTTP/1.1 200 OK\r\nX-Huge: " + b"x" * 17000 + b"\r\n\r\n")
            elif mode == "slow_chunk":
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n")
                await writer.drain()
                for _ in range(100):
                    writer.write(b"1\r\n \r\n"); await writer.drain(); await asyncio.sleep(.025)
            else:
                body = json.dumps(self.value).encode()
                if mode == "nan": body = body.replace(b"280.5", b"NaN")
                if mode == "duplicate": body = body.replace(b'"connected": true', b'"connected": false, "connected": true')
                if mode == "broken": body = b"not JSON"
                if mode == "chunked":
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n")
                    writer.write(f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n")
                elif mode == "oversize_close":
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n" + b"x" * (MAX_RESPONSE_BYTES + 1))
                elif mode == "oversize_chunk":
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n50000\r\n")
                else:
                    writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            try: await writer.wait_closed()
            except OSError: pass
            self.handlers.discard(task)

    async def test_real_tcp_get_preserves_contract_and_never_claims_execution(self):
        result = await self.client.observe()
        self.assertEqual(result["session"], self.value)
        self.assertEqual(result["status"], "available")
        self.assertIs(result["executionReady"], False)
        self.assertGreater(result["checkedAt"], 0)
        self.assertGreaterEqual(result["roundTripMs"], 0)
        self.assertEqual(len(self.requests), 1)
        self.assertTrue(self.requests[0].startswith("GET /api/engine/session HTTP/1.1\r\n"))
        self.mode = "chunked"
        self.assertEqual((await self.client.observe())["session"], self.value)
        # Independently upgraded gateways may truthfully advertise new
        # capabilities. Observation still never implies platform execution.
        self.value["capabilities"].update(runLifecycle=True, algorithmExecution=True)
        updated = await self.client.observe()
        self.assertTrue(updated["session"]["capabilities"]["runLifecycle"])
        self.assertIs(updated["executionReady"], False)

    async def test_native_map_transport_streams_large_exact_bytes_with_scoped_authentication(self):
        sha256, request_id = "e" * 64, str(uuid.uuid4())
        expected = {"gatewayId": self.value["gatewayId"], "source": self.value["source"], "sensors": []}
        self.value = {"status": "pending", "requestId": request_id, "sha256": sha256}
        raw = b"<OpenDRIVE><!--" + b"x" * 128_000 + b"--></OpenDRIVE>"
        key = "isolated-fixture-execution-key-0123456789abcdef"
        with patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": key}):
            self.assertEqual(await self.client.opendrive_request("POST", sha256, request_id, body=raw,
                expected_gateway=expected), self.value)
            self.assertEqual(await self.client.opendrive_request("GET", sha256, request_id), self.value)
        self.assertEqual(self.received_map_payloads, [raw])
        target = f"/api/engine/execution/maps/opendrive/{sha256}/{request_id}"
        self.assertTrue(self.requests[0].startswith(f"POST {target} HTTP/1.1\r\n"))
        self.assertTrue(self.requests[1].startswith(f"GET {target} HTTP/1.1\r\n"))
        self.assertIn("Content-Type: application/xml", self.requests[0])
        self.assertIn(f"X-AIStar-Execution-Key: {key}", self.requests[0])
        self.assertIn(f"X-AIStar-Execution-Key: {key}", self.requests[1])
        self.assertNotIn("Expected-Gateway", self.requests[1])

    async def test_native_map_transport_distinguishes_known_rejection_and_uncertain_write(self):
        key = "isolated-fixture-execution-key-0123456789abcdef"
        sha256, request_id = "e" * 64, str(uuid.uuid4())
        with patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": key}):
            for mode, exception in (("map_rejected", GatewayMapRejected),
                                    ("map_ambiguous_rejection", GatewayOutcomeUnknown), ("broken", GatewayOutcomeUnknown)):
                self.mode = mode
                with self.assertRaises(exception):
                    await self.client.opendrive_request("POST", sha256, request_id, body=b"<OpenDRIVE/>", expected_gateway={})
            for host in ("http://example.test:8001", "http://192.168.1.2:8001"):
                with self.assertRaisesRegex(EngineGatewayError, "gateway_configuration"):
                    await EngineGatewayClient(host).opendrive_request("GET", sha256, request_id)
        self.assertEqual(len(self.requests), 3)

    async def test_capture_reports_only_verified_rejections_and_leaves_write_semantics_intact(self):
        key = "isolated-fixture-execution-key-0123456789abcdef"
        capture = "/api/engine/execution/capture"
        with patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": key}):
            self.mode = "capture_rejected"
            with self.assertRaises(GatewayCaptureRejected) as rejected:
                await self.client.execute_request("POST", capture, {})
            self.assertEqual((rejected.exception.status, rejected.exception.reason), (503, "native_capture_timeout"))
            with self.assertRaises(GatewayOutcomeUnknown):
                await self.client.execute_request("POST", "/api/engine/execution/command", {})
            self.mode = "ambiguous_capacity"
            with self.assertRaises(GatewayOutcomeUnknown):
                await self.client.execute_request("POST", "/api/engine/execution/command", {})
            self.mode = "capture_ambiguous_rejection"
            with self.assertRaises(GatewayOutcomeUnknown):
                await self.client.execute_request("POST", capture, {})
        self.assertEqual(len(self.requests), 4)

    async def test_busy_has_no_queue_and_timeout_recovers_without_old_cache(self):
        self.mode = "blocked"
        pending = asyncio.create_task(self.client.observe())
        await self.accepted.wait()
        for _ in range(20):
            with self.assertRaisesRegex(EngineGatewayError, "gateway_busy"):
                await self.client.observe()
        with self.assertRaisesRegex(EngineGatewayError, "gateway_timeout"):
            await pending
        self.assertEqual(len(self.requests), 1)
        self.gate.set(); self.mode = "good"
        self.value["clock"]["frame"] = 999
        self.assertEqual((await self.client.observe())["session"]["clock"]["frame"], 999)
        self.mode = "404"
        with self.assertRaisesRegex(EngineGatewayError, "gateway_unsupported_contract"):
            await self.client.observe()
        self.assertEqual(len(self.requests), 3)  # no legacy/fallback retries

    async def test_total_deadline_covers_slow_chunks_and_event_loop_keeps_running(self):
        self.mode = "slow_chunk"
        ticks = 0
        async def heartbeat():
            nonlocal ticks
            for _ in range(15): ticks += 1; await asyncio.sleep(.01)
        began = time.monotonic()
        observation = asyncio.create_task(self.client.observe())
        await heartbeat()
        with self.assertRaisesRegex(EngineGatewayError, "gateway_timeout"): await observation
        self.assertEqual(ticks, 15)
        self.assertLess(time.monotonic() - began, .6)

    async def test_cancellation_closes_socket_releases_slot_and_returns_no_result(self):
        self.mode = "disconnect"
        pending = asyncio.create_task(self.client.observe())
        await self.accepted.wait(); pending.cancel()
        with self.assertRaises(asyncio.CancelledError): await pending
        await asyncio.wait_for(self.disconnected.wait(), .3)
        self.mode = "good"
        self.assertEqual((await self.client.observe())["session"], self.value)

    async def test_pending_dns_keeps_slot_after_timeout_instead_of_stacking_resolvers(self):
        self.client.url = f"http://fixture.invalid:{self.port}"
        dns = asyncio.get_running_loop().create_future()
        async def resolve(*args, **kwargs): return await dns
        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo", side_effect=resolve) as resolver:
            with self.assertRaisesRegex(EngineGatewayError, "gateway_timeout"): await self.client.observe()
            for _ in range(5):
                with self.assertRaisesRegex(EngineGatewayError, "gateway_busy"): await self.client.observe()
            self.assertEqual(resolver.call_count, 1)
            dns.set_result([(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", self.port))])
            await self.client._resolver
        self.client.url = f"http://127.0.0.1:{self.port}"
        self.assertEqual((await self.client.observe())["session"], self.value)

    async def test_bad_http_json_and_size_fail_without_fallback_or_cached_success(self):
        await self.client.observe()
        for mode, reason in [("404", "unsupported_contract"), ("redirect", "http_error"),
                ("oversize", "invalid_response"), ("headers", "unreachable"),
                ("nan", "invalid_response"), ("duplicate", "invalid_response"),
                ("broken", "invalid_response"), ("oversize_close", "invalid_response"),
                ("oversize_chunk", "invalid_response")]:
            with self.subTest(mode=mode):
                self.mode = mode
                with self.assertRaisesRegex(EngineGatewayError, reason): await self.client.observe()
        self.assertEqual(len(self.requests), 10)

    async def test_unreachable_and_invalid_configuration_fail_without_requests(self):
        bad = ["http://user:pass@127.0.0.1", "http://127.0.0.1?connect=1",
            "http://127.0.0.1?", "http://127.0.0.1/#", "file:///tmp/session",
            "http://127.0.0.1/api/connect", "http://127.0.0.1:0", "http://127.0.0.1\r\nX:yes"]
        for url in bad:
            with self.subTest(url=url), self.assertRaisesRegex(EngineGatewayError, "gateway_configuration"):
                await EngineGatewayClient(url).observe()
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0)); port = closed.getsockname()[1]
        with self.assertRaisesRegex(EngineGatewayError, "gateway_(unreachable|timeout)"):
            await EngineGatewayClient(f"http://127.0.0.1:{port}", timeout=.1).observe()
        self.assertEqual(self.requests, [])

    async def test_asgi_route_envelope_503_recovery_and_main_wiring(self):
        app = FastAPI()
        app.include_router(create_engine_gateway_router(lambda data: {
            "code": 0, "message": "success", "data": data, "traceId": "fixture"}, client=self.client))
        @app.exception_handler(HTTPException)
        async def errors(request, exc):
            return JSONResponse(status_code=exc.status_code, content={"code": exc.status_code,
                "message": exc.detail, "data": {}, "traceId": "fixture"})
        async def call():
            sent = []
            async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
            async def send(value): sent.append(value)
            await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                "method": "GET", "scheme": "http", "path": "/api/v1/engine/gateway",
                "raw_path": b"/api/v1/engine/gateway", "query_string": b"", "headers": [],
                "client": ("127.0.0.1", 1), "server": ("fixture", 80)}, receive, send)
            return sent[0]["status"], json.loads(b"".join(v.get("body", b"") for v in sent[1:]))
        status, value = await call()
        self.assertEqual(status, 200); self.assertEqual(value["code"], 0)
        self.assertFalse(value["data"]["executionReady"])
        self.mode = "404"
        status, value = await call()
        self.assertEqual(status, 503); self.assertEqual(value["code"], 503)
        self.assertIn("gateway_unsupported_contract", value["message"])
        self.assertEqual(value["data"], {})
        self.mode = "good"
        self.assertEqual((await call())[0], 200)
        from app.main import app as business_app
        route = business_app.openapi()["paths"]["/api/v1/engine/gateway"]
        self.assertEqual(set(route), {"get"})


if __name__ == "__main__":
    unittest.main()
