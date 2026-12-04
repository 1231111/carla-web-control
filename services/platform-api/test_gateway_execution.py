"""Actual manager/adapter/native HTTP parser with in-process protocol fixtures.

No socket is bound, no business server starts and no CARLA API is imported.
The fake wire only substitutes asyncio's stream opening, exercising the same
bounded HTTP request bytes/response parser used by the deployed client.
"""
from __future__ import annotations

import asyncio
import copy
import json
import time
import unittest
import uuid
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from app import main
from app.engine_gateway import EngineGatewayClient, EngineGatewayError, GatewayOutcomeUnknown
from test_execution_preflight import ExecutionPreflightTests


class WireWriter:
    def __init__(self, wire, reader):
        self.wire, self.reader, self.transport = wire, reader, self
        self.closed = False
    def write(self, payload):
        header, body = payload.split(b"\r\n\r\n", 1)
        first = header.split(b"\r\n", 1)[0].decode().split(" ")
        method, path = first[0], first[1]
        # Record method/path/payload only, deliberately never execution key.
        data = json.loads(body) if body else None
        self.wire.calls.append((method, path, copy.deepcopy(data)))
        status, response = self.wire.handle(method, path, data)
        if self.wire.lose == path:
            self.wire.lose = None
            return
        raw = json.dumps(response).encode()
        self.reader.feed_data(f"HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n\r\n".encode() + raw)
        self.reader.feed_eof()
    async def drain(self): pass
    def close(self): self.closed = True
    def abort(self): self.closed = True


class Wire:
    def __init__(self, session):
        self.session = session
        self.lease = None
        self.receipts = {}
        self.ledger = {}
        self.calls = []
        self.lose = None
        self.bad_receipt = False
        self.real_frame = session["clock"]["frame"]
        self.real_time = session["clock"]["simulationTime"]
    async def open(self, *args, **kwargs):
        reader = asyncio.StreamReader(limit=kwargs.get("limit", 16384))
        return reader, WireWriter(self, reader)
    def handle(self, method, path, body):
        if path == "/api/engine/session": return 200, copy.deepcopy(self.session)
        base = "/api/engine/execution"
        if path == base + "/status":
            return 200, {"enabled": True, "lease": copy.deepcopy(self.lease), "inFlight": False,
                         "receiptCount": len(self.receipts), "providerCapabilities": {"runLifecycle": True}}
        if path.startswith(base + "/lease-request/"):
            return 200, copy.deepcopy(self.ledger.get(path.rsplit("/", 1)[1]))
        if path.startswith(base + "/receipt/"):
            return 200, copy.deepcopy(self.receipts.get(path.rsplit("/", 1)[1]))
        if path == base + "/lease":
            self.lease = {"leaseId": str(uuid.uuid4()), "fence": 1, "binding": copy.deepcopy(body["binding"]),
                "phase": "LEASED", "remainingMs": 10000, "invalidReason": None, "recoveryRequired": False}
            value = {"requestId": body["requestId"], "status": "succeeded", "lease": copy.deepcopy(self.lease), "code": None}
            self.ledger[body["requestId"]] = value
            return 200, value
        if path == base + "/lease/renew":
            self.lease["remainingMs"] = 10000
            value = {"requestId": body["requestId"], "status": "succeeded", "lease": copy.deepcopy(self.lease), "code": None}
            self.ledger[body["requestId"]] = value
            return 200, value
        if path == base + "/lease/release":
            self.lease = None
            value = {"requestId": body["requestId"], "status": "succeeded", "lease": None, "code": None}
            self.ledger[body["requestId"]] = value
            return 200, value
        if path == base + "/command":
            targets = {"initialize": "READY", "start": "RUNNING", "pause": "PAUSED", "resume": "RUNNING",
                       "stop": "STOPPED", "step": "PAUSED", "advance": "RUNNING"}
            self.lease["phase"] = targets[body["action"]]
            if body["action"] in {"step", "advance"}:
                # Fixture clock is explicitly 0.075; platform must preserve
                # the provider's value instead of adding its legacy DT=.05.
                self.real_frame += 1; self.real_time += .075
            value = {"commandId": body["commandId"], "runRecordId": body["binding"]["runRecordId"],
                "runId": body["binding"]["runId"], "status": "succeeded", "code": None, "replayed": False,
                "result": {"state": self.lease["phase"], "frame": self.real_frame, "simulationTime": self.real_time}}
            self.receipts[body["commandId"]] = copy.deepcopy(value)
            if self.bad_receipt:
                value["runId"] = "wrong-run"
            return 200, value
        return 404, {"detail": "fixture route not found"}


class GatewayExecutionTests(ExecutionPreflightTests):
    # Inherit the established manager/store fixtures, not their test cases.
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.session["capabilities"].update(runLifecycle=True, pause=True, synchronousStep=True)
        self.wire = Wire(self.session)
        self.client = EngineGatewayClient("http://127.0.0.1:1", timeout=.04)
        self.stack.enter_context(patch.object(main, "gateway_client", self.client))
        self.stack.enter_context(patch("asyncio.open_connection", side_effect=self.wire.open))
        self.stack.enter_context(patch.dict("os.environ", {"AW_HIL_ENABLE_GATEWAY_EXECUTION": "1",
            "AW_HIL_CARLA_EXECUTION_KEY": "isolated-fixture-execution-key-0123456789abcdef"}))
        self.forbid_adapter()

    async def candidate(self):
        return await self.manager.create_run(self.cfg)

    async def initialized(self):
        record = await self.candidate()
        await self.manager.gateway_action("initialize", record_id=record["id"])
        return record

    async def test_c_explicit_actual_adapter_lifecycle_preserves_provider_clock_without_demo(self):
        record = await self.candidate()
        self.assertEqual(record["state"], "CREATED")
        self.assertEqual([c[0] for c in self.wire.calls], ["GET"])
        await self.manager.gateway_action("initialize", record_id=record["id"])
        self.assertEqual(record["state"], "READY"); self.assertIsNone(record["runId"])
        pending_id = record["pendingRunId"]
        await self.manager.start_run({})
        self.assertEqual(record["state"], "RUNNING"); self.assertEqual(record["runId"], pending_id)
        running_snapshot = await self.manager.snapshot()
        self.assertEqual(running_snapshot["status"], "running")
        self.assertIn("provider confirmed RUNNING", running_snapshot["reason"])
        self.assertNotIn("blocked", running_snapshot["reason"])
        self.assertNotIn("no execution data", running_snapshot["reason"])
        before = record["gatewayExecution"]["clock"]["simulationTime"]
        await self.manager.gateway_action("advance", {})
        self.assertAlmostEqual(record["gatewayExecution"]["clock"]["simulationTime"] - before, .075)
        await self.manager.pause_run()
        self.assertEqual(record["state"], "PAUSED")
        await self.manager.step_once()
        await self.manager.resume_run()
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(record["gatewayExecution"]["lease"])
        self.assertIsNone(self.manager._loop_task); self.assertIsNone(self.manager._recorder)
        self.assertEqual(self.manager._run_sim_time, 0)
        self.replay.save.assert_not_called(); self.auto_evaluate.assert_not_called()
        actions = [row[2]["action"] for row in self.wire.calls if row[1].endswith("/command")]
        self.assertEqual(actions, ["initialize", "start", "advance", "pause", "step", "resume", "stop"])
        self.assertFalse(record["executionReady"])

    async def test_c_lost_start_response_reconciles_get_only_without_second_post(self):
        record = await self.initialized()
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.assertEqual(record["state"], "READY"); self.assertIsNone(record["runId"])
        self.assertTrue(record["gatewayOutcomeUnknown"])
        unknown_snapshot = await self.manager.snapshot()
        self.assertEqual(unknown_snapshot["status"], "unknown")
        self.assertIn("last provider-confirmed phase is READY", unknown_snapshot["reason"])
        posts = len([c for c in self.wire.calls if c[0] == "POST"])
        with self.assertRaises(HTTPException): await self.manager.start_run({})
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(len([c for c in self.wire.calls if c[0] == "POST"]), posts)

    async def test_c_lost_lease_response_never_reacquires_and_resumes_explicit_initialize(self):
        record = await self.candidate()
        self.wire.lose = "/api/engine/execution/lease"
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "INITIALIZING")
        self.assertIsNone(record["runId"])
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "INITIALIZING")
        await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "READY")
        self.assertEqual(len([c for c in self.wire.calls if c[1] == "/api/engine/execution/lease"]), 1)

    async def test_c_wrong_receipt_is_unknown_and_source_change_blocks_new_write(self):
        record = await self.initialized()
        self.wire.bad_receipt = True
        with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.session["source"]["egoId"] = 999
        count = len([c for c in self.wire.calls if c[0] == "POST"])
        with self.assertRaises(HTTPException): await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(count, len([c for c in self.wire.calls if c[0] == "POST"]))

    async def test_c_missing_algorithm_disabled_flag_and_invalid_routes_send_no_write(self):
        record = await self.candidate()
        record["executionBinding"]["algorithm"] = None
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertFalse(any(row[0] == "POST" for row in self.wire.calls))
        for path in ("/api/connect", "/api/engine/execution/command?target=world", "/api/engine/execution/receipt/not-a-uuid"):
            with self.assertRaises(EngineGatewayError): await self.client.execute_request("POST", path, {})
        with patch.dict("os.environ", {"AW_HIL_ENABLE_GATEWAY_EXECUTION": "0"}):
            with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")

    async def test_c_large_nonfinite_body_and_missing_key_fail_without_execution_request(self):
        for body in ({"data": "x" * 65536}, {"time": float("nan")}):
            with self.assertRaises(EngineGatewayError):
                await self.client.execute_request("POST", "/api/engine/execution/command", body)
        with patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": ""}):
            with self.assertRaises(EngineGatewayError):
                await self.client.execute_request("POST", "/api/engine/execution/command", {})
        self.assertEqual(self.wire.calls, [])


# Reusing setup above without repeating R02a tests under opted-in conditions.
for _name in list(vars(ExecutionPreflightTests)):
    if _name.startswith("test_"):
        setattr(GatewayExecutionTests, _name, None)


if __name__ == "__main__": unittest.main()
