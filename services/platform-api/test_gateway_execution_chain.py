"""R02c actual ASGI controller/service/kernel + native client + Run manager.

All engine writes terminate in an explicitly isolated provider fixture. No
service is listening and no production bootstrap or CARLA module is imported.
"""
from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
import sys
from unittest.mock import patch

from fastapi import FastAPI, HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.application.runtime.execution_service import ExecutionService
from backend.application.runtime.mutation_gate import MutationGate, MutationDenied
from backend.interfaces.http.engine_execution_controller import create_engine_execution_router
from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from backend.test_carla_runtime_provider import World, Ego

from app import main
from test_gateway_execution import GatewayExecutionTests


class AsgiWire:
    def __init__(self, application):
        self.application = application
        self.calls = []
        self.lose = None
    async def open(self, *args, **kwargs):
        reader = asyncio.StreamReader(limit=kwargs.get("limit", 16384))
        return reader, AsgiWriter(self, reader)
    async def dispatch(self, payload, reader):
        raw_header, body = payload.split(b"\r\n\r\n", 1)
        lines = raw_header.split(b"\r\n")
        method, path, _ = lines[0].decode().split(" ")
        headers = [(key.strip().lower(), value.strip()) for key, value in (line.split(b":", 1) for line in lines[1:])]
        self.calls.append((method, path, json.loads(body) if body else None))
        sent, received = [], False
        async def receive():
            nonlocal received
            if received: return {"type": "http.disconnect"}
            received = True
            return {"type": "http.request", "body": body, "more_body": False}
        async def send(value): sent.append(value)
        await self.application({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
            "headers": headers, "client": ("isolated-fixture", 1), "server": ("fixture", 80)}, receive, send)
        if self.lose == path:
            self.lose = None
            return
        response = b"".join(row.get("body", b"") for row in sent[1:])
        status = sent[0]["status"]
        reader.feed_data(f"HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\nContent-Length: {len(response)}\r\n\r\n".encode() + response)
        reader.feed_eof()


class AsgiWriter:
    def __init__(self, wire, reader):
        self.wire, self.reader, self.transport = wire, reader, self
        self.task = None
    def write(self, value): self.task = asyncio.create_task(self.wire.dispatch(value, self.reader))
    async def drain(self): await self.task
    def close(self): pass
    def abort(self): pass


class ActualGatewayChainTests(GatewayExecutionTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        gate = MutationGate(lambda: self.session["source"])
        parent = self
        class IsolatedProvider:
            def capabilities(self): return {"runLifecycle": True, "pause": True, "synchronousStep": True}
            def execute(self, *, binding, action, payload, guard):
                with gate.execution(parent.service.read_ticket()):
                    guard()
                    parent.provider_calls.append(action)
                    if action in {"step", "advance"}:
                        parent.session["clock"]["frame"] += 1
                        parent.session["clock"]["simulationTime"] += .075
                    states = {"initialize": "READY", "start": "RUNNING", "pause": "PAUSED", "resume": "RUNNING",
                              "step": "PAUSED", "advance": "RUNNING", "stop": "STOPPED"}
                    return {"state": states[action], "frame": parent.session["clock"]["frame"],
                            "simulationTime": parent.session["clock"]["simulationTime"]}
        self.provider_calls = []
        self.service = ExecutionService(lambda: copy.deepcopy(self.session), IsolatedProvider(), gate, enabled=True)
        self.gate = gate
        application = FastAPI()
        @application.get("/api/engine/session")
        async def session(): return copy.deepcopy(self.session)
        self.key = "isolated-fixture-execution-key-0123456789abcdef"
        application.include_router(create_engine_execution_router(self.service, execution_key=self.key, enabled=True))
        self.wire = AsgiWire(application)
        self.stack.enter_context(patch("asyncio.open_connection", side_effect=self.wire.open))
        self.stack.enter_context(patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": self.key}))
        self.client.timeout = 1.0

    async def test_chain_actual_controller_kernel_manager_confirm_and_release(self):
        record = await self.initialized()
        self.assertEqual(record["state"], "READY")
        self.assertEqual(self.service.kernel.snapshot()["lease"]["phase"], "READY")
        with self.assertRaises(MutationDenied):
            with self.gate.legacy(): pass
        await self.manager.start_run({})
        await self.manager.gateway_action("advance", {"control": {"throttle": .1, "steer": -.1, "brake": 0}})
        await self.manager.pause_run()
        await self.manager.step_once()
        await self.manager.resume_run()
        self.session["clock"]["ageMs"] = 9000  # stale telemetry still permits identity-bound stop
        await self.manager.stop_run()
        self.session["clock"]["ageMs"] = 0
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "pause", "step", "resume", "stop"])
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        with self.gate.legacy(): pass
        self.assertEqual(record["state"], "STOPPED")
        self.assertAlmostEqual(record["gatewayExecution"]["clock"]["simulationTime"], 5.2)
        self.assertIsNone(self.manager._loop_task)
        self.assertFalse(record["executionReady"])

    async def test_chain_response_loss_get_receipt_never_reexecutes_provider(self):
        record = await self.initialized()
        self.client.timeout = .05
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.client.timeout = 1.0
        self.assertEqual(self.provider_calls.count("start"), 1)
        self.assertEqual(record["state"], "READY")
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("start"), 1)

    async def test_chain_lease_loss_reconciles_actual_admission_ledger(self):
        record = await self.candidate()
        self.client.timeout = .05
        self.wire.lose = "/api/engine/execution/lease"
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.client.timeout = 1.0
        self.assertIsNotNone(self.service.kernel.snapshot()["lease"])
        await self.manager.reconcile_gateway(record["id"])
        await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "READY")
        self.assertEqual(self.provider_calls, ["initialize"])
        self.assertEqual(len([row for row in self.wire.calls if row[1] == "/api/engine/execution/lease"]), 1)

    async def test_chain_known_admission_rejection_is_not_unknown_and_calls_no_provider(self):
        record = await self.candidate()
        self.gate._persistent = lambda: True  # isolated legacy-control fixture
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "FAILED")
        self.assertIsNone(record["gatewayExecution"]["pending"])
        self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        self.assertEqual(self.provider_calls, [])

    async def test_chain_status_loss_after_successful_write_retains_command_for_get_reconciliation(self):
        record = await self.initialized()
        original = self.client.execute_request
        committed = False
        async def transport(method, path, payload=None):
            nonlocal committed
            if method == "GET" and path.endswith("/status") and committed:
                committed = False
                from app.engine_gateway import EngineGatewayError
                raise EngineGatewayError("gateway_unreachable", "isolated status read failure")
            result = await original(method, path, payload)
            if method == "POST" and path.endswith("/command"):
                committed = True
            return result
        with patch.object(self.client, "execute_request", side_effect=transport):
            with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(record["gatewayExecution"]["pending"]["kind"], "command")
        self.assertEqual(self.provider_calls.count("start"), 1)
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("start"), 1)

    async def test_chain_invalid_control_is_rejected_before_any_execution_post(self):
        record = await self.initialized()
        await self.manager.start_run({})
        posts = len([row for row in self.wire.calls if row[0] == "POST"])
        for payload in ({"control": {"throttle": .2}}, {"tick": True},
                {"control": {"throttle": .2, "steer": float("nan"), "brake": 0}},
                {"control": {"throttle": True, "steer": 0, "brake": 0}}):
            with self.assertRaises(HTTPException): await self.manager.gateway_action("advance", payload)
        self.assertEqual(posts, len([row for row in self.wire.calls if row[0] == "POST"]))
        self.assertEqual(self.provider_calls, ["initialize", "start"])

    async def test_chain_native_provider_default_collector_rejects_unproven_scene_before_writes(self):
        # Use the actual production provider and its actual default collector;
        # deliberately do not inject a matching fictional preparation profile.
        world, ego = World(), Ego()
        self.session["source"].update(worldId=str(world.id), egoId=ego.id, cameraId=None)
        self.session["sensors"] = []
        self.session["clock"].update(frame=world.frame, simulationTime=world.sim, ageMs=0)
        gate = MutationGate(lambda: {key: copy.deepcopy(self.session[key]) for key in ("gatewayId", "source", "sensors")})
        service = None
        provider = CarlaRuntimeProvider(lambda: {"world": world, "ego": ego, "sensors": {}},
            lambda: copy.deepcopy(self.session), gate, lambda: service.read_ticket(),
            control_factory=lambda **values: values)
        service = ExecutionService(lambda: copy.deepcopy(self.session), provider, gate, enabled=True)
        application = FastAPI()
        @application.get("/api/engine/session")
        async def read_session(): return copy.deepcopy(self.session)
        application.include_router(create_engine_execution_router(service, execution_key=self.key, enabled=True))
        native_wire = AsgiWire(application)
        with patch("asyncio.open_connection", side_effect=native_wire.open):
            record = await self.candidate()
            with self.assertRaises(HTTPException) as error:
                await self.manager.gateway_action("initialize")
        self.assertIn("scene_preparation_failed", str(error.exception.detail))
        self.assertEqual(record["state"], "FAILED")
        self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertEqual(service.kernel.snapshot()["lease"]["phase"], "LEASED")
        self.assertEqual(world.applied, [])
        self.assertEqual(world.ticks, 0)
        self.assertEqual(ego.controls, [])
        self.assertFalse(provider.has_active_settings)
        self.assertIsNone(record["runId"])

    async def test_chain_frozen_frame_age_does_not_block_initialized_external_step_or_release(self):
        record = await self.initialized()
        self.session["clock"]["ageMs"] = 9000
        await self.manager.start_run({})
        await self.manager.pause_run()
        await self.manager.step_once()
        await self.manager.resume_run()
        await self.manager.gateway_action("advance", {})
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        lease_posts = [body for method, path, body in self.wire.calls if method == "POST" and path.endswith(("/lease", "/lease/renew"))]
        self.assertTrue(lease_posts)
        self.assertTrue(all(body["ttl"] == 30.0 for body in lease_posts))
        self.assertEqual(self.provider_calls, ["initialize", "start", "pause", "step", "resume", "advance", "stop"])

    async def test_chain_lost_stop_response_reconciles_and_releases_with_frozen_clock(self):
        record = await self.initialized()
        await self.manager.start_run({})
        self.session["clock"]["ageMs"] = 9000
        self.client.timeout = .05
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.stop_run()
        self.client.timeout = 1.0
        posts = len([row for row in self.wire.calls if row[0] == "POST"])
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(self.provider_calls.count("stop"), 1)
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(posts, len([row for row in self.wire.calls if row[0] == "POST"]))
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(record["gatewayExecution"]["lease"])

    async def test_chain_new_initialize_still_rejects_stale_clock_before_acquiring(self):
        record = await self.candidate()
        self.session["clock"]["ageMs"] = 9000
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "CREATED")
        self.assertFalse(any(method == "POST" for method, _, _ in self.wire.calls))

    async def test_chain_full_admission_ledger_does_not_block_reserved_stop_and_release(self):
        self.service._capacity = 3  # acquire + one renewal fill normal slots
        record = await self.initialized()
        await self.manager.start_run({})
        self.assertEqual(self.service.status()["requestCount"], 2)
        renewals = len([row for row in self.wire.calls if row[1].endswith("/lease/renew")])
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])
        self.assertEqual(renewals, len([row for row in self.wire.calls if row[1].endswith("/lease/renew")]))
        self.assertFalse(record["gatewayOutcomeUnknown"])
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.service.status()["requestCount"], 3)
        self.assertIsNone(self.service.kernel.snapshot()["lease"])


for _name in list(vars(GatewayExecutionTests)):
    if _name.startswith("test_"):
        setattr(ActualGatewayChainTests, _name, None)
