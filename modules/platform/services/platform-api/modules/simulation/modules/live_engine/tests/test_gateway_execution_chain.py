"""R02c actual ASGI controller/service/kernel + native client + Run manager.

All engine writes terminate in an explicitly isolated provider fixture. No
service is listening and no production bootstrap or CARLA module is imported.
"""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_gateway_execution_chain.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))



import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
import asyncio
import copy
import json
import os
from pathlib import Path
import sys
import unittest
from threading import Event
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

sys.path.insert(0, str(_REPOSITORY_ROOT))
from application.runtime.execution_service import ExecutionService
from application.runtime.execution_kernel import ExecutionNotApplied
from application.runtime.mutation_gate import MutationGate, MutationDenied
from interfaces.http.engine_execution_controller import create_engine_execution_router
from application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from loop_timing import meets_realtime_20hz
from test_carla_runtime_provider import World, Ego

from app import main
from app import carla_run_archive
from app.carla_raw_sensors import RAW_SENSOR_SCHEMA
from app.sensor_rest_contract import SENSOR_REST_RUNTIME, sensor_rest_contract
from test_carla_run_archive import collision_event, collision_summary, sensor_step_receipt
from test_gateway_execution import GatewayExecutionTests


class AsgiWire:
    def __init__(self, application):
        self.application = application
        self.calls = []
        self.lose = None
        self.persistent = False
        self.block_command_response = False
        self.writers = []
    async def open(self, *args, **kwargs):
        reader = asyncio.StreamReader(limit=kwargs.get("limit", 16384))
        writer = AsgiWriter(self, reader)
        self.writers.append(writer)
        return reader, writer
    async def dispatch(self, payload, reader):
        raw_header, body = payload.split(b"\r\n\r\n", 1)
        lines = raw_header.split(b"\r\n")
        method, path, _ = lines[0].decode().split(" ")
        lose_response = self.lose == path
        if lose_response:
            self.lose = None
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
        if self.block_command_response and path == "/api/engine/execution/command":
            self.block_command_response = False
            await asyncio.Event().wait()  # the client's actual deadline must cancel this drain
        if lose_response:
            # Simulate a disconnect after the provider has handled the request.
            reader.feed_eof()
            return
        response = b"".join(row.get("body", b"") for row in sent[1:])
        status = sent[0]["status"]
        reader.feed_data(f"HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\nContent-Length: {len(response)}\r\n\r\n".encode() + response)
        if not self.persistent or b"Connection: keep-alive" not in raw_header:
            reader.feed_eof()


class AsgiWriter:
    def __init__(self, wire, reader):
        self.wire, self.reader, self.transport = wire, reader, self
        self.task = None
        self.closed = False
    def write(self, value): self.task = asyncio.create_task(self.wire.dispatch(value, self.reader))
    async def drain(self): await self.task
    def is_closing(self): return self.closed
    def close(self): self.closed = True
    def abort(self): self.closed = True


def dynamics_receipt(row, baseline, params, phase, last_frame, last_sim):
    """Synthetic isolated-provider receipt matching the frozen profile."""
    target_mass = params.get("massKg", baseline)
    readback_mass = target_mass if phase == "applied" else baseline
    before = {k: (baseline if k == "massKg" else v) for k, v in params.items()}
    readback = params if phase == "applied" else before
    names = []
    for key, value in params.items():
        if key == "wheels":
            names += [f"wheels.{w['position']}.{f}" for w in value for f in w if f != "position"]
        else:
            names.append(key)
    profile = row["value"]["nativePhysics"]
    return {"resourceId": row["id"], "resourceVersion": row["version"],
            "resourceSha256": row["sha256"], "blueprintId": profile["blueprintId"],
            "state": phase, "beforeMassKg": baseline, "targetMassKg": target_mass,
            "readbackMassKg": readback_mass, "driftDetected": False,
            "preparationFrames": [
                {"frame": last_frame - 1, "simulationTime": last_sim - .05,
                 "readbackMassKg": readback_mass},
                {"frame": last_frame, "simulationTime": last_sim,
                 "readbackMassKg": readback_mass}],
            "dynamicsSchemaVersion": profile["schemaVersion"],
            "targetCarlaVersion": profile.get("targetCarlaVersion"),
            "carlaServerVersion": "1.0", "paramsApplied": names,
            "beforeParams": copy.deepcopy(before), "readbackParams": copy.deepcopy(readback)}


class ActualGatewayChainTests(GatewayExecutionTests):
    def test_recovery_checkpoint_atomically_replaces_while_previous_reader_is_open(self):
        from app import gateway_recovery
        state = {"pending": {"requestId": "first"}}
        row = {"gatewayExecution": state}
        gateway_recovery.checkpoint(self.replay, row)
        path = gateway_recovery._path(self.replay)
        with open(path, "rb", opener=gateway_recovery._checkpoint_fd) as reader:
            previous = path.read_bytes()
            state["pending"]["requestId"] = "next"
            gateway_recovery.checkpoint(self.replay, row)
            current = gateway_recovery.load(self.replay)
            self.assertEqual("next", current["gatewayExecution"]["pending"]["requestId"])
            self.assertEqual(reader.read(), previous)
        self.assertEqual(list(path.parent.iterdir()), [path])

    @unittest.skipUnless(os.name == "nt", "Windows exclusive delete sharing")
    def test_exclusive_windows_reader_blocks_publication_and_preserves_prior_proof(self):
        from app import gateway_recovery
        row = {"gatewayExecution": {"pending": {"requestId": "before"}}}
        gateway_recovery.checkpoint(self.replay, row)
        path = gateway_recovery._path(self.replay)
        with path.open("rb") as reader:
            before = reader.read()
            row["gatewayExecution"]["pending"]["requestId"] = "after"
            with self.assertRaises(PermissionError):
                gateway_recovery.checkpoint(self.replay, row)
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(gateway_recovery.load(self.replay)["gatewayExecution"]["pending"]["requestId"], "before")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        gate = MutationGate(lambda: self.session["source"])
        parent = self
        class IsolatedProvider:
            def capabilities(self):
                return {"runLifecycle": True, "pause": True, "synchronousStep": True,
                        "sensorRestAlgorithm": parent.sensor_capability}
            def execute(self, *, binding, action, payload, guard):
                with gate.execution(parent.service.read_ticket()):
                    guard()
                    parent.provider_calls.append(action)
                    if action == parent.provider_rejection:
                        raise ExecutionNotApplied(parent.provider_rejection_code, "isolated known rejection")
                    if action == "start":
                        parent.start_frame = parent.session["clock"]["frame"]
                    if action in {"step", "advance"}:
                        parent.session["clock"]["frame"] += 1
                        parent.session["clock"]["simulationTime"] += .05 if parent.sensor_evidence else .075
                    states = {"initialize": "READY", "start": "RUNNING", "pause": "PAUSED", "resume": "RUNNING",
                              "step": "PAUSED", "advance": "RUNNING", "stop": "STOPPED"}
                    result = {"state": states[action], "frame": parent.session["clock"]["frame"],
                              "simulationTime": parent.session["clock"]["simulationTime"]}
                    if action == "initialize" and isinstance(payload, dict) and payload.get("dynamicsResource"):
                        row = payload["dynamicsResource"]
                        profile = row["value"]["nativePhysics"]
                        params = profile.get("params") or {"massKg": profile["massKg"]}
                        baseline = payload["snapshot"]["ego"]["physics"]["massKg"]
                        parent._dynamics_fixture = (row, baseline, params)
                        frame, sim = result["frame"], result["simulationTime"]
                        result["frame"], result["simulationTime"] = frame + 2, sim + .1
                        parent.session["clock"].update(frame=frame + 2, simulationTime=sim + .1)
                        result["dynamicsReceipt"] = dynamics_receipt(
                            row, baseline, params, "applied", frame + 2, sim + .1)
                    if action == "stop" and getattr(parent, "_dynamics_fixture", None):
                        row, baseline, params = parent._dynamics_fixture
                        result["dynamicsReceipt"] = dynamics_receipt(
                            row, baseline, params, "restored",
                            result["frame"] + 2, result["simulationTime"] + .1)
                        parent._dynamics_fixture = None
                    if action == "start" and parent.collision_fixture:
                        result["collisionSensorId"] = 45
                    if action in {"step", "advance"} and parent.sensor_evidence:
                        state = parent.sensor_evidence.pop(0)
                        evidence = sensor_step_receipt(parent.manager.run_record, result["frame"], result["simulationTime"], state)
                        result.update(evidence["result"])
                        if parent.sensor_receipt_mutation:
                            parent.sensor_receipt_mutation(result)
                        if result.get("collisionStopRequired") is True:
                            parent.collision_event = collision_event(result["frame"], result["simulationTime"])
                    if action == "stop" and parent.collision_fixture:
                        result["collisionEvidence"] = collision_summary(parent.manager.run_record,
                            start=parent.start_frame, end=result["frame"],
                            events=[parent.collision_event] if parent.collision_event else [])
                    if action == "stop" and parent.raw_sensor_fixture:
                        sensor = next(row for row in binding["sensors"] if row["kind"] == "camera")
                        result["rawSensorArchive"] = {
                            "schemaVersion": RAW_SENSOR_SCHEMA, "runId": binding["runId"], "recordId": binding["runRecordId"],
                            "gatewayId": binding["gatewayId"], "source": binding["source"], "status": "partial",
                            "startFrame": parent.start_frame, "endFrame": result["frame"], "sensors": [
                                {**sensor, "sampleCount": 1, "droppedCount": 0, "missingCount": None}],
                        }
                    return result
        self.provider_calls = []
        self.provider_rejection = None
        self.provider_rejection_code = "fixture_rejected"
        self.collision_fixture = False
        self.collision_event = None
        self.raw_sensor_fixture = False
        self.sensor_capability = False
        self.sensor_evidence = []
        self.sensor_receipt_mutation = None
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
        self.assertIsNone(self.manager._active_gateway_loop())
        self.assertFalse(record["executionReady"])


    async def test_p01_advance_reuses_verified_lease_without_per_frame_renewals(self):
        record = await self.initialized()
        await self.manager.start_run({})
        for _ in range(8):
            await self.manager.gateway_action("advance")
        self.assertEqual(self.service.status()["requestCount"], 2)  # acquire + start
        self.service.kernel._lease["expiresMono"] = self.service.kernel._mono() + 4
        await self.manager.gateway_action("advance")
        self.assertEqual(self.service.status()["requestCount"], 3)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])

    async def test_p02_lease_capacity_is_a_definite_refusal_not_an_unknown_write(self):
        record = await self.initialized()
        self.service._capacity = 2  # acquire already consumed the only non-release slot
        with self.assertRaises(HTTPException) as error:
            await self.manager.start_run({})
        self.assertIn("request_capacity", str(error.exception.detail))
        self.assertIn("未受理", str(error.exception.detail))
        self.assertIsNone(record["gatewayExecution"]["pending"])
        self.assertFalse(record.get("gatewayOutcomeUnknown"))
        self.assertEqual(record["state"], "FAILED")
        self.assertTrue(record["failureReport"]["gatewayError"]["requestId"])
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        self.assertIsNone(self.service.status()["lease"])

    async def test_p02_receipt_absence_is_not_protocol_failure(self):
        from app.engine_gateway import EngineGatewayError
        from uuid import uuid4
        for query in ("lease-request", "receipt"):
            ident = str(uuid4())
            with self.assertRaises(EngineGatewayError) as error:
                await self.client.execute_request("GET", f"/api/engine/execution/{query}/{ident}")
            self.assertEqual(error.exception.reason, "receipt_not_found")
            self.assertIn(ident, str(error.exception))
            self.assertIn("回执", str(error.exception))

    async def test_p03_unknown_renewal_missing_receipt_requires_guarded_stop_only(self):
        record = await self.initialized()
        await self.manager.start_run({})
        self.service.kernel._lease["expiresMono"] = self.service.kernel._mono() + 4
        dispatch = self.wire.dispatch
        async def disconnect_before_admission(payload, reader):
            if payload.startswith(b"POST /api/engine/execution/lease/renew "):
                reader.feed_eof()
                return
            await dispatch(payload, reader)
        with patch.object(self.wire, "dispatch", side_effect=disconnect_before_admission):
            with self.assertRaises(HTTPException) as error:
                await self.manager.gateway_action("advance")
        self.assertIn("gateway_outcome_unknown", str(error.exception.detail))
        self.assertTrue(record["gatewayOutcomeUnknown"])
        pending = record["gatewayExecution"]["pending"]["request"]["requestId"]
        with self.assertRaises(HTTPException):
            await self.manager.stop_run()
        await self.manager.reconcile_gateway(record["id"])
        self.assertTrue(record["gatewayExecution"]["recoveryOnly"])
        self.assertEqual(record["gatewayExecution"]["reconcileRenewId"], pending)
        self.assertEqual(record["state"], "FAILED")
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        await self.manager.stop_run()
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertFalse(record["failureReport"]["productionAccepted"])
        await self.manager.release_gateway(record["id"])
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_p03_renewal_response_loss_reconciles_once_and_does_not_grant_drive(self):
        record = await self.initialized()
        self.wire.lose = "/api/engine/execution/lease/renew"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        self.assertTrue(record["gatewayOutcomeUnknown"])
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(self.service.status()["requestCount"], 2)
        self.assertFalse(record["gatewayOutcomeUnknown"])
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_expired_lease_after_initialize_recovers_stop_release_and_terminal_report(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        kernel = self.service.kernel
        kernel._lease["expiresMono"] = kernel._mono() - 1  # long evidence capture
        with self.assertRaises(HTTPException) as refusal:
            await self.manager.start_run({})
        self.assertEqual(record["state"], "FAILED")
        self.assertIn("failureReport", record)
        self.assertIn("lease_expired", str(refusal.exception.detail))
        self.assertEqual(record["failureReport"]["gatewayError"]["code"], "lease_expired")
        self.assertEqual(record["gatewayExecution"]["leaseRemainingMs"], 0)
        self.assertEqual(self.provider_calls, ["initialize"])  # no driving after expiry
        await self.manager.stop_run()  # restricted recovery: restore + release path
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(kernel.snapshot()["lease"]["phase"], "STOPPED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        await self.manager.stop_run()  # idempotent retry, no second provider write
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(kernel.snapshot()["lease"])

    async def test_p03_unresolved_provider_stop_fails_business_and_preserves_original_intent(self):
        record = await self.initialized()
        await self.manager.start_run({})
        with patch.object(self.service.provider, "execute", side_effect=RuntimeError("native write interrupted")):
            with self.assertRaises(HTTPException):
                await self.manager.stop_run()
        status = self.service.status()
        self.assertEqual(status["lease"]["phase"], "UNKNOWN")
        self.assertFalse(status["inFlight"])
        state = record["gatewayExecution"]
        pending = copy.deepcopy(state["pending"])
        posts = [row for row in self.wire.calls if row[0] == "POST"]
        with patch.object(self.service, "status", return_value={**status, "inFlight": True}):
            with self.assertRaises(HTTPException):
                await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertNotIn("failureReport", record)
        with self.assertRaisesRegex(HTTPException, "gateway_write_unresolved"):
            await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(state["pending"], pending)
        self.assertTrue(record["gatewayOutcomeUnknown"] and state["recoveryOnly"])
        report = record["failureReport"]
        self.assertTrue(report["recoveryRequired"])
        self.assertFalse(report["leaseReleased"] or report["productionAccepted"])
        self.assertEqual(report["gatewayError"]["code"], "gateway_write_unresolved")
        self.assertEqual(report["gatewayError"]["requestId"], pending["command"]["commandId"])
        restored = main.EngineManager()
        restored.restore_gateway_checkpoint()
        self.assertEqual(restored.run_record["failureReport"], report)
        self.assertEqual(restored.run_record["stateReason"], record["stateReason"])
        self.assertEqual(restored.run_record["gatewayExecution"]["pending"], pending)
        with self.assertRaisesRegex(HTTPException, "gateway_write_unresolved"):
            await restored.reconcile_gateway(record["id"])
        for action in (restored.stop_run(), restored.release_gateway(record["id"]), restored.gateway_action("advance")):
            with self.assertRaises(HTTPException):
                await action
        self.assertEqual([row for row in self.wire.calls if row[0] == "POST"], posts)
        self.assertTrue(self.service.status()["mutationGate"]["owned"])

    async def test_p03_restart_requires_matching_quarantined_owner_without_restoring_authority(self):
        owner_file = Path(self.replay.directory) / "execution-owner.json"
        self.service._owner_file = owner_file
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        self.wire.lose = "/api/engine/execution/lease/renew"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        state = record["gatewayExecution"]
        pending = copy.deepcopy(state["pending"])
        posts = [row for row in self.wire.calls if row[0] == "POST"]
        from uuid import uuid4
        self.session["gatewayId"] = str(uuid4())
        restarted = ExecutionService(lambda: copy.deepcopy(self.session), self.service.provider,
            MutationGate(lambda: self.session["source"]), enabled=True, owner_file=owner_file)
        owner = restarted.unreconciled_owner
        self.assertEqual(owner["leaseId"], state["lease"]["leaseId"])
        with patch.object(self.service, "status", side_effect=restarted.status):
            for obj, field, wrong in ((owner, "fence", True), (owner, "leaseId", str(uuid4())),
                                      (owner["binding"]["source"], "egoId", 999)):
                with self.subTest(field=field), patch.dict(obj, {field: wrong}):
                    with self.assertRaises(HTTPException) as refused:
                        await self.manager.reconcile_gateway(record["id"])
                    self.assertNotIn("gateway_owner_quarantined", str(refused.exception.detail))
                    self.assertEqual(record["state"], "READY")
                    self.assertEqual(state["pending"], pending)
            with self.assertRaisesRegex(HTTPException, "gateway_owner_quarantined"):
                await self.manager.reconcile_gateway(record["id"])
            self.assertEqual(record["state"], "FAILED")
            report = record["failureReport"]
            self.assertEqual(report["gatewayError"]["code"], "gateway_owner_quarantined")
            self.assertEqual(report["gatewayError"]["requestId"], pending["request"]["requestId"])
            self.assertTrue(report["recoveryRequired"] and not report["leaseReleased"])
            recovered = main.EngineManager()
            recovered.restore_gateway_checkpoint()
            self.assertEqual(recovered.run_record["state"], "FAILED")
            self.assertEqual(recovered.run_record["gatewayExecution"]["pending"], pending)
            with self.assertRaises(HTTPException):
                await recovered.release_gateway(record["id"])
        self.assertTrue(owner_file.exists() and restarted.status()["mutationGate"]["owned"])
        self.assertEqual([row for row in self.wire.calls if row[0] == "POST"], posts)

    async def test_p03_expired_keepalive_before_brake_start_preserves_failure_and_original_exit(self):
        # The terminal admission guard runs before any algorithm-specific
        # preparation check. Use the existing isolated lifecycle fixture.
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        kernel = self.service.kernel
        kernel._lease["expiresMono"] = kernel._mono() - 1
        with patch("asyncio.sleep") as schedule:
            self.manager._start_lease_keepalive(record)
            await asyncio.wait_for(self.manager._lease_keepalive_task, timeout=2)
        schedule.assert_awaited_once()
        self.assertEqual(record["state"], "FAILED")
        report = copy.deepcopy(record["failureReport"])
        self.assertEqual(report["gatewayError"]["code"], "lease_expired")
        with self.assertRaisesRegex(HTTPException, "lease_expired"):
            await self.manager.start_emergency_stop(record["id"])
        self.assertEqual(record["failureReport"], report)
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run()
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertTrue(record["failureReport"]["leaseReleased"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_lease_keepalive_renews_ready_lease_before_expiry(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        kernel = self.service.kernel
        before = kernel._lease["expiresMono"]
        kernel._lease["expiresMono"] = kernel._mono() + 5
        self.assertTrue(await self.manager._gateway_adapter().keepalive(record))
        self.assertGreater(kernel._lease["expiresMono"], before - 25)
        self.assertGreater(record["gatewayExecution"]["leaseRemainingMs"], 20000)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])

    async def test_chain_response_loss_get_receipt_never_reexecutes_provider(self):
        record = await self.initialized()
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.assertEqual(self.provider_calls.count("start"), 1)
        self.assertEqual(record["state"], "READY")
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("start"), 1)

    async def test_stop_worker_start_failure_preserves_final_slot_for_an_explicit_stop(self):
        self.service._command_capacity = self.service.kernel._capacity = 3
        record = await self.initialized()
        await self.manager.start_run({})
        with patch("threading.Thread.start", side_effect=RuntimeError("worker unavailable")):
            with self.assertRaises(HTTPException) as refused:
                await self.manager.stop_run()
        self.assertIn("command_capacity", str(refused.exception.detail))
        self.assertEqual(self.service.status()["commandCount"], 2)
        self.assertEqual(self.service.status()["receiptCount"], 2)
        self.assertIsNone(record["gatewayExecution"]["pending"])
        self.assertFalse(record.get("gatewayOutcomeUnknown"))
        self.assertEqual(record["state"], "FAILED")  # terminal, recovery stop still allowed
        self.assertIn("failureReport", record)
        self.assertEqual(self.provider_calls, ["initialize", "start"])
        await self.manager.stop_run()
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertEqual(self.service.kernel.snapshot()["lease"]["phase"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_p03_missing_renewal_never_bypasses_identity_or_inflight_guards(self):
        record = await self.initialized()
        state = record["gatewayExecution"]
        state["recoveryOnly"] = True
        lease = state["lease"]
        source = self.session["source"]
        for obj, key, wrong in ((lease, "leaseId", record["id"]), (lease, "fence", lease["fence"] + 1),
                                (source, "worldId", "999"), (source, "egoId", source["egoId"] + 1)):
            with self.subTest(key=key), patch.dict(obj, {key: wrong}):
                with self.assertRaises(HTTPException) as exc:
                    await self.manager.stop_run()
                self.assertIn(key, str(exc.exception.detail))
                self.assertIn("期望", str(exc.exception.detail))
                self.assertIn("实测", str(exc.exception.detail))
                self.assertEqual(self.provider_calls, ["initialize"])
        status = self.service.status()
        with patch.object(self.service, "status", return_value={**status, "inFlight": True}):
            with self.assertRaisesRegex(HTTPException, "inFlight"):
                await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])

    async def test_p03_management_restart_during_renew_and_stop_is_recovery_only(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        self.wire.lose = "/api/engine/execution/lease/renew"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        recovered = main.EngineManager()
        recovered.restore_gateway_checkpoint()
        self.assertEqual(recovered.run_record["id"], record["id"])
        with self.assertRaises(HTTPException):
            await recovered.start_run({})
        await recovered.reconcile_gateway(record["id"])
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await recovered.stop_run()
        final = main.EngineManager()
        final.restore_gateway_checkpoint()
        await final.reconcile_gateway(record["id"])
        self.assertEqual(final.run_record["state"], "FAILED")
        self.assertEqual(final.run_record["failureReport"]["recoveryStatus"], "restored")
        self.assertFalse(final.run_record["failureReport"]["leaseReleased"])
        self.wire.lose = "/api/engine/execution/lease/release"
        with self.assertRaises(HTTPException):
            await final.release_gateway(record["id"])
        self.assertFalse(final.run_record["failureReport"]["leaseReleased"])
        await final.reconcile_gateway(record["id"])
        self.assertTrue(final.run_record["failureReport"]["leaseReleased"])
        await final.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        check = main.EngineManager()
        check.restore_gateway_checkpoint()
        self.assertIsNone(check.run_record)

    async def test_p03_checkpoint_write_error_rejects_acquisition_before_send(self):
        record = await self.candidate()
        with patch("app.gateway_recovery.checkpoint", side_effect=OSError("full")):
            with self.assertRaisesRegex(HTTPException, "checkpoint_failed"):
                await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "FAILED")
        self.assertFalse(record["failureReport"]["recoveryRequired"])
        self.assertEqual(self.provider_calls, [])
        self.assertIsNone(self.service.status()["lease"])

    async def test_p03_restart_between_steps_recovers_clock_from_last_gateway_receipt(self):
        record = await self.initialized()
        await self.manager.start_run({})
        for _ in range(3):
            await self.manager.gateway_action("advance")
        state = record["gatewayExecution"]
        recovered = main.EngineManager()
        recovered.restore_gateway_checkpoint()
        self.assertNotEqual(recovered.run_record["gatewayExecution"]["clock"], state["clock"])
        status = self.service.status()
        with patch.object(self.service, "status", return_value={**status, "inFlight": True}):
            with self.assertRaisesRegex(HTTPException, "inFlight"):
                await recovered.reconcile_gateway(record["id"])
        self.assertTrue(recovered.run_record["gatewayOutcomeUnknown"])
        result = await recovered.reconcile_gateway(record["id"])
        self.assertEqual(result["gatewayExecution"]["clock"], state["clock"])
        self.assertEqual(result["gatewayExecution"]["lastReceipt"], state["lastReceipt"])
        self.assertEqual(result["state"], "FAILED")
        await recovered.stop_run()
        await recovered.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])

    async def test_p03_restart_after_lost_start_cannot_reopen_terminal_or_start_loop(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        recovered = main.EngineManager()
        recovered.restore_gateway_checkpoint()
        result = await recovered.reconcile_gateway(record["id"])
        self.assertEqual(result["state"], "FAILED")
        self.assertEqual(result["gatewayExecution"]["confirmedPhase"], "RUNNING")
        self.assertFalse(result["executionReady"])
        self.assertIsNone(recovered._active_gateway_loop())
        with self.assertRaises(HTTPException):
            await recovered.gateway_action("advance")
        await recovered.stop_run()
        await recovered.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_p03_release_response_loss_reconciles_to_idempotent_release(self):
        record = await self.initialized()
        await self.manager.stop_run()
        self.wire.lose = "/api/engine/execution/lease/release"
        with self.assertRaises(HTTPException):
            await self.manager.release_gateway(record["id"])
        self.assertTrue(record["gatewayOutcomeUnknown"])
        await self.manager.reconcile_gateway(record["id"])
        self.assertTrue(record["gatewayExecution"]["released"])
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_p03_late_renewal_returns_to_original_receipt_before_safe_stop(self):
        record = await self.initialized()
        dispatch = self.wire.dispatch
        async def disconnect(payload, reader):
            if payload.startswith(b"POST /api/engine/execution/lease/renew "):
                reader.feed_eof()
                return
            await dispatch(payload, reader)
        with patch.object(self.wire, "dispatch", side_effect=disconnect):
            with self.assertRaises(HTTPException):
                await self.manager.start_run({})
        state = record["gatewayExecution"]
        request = state["pending"]["request"]
        await self.manager.reconcile_gateway(record["id"])
        await self.client.execute_request("POST", "/api/engine/execution/lease/renew", request)
        with self.assertRaisesRegex(HTTPException, "renew_receipt_exists"):
            await self.manager.stop_run()
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(state["pending"]["request"], request)
        await self.manager.reconcile_gateway(record["id"])
        self.assertNotIn("reconcileRenewId", state)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_chain_lease_loss_reconciles_actual_admission_ledger(self):
        record = await self.candidate()
        self.wire.lose = "/api/engine/execution/lease"
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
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

    def configure_sensor_algorithm(self):
        self.algorithm.update(contract=sensor_rest_contract(), params={"runtime": SENSOR_REST_RUNTIME,
            "endpoint": "http://127.0.0.1:9440/infer", "sensors": ["lidar", "radar"]})
        for sensor_id, kind in enumerate(("lidar", "radar"), 43):
            self.session["sensors"].append({"kind": kind, "sensorId": sensor_id, "parentId": self.session["source"]["egoId"],
                "generation": 2, "frame": self.session["clock"]["frame"], "ageMs": 1, "status": "live"})

    async def test_sensor_registration_versions_the_standard_contract_without_connecting(self):
        self.configure_sensor_algorithm()
        self.stack.enter_context(patch.object(main, "_require_perm", return_value={"id": "isolated-operator"}))
        persistence = self.stack.enter_context(patch.object(main, "_mgmt_persist"))
        self.stack.enter_context(patch.object(main, "_audit"))
        data = {key: self.algorithm[key] for key in ("name", "type", "protocol", "contract", "params")}
        for params in ({**data["params"], "endpoint": "http://example.test/infer"},
                       {**data["params"], "endpoint": "http://localhost/infer"},
                       {**data["params"], "endpoint": "https://example.test/infer?token=x"},
                       {**data["params"], "endpoint": "https://user@example.test/infer"},
                       {**data["params"], "sensors": ["camera"]},
                       {**data["params"], "sensors": ["lidar", "lidar"]}):
            rejected = await main.create_algorithm(None, main.AlgorithmCreate(**{**data, "params": params}))
            self.assertEqual(rejected.status_code, 400)
        wrong_contract = copy.deepcopy(data["contract"])
        del wrong_contract["output"]["plan"]
        rejected = await main.create_algorithm(None, main.AlgorithmCreate(**{**data, "contract": wrong_contract}))
        self.assertEqual(rejected.status_code, 400)
        persistence.assert_not_called()
        saved = (await main.create_algorithm(None, main.AlgorithmCreate(**data)))["data"]
        algorithm_id = saved["id"]
        self.assertEqual(saved["health"], "unverified")
        checked = (await main.health_check_algorithm(None, algorithm_id))["data"]
        self.assertEqual(checked["algorithm"]["health"], "contract_valid")
        rejected = await main.update_algorithm(None, algorithm_id, main.AlgorithmUpdate(protocol="grpc"))
        self.assertEqual(rejected.status_code, 400)
        params = {**data["params"], "endpoint": "https://example.test/infer"}
        saved = (await main.update_algorithm(None, algorithm_id, main.AlgorithmUpdate(params=params, expectedVersion=1)))["data"]
        self.assertEqual((saved["version"], saved["health"]), (2, "unverified"))
        self.assertEqual(main.algorithm_configuration(main.algorithms[algorithm_id])["contract"], sensor_rest_contract())
        self.assertEqual(main.algorithms[algorithm_id]["history"][0]["params"], data["params"])
        self.assertEqual(self.wire.calls, [])

    async def test_sensor_runtime_requires_frozen_sensors_before_a_lease(self):
        self.configure_sensor_algorithm()
        self.session["sensors"].pop()
        self.sensor_capability = True
        record = await self.candidate()
        self.assertFalse(self.checks(record["precheck"])["gateway_algorithm_sensors"]["passed"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("initialize")
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(record["state"], "CREATED")
        self.assertFalse(any(method == "POST" for method, _, _ in self.wire.calls))
        self.assertIsNone(self.service.kernel.snapshot()["lease"])

    async def test_sensor_runtime_rejects_older_gateway_before_a_lease(self):
        self.configure_sensor_algorithm()
        record = await self.candidate()
        self.assertTrue(self.checks(record["precheck"])["gateway_algorithm_sensors"]["passed"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("initialize")
        self.assertIn("does not declare the sensor REST runtime", error.exception.detail)
        self.assertEqual(record["state"], "CREATED")
        self.assertTrue(any(method == "GET" and path.endswith("/status") for method, path, _ in self.wire.calls))
        self.assertFalse(any(method == "POST" for method, _, _ in self.wire.calls))
        self.assertIsNone(self.service.kernel.snapshot()["lease"])

    async def test_sensor_runtime_reconciles_applied_frame_and_blocks_advance_after_safe_stop(self):
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = ["priming", "applied", "safe-stop"]
        record = await self.initialized()
        await self.manager.start_run({})
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("advance", {"control": {"throttle": .1, "steer": 0., "brake": 0.}})
        self.assertIn("owns this Run's control input", error.exception.detail)
        await self.manager.gateway_action("advance", {})
        self.assertEqual(record["lastSensorAlgorithmDecision"], {"state": "priming", "inputFrame": 101, "outputFrame": 102})
        self.assertFalse(record["gatewayExecution"]["algorithmRuntimeConnected"])
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance", {})
        await self.manager.reconcile_gateway(record["id"])
        applied = record["lastSensorAlgorithmDecision"]
        self.assertEqual((applied["state"], applied["inputFrame"], applied["outputFrame"]), ("applied", 102, 103))
        self.assertTrue(record["gatewayExecution"]["algorithmRuntimeConnected"])
        await self.manager.gateway_action("advance", {})
        self.assertEqual(record["lastSensorAlgorithmDecision"], {"state": "safe-stop", "reason": "algorithm-response-invalid",
            "inputFrame": 103, "outputFrame": 104})
        self.assertFalse(record["gatewayExecution"]["algorithmRuntimeConnected"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("advance", {})
        self.assertIn("requires stop", error.exception.detail)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        page = (await main.get_replay(record["runId"], fromFrame=0, toFrame=3))["data"]
        self.assertEqual(page["recording"]["sensorAlgorithmCoverage"],
            {"primingFrames": 1, "appliedFrames": 1, "safeStopFrames": 1, "missingFrames": 0})
        evidence = page["frames"][1]["algorithmStep"]["observation"]["sensorAlgorithm"]
        self.assertEqual(evidence["requestId"], applied["requestId"])
        self.assertEqual([row["kind"] for row in evidence["inputSensors"]], ["lidar", "radar"])
        self.assertEqual(page["frames"][2]["recordedFrame"]["control"],
            {"source": "algorithm", "throttle": 0., "steer": 0., "brake": 1.})

    async def test_sensor_runtime_rejects_receipt_with_foreign_observation_clock(self):
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = ["priming"]
        record = await self.initialized()
        await self.manager.start_run({})
        def wrong_clock(result):
            result["frame"] += 1
            result["recordedFrame"]["frame"] += 1
            result["algorithmStep"]["observation"]["frame"] += 1
        self.sensor_receipt_mutation = wrong_clock
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.gateway_action("advance", {})
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "invalid-evidence")
        self.assertFalse(record["gatewayExecution"]["algorithmRuntimeConnected"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("advance", {})
        self.assertIn("requires stop", error.exception.detail)

    async def running_sensor_loop(self, evidence):
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = list(evidence)
        record = await self.initialized()
        await self.manager.start_run({})
        return record

    async def _run_brake_transport(self, *, lose=False, drift=False, timeout=False, disk_full=False):
        """Exercise actual lease, strict replay, confirmation and transport with synthetic trial frames."""
        record = await self.initialized()
        await self.manager.start_run({})
        self.sensor_evidence = ["priming", "applied"]
        self.wire.persistent = True
        self.wire.block_command_response = timeout
        self.wire.writers.clear()
        self.wire.calls.clear()
        if lose:
            self.wire.lose = "/api/engine/execution/command"
        def brake_receipt(result):
            step = result["algorithmStep"]
            step["observation"].pop("sensorAlgorithm")
            step["observation"]["emergencyStop"] = dict(
                phase="accelerate" if self.sensor_evidence else "stopped", clientVersion="1.0", serverVersion="1.0",
                speedMps=0., longitudinalAccelerationMps2=0., distanceM=0., x=0., y=0., z=0., yaw=0.,
                requestedBrake=step["control"]["brake"], reason=None, confirmedControl=step["control"])
            if self.sensor_evidence:
                result["providerTimingMs"] = dict.fromkeys(("admissionAndSettingsMs", "inputSnapshotMs",
                    "algorithmMs", "preWriteChecksMs", "applyControlAndGuardMs", "beforeTickMs",
                    "tickAndSnapshotMs", "sensorConfirmationMs", "readbackMs", "resultMs", "totalMs"), 0.)
        self.sensor_receipt_mutation = brake_receipt
        archive = self.manager._gateway_archive
        original = archive.append
        def checkpoint(*args, **kwargs):
            if disk_full:
                raise OSError("disk full")
            original(*args, **kwargs)
            if drift:
                self.session["source"]["egoId"] += 1
        with patch.object(main.emergency_stop, "selected", return_value=True), \
                patch.object(archive, "append", side_effect=checkpoint):
            self.manager._start_gateway_loop(record, 2, "brakeLoop", "offline transport fixture")
            await self.manager._gateway_loop_task
        return record, archive

    async def test_brake_bound_stream_times_strict_frames_and_closes_before_stop(self):
        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="1"), \
                self.assertLogs("app.checkpoint_timing", level="WARNING") as logs:
            record, archive = await self._run_brake_transport()
        loop = record["brakeLoop"]
        self.assertEqual(loop["timingSchemaVersion"], "1.0")
        self.assertEqual((loop["state"], loop["lastError"], loop["completedSteps"]), ("stopped", None, 2))
        self.assertNotIn("algorithmLoop", record)
        self.assertEqual((archive.mode, archive.frames_written), ("strict", 2))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertEqual(len(self.wire.writers), 5)  # one stream, four independent stop requests
        self.assertTrue(all(w.closed for w in self.wire.writers))
        self.assertEqual([path.rsplit("/", 1)[-1] for _, path, _ in self.wire.calls],
                         ["session", "status", "command", "status"] * 3)
        trace = json.loads(logs.records[0].getMessage().split(" ", 1)[1])
        self.assertEqual(len(trace["rows"]), 2)
        self.assertIn("gatewayStop", trace["stopMs"])
        self.assertTrue(all("fileSync" in item["stagesMs"] for item in trace["rows"]))
        self.assertEqual([row["providerStatus"] for row in loop["stageTimingsMs"]], ["available", "missing"])
        self.assertIn("transferWaitMs", loop["stageTimingsMs"][0])
        self.assertNotIn("transferWaitMs", loop["stageTimingsMs"][1])
        for row, wall, entry in zip(loop["stageTimingsMs"], loop["stepWallMs"], trace["rows"], strict=True):
            self.assertEqual(row["frame"], entry["frame"])
            self.assertTrue(row["commandId"])
            self.assertLessEqual(row["totalMs"], wall)
            self.assertLessEqual(row["archiveMs"] + row["decisionMs"], row["platformConfirmationMs"] + .002)
        stop = loop["stopTimingsMs"]
        self.assertTrue({"archiveFinishMs", "checkpointMs", "evaluationMs"} <= stop.keys())
        self.assertLessEqual(sum(loop["stepWallMs"]) + stop["totalMs"], loop["totalWallMs"] + .002)
        for row in [*loop["stageTimingsMs"], stop]:
            components = ("observationMs", "leaseMs", "commandMs", "confirmationMs", "platformConfirmationMs")
            self.assertTrue(all(row[key] >= 0 for key in components))
            self.assertLessEqual(sum(row[key] for key in components), row["totalMs"] + .003)

    async def test_brake_stream_lost_response_closes_before_reconciliation_without_resend(self):
        record, _ = await self._run_brake_transport(lose=True)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertTrue(all(w.closed for w in self.wire.writers))
        self.assertTrue(any("/receipt/" in path for _, path, _ in self.wire.calls))
        self.assertEqual(record["brakeLoop"]["stageTimingsMs"], [])
        self.assertTrue(record["brakeLoop"]["lastError"])

    async def test_brake_stream_timeout_reconciles_original_command_and_never_resends(self):
        record, _ = await self._run_brake_transport(timeout=True)
        posted = [body for method, path, body in self.wire.calls if path.endswith("/command")]
        self.assertEqual(len(posted), 1)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertIn(("GET", "/api/engine/execution/receipt/" + posted[0]["commandId"], None), self.wire.calls)
        self.assertEqual(record["brakeLoop"]["stageTimingsMs"], [])
        self.assertTrue(record["brakeLoop"]["lastError"])
        self.assertTrue(all(w.closed for w in self.wire.writers))

    async def test_brake_strict_append_failure_stops_before_another_advance(self):
        with self.assertLogs("app.main", level="WARNING"):
            record, archive = await self._run_brake_transport(disk_full=True)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertEqual(archive.frames_written, 0)
        self.assertEqual(record["brakeProgress"]["phase"], "safe-stop")
        self.assertTrue(record["brakeLoop"]["lastError"])
        self.assertTrue(all(w.closed for w in self.wire.writers))

    async def test_brake_detail_reuses_validated_series_without_bypassing_record_filter(self):
        record, _ = await self._run_brake_transport()
        record["_sa_private"] = "should not be encoded"
        with patch.object(main, "manager", self.manager), \
                patch.object(main, "jsonable_encoder", wraps=jsonable_encoder) as encode:
            response = await main.run_detail_http(record["id"])
        self.assertIsInstance(response, JSONResponse)
        self.assertEqual(encode.call_args.args[0]["data"]["brakeLoop"]["stageTimingsMs"], [])
        body = json.loads(response.body)["data"]
        self.assertNotIn("_sa_private", body)
        self.assertEqual(body["brakeLoop"], record["brakeLoop"])

    async def test_brake_stream_rechecks_current_identity_before_next_command(self):
        record, archive = await self._run_brake_transport(drift=True)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertEqual(archive.frames_written, 1)
        self.assertEqual(len(record["brakeLoop"]["stageTimingsMs"]), 1)
        self.assertTrue(record["brakeLoop"]["lastError"])
        self.assertTrue(all(w.closed for w in self.wire.writers))

    async def _timed_sensor_batch(self, *, dispatch_ns=0, gap_ns=0, stop_ns=0, reconcile_ns=0):
        """Use the isolated gateway with a controlled clock for §73 measurements only."""
        record = await self.running_sensor_loop(["priming", "applied"])
        now_ns = 0
        gateway_action = self.manager.gateway_action
        record_step = self.manager._record_gateway_loop_step
        reconcile = self.manager.reconcile_gateway

        async def timed_action(action, *args, **kwargs):
            nonlocal now_ns
            now_ns += 10_000_000 if action == "advance" else stop_ns
            return await gateway_action(action, *args, **kwargs)

        def after_confirmation(loop, *args, **kwargs):
            nonlocal now_ns
            confirmed = record_step(loop, *args, **kwargs)
            if loop["completedSteps"] == 1:
                now_ns += gap_ns
                if reconcile_ns:
                    self.wire.lose = "/api/engine/execution/command"
            return confirmed

        async def timed_reconcile(record_id):
            nonlocal now_ns
            now_ns += reconcile_ns
            return await reconcile(record_id)

        with patch.object(main, "perf_counter_ns", side_effect=lambda: now_ns), \
                patch.object(self.manager, "gateway_action", side_effect=timed_action), \
                patch.object(self.manager, "_record_gateway_loop_step", side_effect=after_confirmation), \
                patch.object(self.manager, "reconcile_gateway", side_effect=timed_reconcile):
            await self.manager.start_algorithm_loop(record["id"], 2)
            now_ns += dispatch_ns  # task admitted but not yet scheduled
            await self.manager._gateway_loop_task
        return record["algorithmLoop"]

    async def test_sensor_loop_dispatch_overrun_by_one_ns_fails_even_with_fast_batch(self):
        loop = await self._timed_sensor_batch(dispatch_ns=40_000_001, stop_ns=5_000_000)
        self.assertEqual(loop["stepWallMs"], [50.001, 10.0])
        self.assertEqual(loop["stepP95Ms"], 50.001)
        self.assertEqual(loop["totalWallMs"], 65.0)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_interval_includes_post_confirmation_work(self):
        loop = await self._timed_sensor_batch(gap_ns=55_000_000, stop_ns=5_000_000)
        self.assertEqual(loop["stepWallMs"], [10.0, 65.0])
        self.assertEqual(loop["totalWallMs"], 80.0)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_exact_step_and_batch_limits_pass(self):
        loop = await self._timed_sensor_batch(dispatch_ns=40_000_000, stop_ns=40_000_000)
        self.assertEqual(loop["stepWallMs"], [50.0, 10.0])
        self.assertEqual(loop["totalWallMs"], 100.0)
        self.assertTrue(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_stop_pushes_batch_over_limit_by_one_ns(self):
        loop = await self._timed_sensor_batch(stop_ns=80_000_001)
        self.assertEqual(loop["stepWallMs"], [10.0, 10.0])
        self.assertEqual(loop["totalWallMs"], 100.001)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_lost_second_response_times_through_reconciliation_once(self):
        loop = await self._timed_sensor_batch(gap_ns=8_000_000, reconcile_ns=33_000_000)
        self.assertEqual(loop["state"], "reconciled-stop-required")
        self.assertEqual(loop["stepWallMs"], [10.0, 51.0])
        self.assertEqual(loop["totalWallMs"], 61.0)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance"])
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))
        await self.manager.stop_run()
        self.assertEqual(self.provider_calls.count("stop"), 1)

    async def test_checkpoint_profile_is_opt_in_and_tracks_durable_frames_outside_the_record(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="1"), self.assertLogs(
                "app.checkpoint_timing", level="WARNING") as logs:
            await self.manager.start_algorithm_loop(record["id"], 3)
            await self.manager._gateway_loop_task
        entry, = logs.records
        trace = json.loads(entry.getMessage().split("CARLA_CHECKPOINT_TIMING ")[1])
        self.assertEqual(trace["runId"], record["runId"])
        replay = self.replay.load(record["runId"])
        self.assertEqual([row["frame"] for row in trace["rows"]], [row["frameId"] for row in replay["frames"]])
        self.assertEqual(set(trace["stopMs"]), {"gatewayStop", "archiveDispatch", "stopMarker",
            "assembleReplay", "saveReplay", "journalCleanup", "archiveResume", "autoEvaluate", "verifyReplay"})
        self.assertTrue(all(value >= 0 for value in trace["stopMs"].values()))
        loop = record["algorithmLoop"]
        self.assertLessEqual(sum(trace["stopMs"].values()) + sum(loop["stepWallMs"]), loop["totalWallMs"] + .003)
        self.assertNotIn("stopMs", json.dumps([record, replay]))
        for row, step in zip(trace["rows"], record["algorithmLoop"]["stageTimingsMs"], strict=True):
            stages = row["stagesMs"]
            self.assertTrue({"workerQueue", "archivePreparation", "encode", "openTemp", "writeFlush",
                             "fileSync", "replace", "resume", "complete"} <= stages.keys())
            self.assertTrue(all(value >= 0 for value in stages.values()))
            self.assertLessEqual(sum(stages.values()), step["platformConfirmationMs"] + .001)
        self.assertNotIn("fileSync", json.dumps([record, replay]))
        self.assertNotIn("commandId", entry.getMessage())

    async def _profile_stop(self, record, requests):
        # Advance only the diagnostic clock. The actual loop still runs the
        # isolated controller, including any rejection and stop confirmation.
        adapter = self.manager._gateway_adapter()
        perform = adapter.perform
        now_ns = 5_000_000_000

        async def timed_action(record, action, *args, **kwargs):
            nonlocal now_ns
            now_ns += {"advance": 13, "pause": 17, "stop": 7}[action] * 1_000_000
            if action in requests:
                self.manager._gateway_loop_requested_action = requests[action]
            return await perform(record, action, *args, **kwargs)

        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="1"), \
                patch.object(main.checkpoint_timing, "perf_counter_ns", side_effect=lambda: now_ns), \
                patch.object(adapter, "perform", side_effect=timed_action), \
                self.assertLogs("app.checkpoint_timing", level="WARNING") as logs:
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        entry, = logs.records
        return json.loads(entry.getMessage().split("CARLA_CHECKPOINT_TIMING ")[1])

    async def test_stop_profile_starts_at_recovery_stop_after_first_advance_rejection(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.provider_rejection = "advance"
        trace = await self._profile_stop(record, {})
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIn("fixture_rejected", record["algorithmLoop"]["lastError"])
        self.assertEqual(trace["rows"], [])
        self.assertEqual(trace["stopMs"]["gatewayStop"], 7)

    async def test_stop_profile_excludes_pause_when_stop_requested_during_pause(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        trace = await self._profile_stop(record, {"advance": "pause", "pause": "stop"})
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "pause", "stop"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIsNone(record["algorithmLoop"]["lastError"])
        self.assertEqual(len(trace["rows"]), 1)
        self.assertEqual(trace["stopMs"]["gatewayStop"], 7)

    async def test_polling_preserves_encoded_run_and_does_not_mutate_or_expose_private_fields(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="0"), self.assertNoLogs("app.checkpoint_timing"):
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        record["nested"] = {"_sa_private": "hidden", "name": "车辆"}
        before = copy.deepcopy(record)
        with patch.object(main.uuid, "uuid4", return_value="same-trace"):
            expected = JSONResponse(jsonable_encoder(await main.run_detail(record["id"])))
            response = await main.run_detail_http(record["id"])
        self.assertEqual((response.body, response.headers), (expected.body, expected.headers))
        self.assertNotIn(b"hidden", response.body)
        self.assertEqual(before, record)
        with self.assertRaises(HTTPException) as error:
            await main.run_detail_http("missing")
        self.assertEqual(error.exception.status_code, 404)

    async def test_sensor_loop_strict_admission_owns_steps_and_archives_before_stop(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        permissions = self.stack.enter_context(patch.object(main, "_require_perm"))
        for body in ({}, {"maxSteps": 1, "override": True}, {"maxSteps": True}, {"maxSteps": 0}, {"maxSteps": 241}):
            with self.assertRaises(HTTPException) as error:
                await main.run_gateway_algorithm_loop(None, record["id"], body)
            self.assertEqual(error.exception.status_code, 400)
        self.assertIsNone(self.manager._gateway_loop_task)
        response = await main.run_gateway_algorithm_loop(None, record["id"], {"maxSteps": 3})
        permissions.assert_called_with(None, "write")
        self.assertEqual(response["data"]["algorithmLoop"]["state"], "running")
        for conflicting in (self.manager.start_algorithm_loop(record["id"], 3),
                self.manager.gateway_action("advance"), self.manager.reconcile_gateway(record["id"])):
            with self.assertRaises(HTTPException) as error:
                await conflicting
            self.assertEqual(error.exception.status_code, 409)
        await self.manager._gateway_loop_task
        loop = (await main.run_detail(record["id"]))["data"]["algorithmLoop"]
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual((loop["state"], loop["lastError"], loop["completedSteps"]), ("stopped", None, 3))
        self.assertEqual(loop["simulationDurationSec"], .15)
        self.assertEqual(len(loop["stepWallMs"]), 3)
        self.assertEqual(len(loop["stageTimingsMs"]), 3)
        self.assertGreater(loop["stepP95Ms"], 0)
        self.assertGreaterEqual(loop["totalWallMs"], sum(loop["stepWallMs"]))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])
        self.assertIsNotNone(record["gatewayExecution"]["lease"])
        archive = self.replay.load(record["runId"])
        self.assertEqual(archive["frameCount"], 3)
        self.assertEqual(archive["recording"]["sensorAlgorithmCoverage"]["appliedFrames"], 2)

    async def test_sensor_loop_realtime_wal_keeps_timing_and_publication_separate(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        await self.manager.start_algorithm_loop(record["id"], 3, "realtime-wal")
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual(loop["archiveMode"], "realtime-wal")
        self.assertEqual(loop["stepWallMs"], [])
        self.assertEqual(len(loop["walStepWallMs"]), 3)
        self.assertIsNone(loop["lastError"])
        self.assertEqual(loop["wal"]["accepted"], 3)
        self.assertEqual(loop["wal"]["synced"], 3)
        self.assertEqual(loop["wal"]["pending"], 0)
        self.assertFalse(loop["wal"]["failed"])
        self.assertTrue(loop["wal"]["published"])
        replay = self.replay.load(record["runId"])
        self.assertEqual(replay["recording"]["archiveMode"], "realtime-wal")
        self.assertEqual(replay["recording"]["walSeal"]["count"], 3)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=3, functional_completion=True))

    async def test_wal_admission_rejects_unknown_modes_and_prior_strict_step(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        with patch.object(main, "_require_perm"):
            for mode in ("realtime", True, None, [], "STRICT"):
                with self.assertRaises(HTTPException) as caught:
                    await main.run_gateway_algorithm_loop(None, record["id"], {"maxSteps": 1, "archiveMode": mode})
                self.assertEqual(caught.exception.status_code, 400)
        await self.manager.gateway_action("advance", {})
        with self.assertLogs("app.main", level="WARNING"), self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 1, "realtime-wal")
        await self.manager.start_algorithm_loop(record["id"], 1)
        await self.manager._gateway_loop_task
        self.assertNotIn("walSeal", self.replay.load(record["runId"])["recording"])

    async def test_wal_pause_drains_and_locks_mode_until_same_run_stop(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied", "applied"])
        def pause_once(result):
            self.manager._gateway_loop_requested_action = "pause"
            self.sensor_receipt_mutation = None
        self.sensor_receipt_mutation = pause_once
        with patch.object(main, "_require_perm"):
            await main.run_gateway_algorithm_loop(None, record["id"], {"maxSteps": 4, "archiveMode": "realtime-wal"})
        await self.manager._gateway_loop_task
        paused = record["algorithmLoop"]
        self.assertEqual((paused["state"], paused["wal"]["synced"], paused["wal"]["published"]), ("paused", 1, False))
        self.replay.save.assert_not_called()
        await self.manager.step_once()
        self.assertEqual(paused["wal"]["synced"], 2)
        await self.manager.resume_run()
        with self.assertLogs("app.main", level="WARNING"), self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((loop["completedSteps"], loop["wal"]["synced"], loop["lastError"]), (2, 4, None))
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 4)

    async def test_wal_full_stops_before_next_advance_and_drains_accepted_receipts(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        archive = self.manager._gateway_archive
        def block_next(result):
            self.stack.enter_context(patch.object(archive.wal, "check_ready", side_effect=OSError("queue full")))
        self.sensor_receipt_mutation = block_next
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        loop = record["algorithmLoop"]
        self.assertEqual((record["state"], loop["checkpointFailures"], loop["wal"]["synced"]), ("STOPPED", 1, 1))
        self.assertIn("queue full", loop["lastError"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)

    async def test_wal_failed_append_never_publishes_a_missing_confirmed_step(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        archive = self.manager._gateway_archive
        def fail_second(result):
            if result["frame"] == 103:
                self.stack.enter_context(patch("app.carla_wal._write_once", side_effect=OSError("disk full")))
        self.sensor_receipt_mutation = fail_second
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 3, "realtime-wal")
            await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertTrue(loop["wal"]["failed"])
        self.assertFalse(loop["wal"]["published"])
        self.assertEqual((loop["completedSteps"], loop["wal"]["accepted"]), (2, 1))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertTrue((archive.directory / "stop.json").is_file())
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            carla_run_archive.recover_carla_archives(self.replay)
        self.replay.save.assert_not_called()

    async def test_wal_unknown_advance_is_reconciled_once_and_never_retried(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.wire.lose = "/api/engine/execution/command"
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((loop["state"], loop["wal"]["synced"]), ("reconciled-stop-required", 1))
        await self.manager.stop_run()
        self.assertTrue(loop["wal"]["published"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])

    async def test_wal_shutdown_waits_for_an_in_flight_receipt_before_closing(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        archive = self.manager._gateway_archive
        entered, release = asyncio.Event(), Event()
        event_loop = asyncio.get_running_loop()
        append = archive.append
        def hold(receipt, **options):
            event_loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                raise RuntimeError("checkpoint not released")
            return append(receipt, **options)
        with patch.object(archive, "append", side_effect=hold):
            await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
            try:
                await asyncio.wait_for(entered.wait(), 5)
                shutdown = asyncio.create_task(self.manager.shutdown_wal())
                await asyncio.sleep(0)
                self.assertEqual(self.manager._gateway_loop_requested_action, "stop")
                self.assertFalse(shutdown.done())
            finally:
                release.set()
            await shutdown
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertTrue(record["algorithmLoop"]["wal"]["published"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)
        self.assertFalse(archive.wal._worker.is_alive())

    async def test_wal_cancelled_admission_stop_preserves_publication_failure(self):
        record = await self.running_sensor_loop(["priming"])
        archive = self.manager._gateway_archive
        bind = archive.bind_mode
        event_loop = asyncio.get_running_loop()
        entered, release = asyncio.Event(), Event()
        def hold(mode):
            bind(mode)
            event_loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                raise RuntimeError("admission not released")
        with patch.object(archive, "bind_mode", side_effect=hold):
            task = asyncio.create_task(self.manager.start_algorithm_loop(record["id"], 1, "realtime-wal"))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                task.cancel()
                await asyncio.sleep(0)
                self.assertTrue(self.manager._gateway_action_busy)
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIsNone(record.get("algorithmLoop"))
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance", {})
        with patch.object(self.replay, "save", side_effect=OSError("offline")), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIn("WAL", record["replayNote"])
        self.assertTrue((archive.directory / "stop.json").exists())
        self.assertFalse(archive.wal._worker.is_alive())

    async def test_wal_unavailable_at_admission_does_not_fall_back_to_strict(self):
        record = await self.running_sensor_loop(["priming"])
        with patch.object(carla_run_archive, "FrameWal", side_effect=OSError("failed")), \
                self.assertLogs("app.main", level="WARNING"), self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 1, "realtime-wal")
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance", {})
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])
        self.replay.save.assert_not_called()

    async def test_extended_sensor_loop_reserves_stop_in_both_ledgers_before_admission(self):
        self.service.kernel._capacity = 512
        self.service._command_capacity = 2048
        record = await self.running_sensor_loop(["priming"])
        self.assertEqual(record["algorithmLoopMaxSteps"], 240)
        status = self.service.status
        for values in ({"receiptCount": 272}, {"commandCount": 1808},
                       {"receiptCount": True}, {"commandCount": 2049}):
            with patch.object(self.service, "status", side_effect=lambda: {**status(), **values}):
                before = len(self.wire.calls)
                with self.assertRaises(HTTPException) as error:
                    await self.manager.start_algorithm_loop(record["id"], 240)
                self.assertIn("budget" if values in ({"receiptCount": 272}, {"commandCount": 1808}) else "capacity counters",
                              error.exception.detail)
            self.assertEqual([method for method, _, _ in self.wire.calls[before:]], ["GET"])
            self.assertNotIn("algorithmLoop", record)
        with patch.object(self.service, "status", side_effect=lambda: {**status(), "receiptCount": 271, "commandCount": 1807}):
            await self.manager.start_algorithm_loop(record["id"], 240)
            await self.manager.stop_run()
        self.assertEqual(record["algorithmLoop"]["maxSteps"], 240)
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_loop_budget_admission_requires_the_current_confirmed_healthy_owner(self):
        record = await self.running_sensor_loop(["priming"])
        status = self.service.status
        for mutate in (
            lambda value: value.update(inFlight=True),
            lambda value: value["lease"].update(phase="PAUSED"),
            lambda value: value["lease"].update(remainingMs=0),
            lambda value: value["lease"].update(recoveryRequired=True),
            lambda value: value["lease"].update(fence=value["lease"]["fence"] + 1),
        ):
            def rejected_status():
                value = status()
                mutate(value)
                return value
            with patch.object(self.service, "status", side_effect=rejected_status):
                before = len(self.wire.calls)
                with self.assertRaises(HTTPException) as error:
                    await self.manager.start_algorithm_loop(record["id"], 1)
                self.assertEqual(error.exception.status_code, 409)
            self.assertEqual([method for method, _, _ in self.wire.calls[before:]], ["GET"])
            self.assertNotIn("algorithmLoop", record)
            self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertEqual(self.provider_calls, ["initialize", "start"])

    async def test_old_gateway_keeps_sixty_steps_and_independent_confirmation(self):
        self.service.kernel._capacity = 512
        self.service._command_capacity = 2048
        status = self.service.status
        def old_status():
            value = status()
            value["providerCapabilities"].pop("confirmedCommandLease", None)
            return value
        with patch.object(self.service, "status", side_effect=old_status):
            record = await self.running_sensor_loop(["priming", "applied"])
            self.assertEqual(record["algorithmLoopMaxSteps"], 60)
            with self.assertRaises(HTTPException) as error:
                await self.manager.start_algorithm_loop(record["id"], 61)
            self.assertIn("at most 60", error.exception.detail)
            self.assertEqual(self.provider_calls, ["initialize", "start"])
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 2)
        self.assertFalse(record["gatewayExecution"].get("confirmedCommandLease", False))

    async def test_algorithm_loop_admission_claims_local_slot_before_reading_gateway_budget(self):
        record = await self.running_sensor_loop(["priming"])
        entered, release = asyncio.Event(), asyncio.Event()
        transport = self.client.execute_request
        async def hold_status(method, path, data=None):
            if method == "GET" and path.endswith("/status") and not entered.is_set():
                entered.set()
                await release.wait()
            return await transport(method, path, data)
        with patch.object(self.client, "execute_request", side_effect=hold_status):
            admission = asyncio.create_task(self.manager.start_algorithm_loop(record["id"], 1))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                with self.assertRaises(HTTPException):
                    await self.manager.start_algorithm_loop(record["id"], 1)
                with self.assertRaises(HTTPException):
                    await self.manager.gateway_action("advance")
                self.assertEqual(self.provider_calls, ["initialize", "start"])
            finally:
                release.set()
            await admission
            await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)

    async def test_sensor_loop_stops_after_confirmed_full_brake_or_invalid_evidence(self):
        record = await self.running_sensor_loop(["priming", "applied", "safe-stop", "applied"])
        await self.manager.start_algorithm_loop(record["id"], 4)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "safe-stop")
        self.assertEqual(record["algorithmLoop"]["lastError"], "algorithm-response-invalid")
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 3)
        self.assertEqual(self.provider_calls[-2:], ["advance", "stop"])
        self.assertEqual(self.sensor_evidence, ["applied"])

    async def test_loop_stops_after_durable_collision_frame_and_publishes_native_event(self):
        self.collision_fixture = True
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        def mark_collision(result):
            if result["frame"] == 103:
                result["collisionStopRequired"] = True
        self.sensor_receipt_mutation = mark_collision
        await self.manager.start_algorithm_loop(record["id"], 3)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertEqual(record["algorithmLoop"]["lastError"], "native_collision_stop_required")
        self.assertTrue(record["collisionStopRequired"])
        self.assertEqual(record["collisionEvidence"]["sampleCount"], 1)
        replay = self.replay.load(record["runId"])
        self.assertEqual([frame["frameId"] for frame in replay["frames"]], [102, 103])
        self.assertEqual(replay["events"][0]["frame"], 103)

    async def test_collision_rejection_latches_manual_commands_without_losing_explicit_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        await self.manager.gateway_action("advance", {})
        self.provider_rejection = "advance"
        self.provider_rejection_code = "native_collision_stop_required"
        for _ in range(2):
            with self.assertRaises(HTTPException) as error:
                await self.manager.gateway_action("advance", {})
            self.assertIn("native_collision_stop_required", error.exception.detail)
        self.assertTrue(record["collisionStopRequired"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("advance"), 2)
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")

    async def test_loop_stops_once_when_a_late_collision_rejects_the_next_advance(self):
        self.collision_fixture = True
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        def report_collision_on_next_command(result):
            self.provider_rejection = "advance"
            self.provider_rejection_code = "native_collision_stop_required"
            self.collision_event = collision_event(result["frame"], result["simulationTime"])
        self.sensor_receipt_mutation = report_collision_on_next_command
        await self.manager.start_algorithm_loop(record["id"], 3)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertTrue(record["collisionStopRequired"])
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)
        self.assertIn("native_collision_stop_required", record["algorithmLoop"]["lastError"])
        self.assertEqual(record["collisionEvidence"]["sampleCount"], 1)

    async def test_sensor_loop_invalid_evidence_prevents_further_steps_and_restores(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        def corrupt_result(result):
            result["algorithmStep"]["observation"]["simulationTime"] -= .4
        self.sensor_receipt_mutation = corrupt_result
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "invalid-evidence")
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])

    async def test_sensor_loop_reconciles_lost_advance_and_requires_explicit_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.wire.lose = "/api/engine/execution/command"
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((loop["state"], loop["completedSteps"], loop["simulationDurationSec"]),
            ("reconciled-stop-required", 1, .05))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance"])
        with self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 1)
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)

    async def test_loop_known_stop_rejection_never_retries_the_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.provider_rejection = "stop"
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["state"], "failed")
        self.assertIn("fixture_rejected", record["algorithmLoop"]["lastError"])
        self.assertEqual(self.provider_calls.count("stop"), 1)
        self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertEqual(record["state"], "FAILED")

    async def test_sensor_loop_flushes_in_flight_checkpoint_before_operator_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        entered, thread_release = asyncio.Event(), Event()
        event_loop = asyncio.get_running_loop()
        archive = self.manager._gateway_archive
        append = archive.append
        def hold_checkpoint(receipt, **options):
            event_loop.call_soon_threadsafe(entered.set)
            if not thread_release.wait(5):
                raise RuntimeError("fixture never released checkpoint")
            return append(receipt, **options)
        with patch.object(archive, "append", side_effect=hold_checkpoint):
            await self.manager.start_algorithm_loop(record["id"], 2)
            try:
                await asyncio.wait_for(entered.wait(), timeout=5)
                stop = asyncio.create_task(self.manager.stop_run())
                await asyncio.sleep(0)
                self.assertFalse(stop.done())
                self.assertEqual(self.provider_calls, ["initialize", "start", "advance"])
                self.assertEqual(record["algorithmLoop"]["completedSteps"], 0)
            finally:
                thread_release.set()
            await stop
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)

    async def test_sensor_loop_requires_journal_and_stops_after_a_durable_checkpoint_failure(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        archive = self.manager._gateway_archive
        self.manager._gateway_archive = None
        with self.assertRaises(HTTPException) as error:
            await self.manager.start_algorithm_loop(record["id"], 3)
        self.assertIn("native replay journal", error.exception.detail)
        self.assertEqual(self.provider_calls, ["initialize", "start"])
        self.manager._gateway_archive = archive
        write = carla_run_archive.write_replay_json
        def fail_second_frame(path, value):
            if path.name.startswith("frame-") and value["recordedFrame"]["frame"] == 103:
                raise OSError("isolated disk failure")
            write(path, value)
        with patch.object(carla_run_archive, "write_replay_json", side_effect=fail_second_frame), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 3)
            await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        loop = record["algorithmLoop"]
        self.assertEqual((loop["completedSteps"], loop["checkpointFailures"]), (2, 1))
        self.assertIn("missing its durable replay checkpoint", loop["lastError"])
        self.assertIn("evidence incomplete", record["replayNote"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        replay = self.replay.load(record["runId"])
        self.assertEqual([frame["frameId"] for frame in replay["frames"]], [102])
        self.assertEqual(replay["gaps"][0]["fromFrameId"], 103)
        self.assertEqual(replay["recording"]["sensorAlgorithmCoverage"]["missingFrames"], 1)

    async def test_stop_publication_failure_disqualifies_timing_but_preserves_stop_and_recovery(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        archive = self.manager._gateway_archive
        with patch.object(self.replay, "save", side_effect=OSError("publication failure")), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((record["state"], loop["state"], loop["completedSteps"]), ("STOPPED", "stopped", 2))
        self.assertEqual(loop["checkpointFailures"], 0)
        self.assertIn("without a published", loop["lastError"])
        self.assertTrue((archive.directory / "stop.json").exists())
        carla_run_archive.recover_carla_archives(self.replay)
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 2)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])

    async def test_missing_checkpoint_at_stop_cannot_pass_timing_with_complete_step_count(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        archive = self.manager._gateway_archive
        finish = archive.finish

        def lose_middle_frame(*args, **kwargs):
            sorted(archive.directory.glob("frame-*.json"))[1].unlink()
            return finish(*args, **kwargs)

        with patch.object(archive, "finish", side_effect=lose_middle_frame), self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 3)
            await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 3)
        self.assertIn("incomplete CARLA replay", record["algorithmLoop"]["lastError"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 2)
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls.count("stop"), 1)

    async def test_resumed_batch_checks_all_confirmed_frames_across_pause(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        await self.manager.gateway_action("advance", {})
        await self.manager.pause_run()
        await self.manager.resume_run()
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 2)
        self.assertIsNone(record["algorithmLoop"]["lastError"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 3)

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
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.stop_run()
        posts = len([row for row in self.wire.calls if row[0] == "POST"])
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(self.provider_calls.count("stop"), 1)
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(posts, len([row for row in self.wire.calls if row[0] == "POST"]))
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(record["gatewayExecution"]["lease"])

    async def test_raw_archive_is_published_from_reconciled_stop_even_without_ego_checkpoint(self):
        self.raw_sensor_fixture = True
        record = await self.initialized()
        await self.manager.start_run({})
        await self.manager.gateway_action("advance", {})
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.stop_run()
        self.replay.save.assert_not_called()
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls.count("stop"), 1)
        self.auto_evaluate.assert_awaited_once()
        page = (await main.get_replay(record["runId"], fromFrame=0, toFrame=0))["data"]
        self.assertEqual(page["frames"], [])
        self.assertEqual(page["gaps"][0]["fromFrameId"], page["gaps"][0]["toFrameId"])
        self.assertEqual(page["recording"]["rawSensorArchive"], record["rawSensorArchive"])
        self.assertEqual(page["recording"]["rawSensorArchive"]["sensors"][0]["sampleCount"], 1)
        self.assertTrue(page["recording"]["rawSensors"])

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
