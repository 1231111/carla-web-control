"""Actual ASGI controller/service/kernel/gate integration, with no listeners."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import uuid

from fastapi import FastAPI

from backend.application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied, ExecutionRolledBack, TRANSITIONS
from backend.application.runtime.execution_service import ExecutionService
from backend.application.runtime.mutation_gate import MutationDenied, MutationGate
from backend.application.runtime.raw_sensor_archive import RawSensorArchive
from backend.interfaces.http.engine_execution_controller import create_engine_execution_router
from backend.test_execution_kernel import session, binding

KEY = "isolated-test-credential-32-chars-only"


async def request(app, method, path, value=None, *, key=KEY, raw=None, binary=False):
    messages = []
    payload = raw if raw is not None else json.dumps(value).encode() if value is not None else b""
    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}
    async def send(message):
        messages.append(message)
    headers = [] if key is None else [(b"x-aistar-execution-key", key.encode())]
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "headers": headers, "client": ("isolated", 1), "server": ("isolated", 80)}, receive, send)
    response = next(item for item in messages if item["type"] == "http.response.start")
    body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
    if binary:
        return response["status"], dict(response["headers"]), body
    return response["status"], json.loads(body)


class Provider:
    has_active_settings = False
    def __init__(self):
        self.calls, self.block = [], False
        self.entered, self.resume = threading.Event(), threading.Event()
        self.failure = None
    def capabilities(self):
        return {"runLifecycle": True, "pause": True, "synchronousStep": True}
    def capture_scene(self, scene_id, name):
        return {"snapshot": {"sceneId": scene_id, "metadata": {"name": name}},
            "profileHash": "a" * 64, "observedAt": 123., "limitations": []}
    def execute(self, *, binding, action, payload, guard):
        self.entered.set()
        if self.block:
            self.resume.wait(2)
        guard()
        if self.failure:
            raise self.failure
        self.calls.append(action)
        self.has_active_settings = action != "stop"
        return {"state": TRANSITIONS[action][1], "frame": 100 + len(self.calls), "simulationTime": 50. + len(self.calls) * .05}


class ExecutionServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.data, self.provider = session(), Provider()
        self.source = deepcopy(self.data["source"])
        self.gate = MutationGate(lambda: self.source)
        self.service = ExecutionService(lambda: self.data, self.provider, self.gate, enabled=True)
        self.app = FastAPI()
        self.app.include_router(create_engine_execution_router(self.service, execution_key=KEY, enabled=True))
        self.bound = binding(self.data)
        self.prefix = "/api/engine/execution"

    async def post(self, path, body):
        status, value = await request(self.app, "POST", self.prefix + path, body)
        self.assertEqual(status, 200, value)
        return value

    async def acquire(self):
        self.claim = {"requestId": str(uuid.uuid4()), "binding": self.bound, "ttl": 30.}
        value = await self.post("/lease", self.claim)
        self.assertEqual(value["status"], "succeeded", value)
        self.lease = value["lease"]
        return value

    async def test_renew_copies_one_snapshot_and_keeps_immutable_replay(self):
        await self.acquire()
        body = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"],
                "fence": self.lease["fence"], "ttl": 30.}
        kernel = self.service.kernel
        with patch.object(kernel, "snapshot", wraps=kernel.snapshot) as snapshot:
            reply = self.service.renew(body)
            self.assertEqual(reply["status"], "succeeded")
            self.assertEqual(snapshot.call_count, 1)
            reply["lease"]["binding"]["sensors"].clear()
            self.assertEqual(self.service.renew(body)["lease"]["binding"], self.bound)
            self.assertEqual(snapshot.call_count, 1)

    async def test_version_switch_cannot_interrupt_run_and_blocks_new_world_writes(self):
        body = {"requestId": str(uuid.uuid4())}
        path = self.prefix + "/reserve-version-switch"
        self.assertEqual((await request(self.app, "POST", path, body, key=None))[0], 401)
        self.assertEqual((await request(self.app, "POST", path, {"requestId": "bad"}))[0], 400)
        with self.gate.legacy():
            self.assertEqual((await request(self.app, "POST", path, body))[0], 409)
        await self.acquire()
        self.assertEqual((await request(self.app, "POST", path, body))[0], 409)
        await self.post("/lease/release", {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"],
                                         "fence": self.lease["fence"]})
        status, response = await request(self.app, "POST", path, body)
        self.assertEqual((status, response["ownerId"]), (200, "version-switch/" + body["requestId"]))
        with self.assertRaises(MutationDenied):
            with self.gate.legacy():
                pass
        rejected = await self.post("/lease", {"requestId": str(uuid.uuid4()), "binding": self.bound, "ttl": 30.})
        self.assertEqual((rejected["status"], rejected["code"]), ("rejected", "mutation_busy"))

    def command(self, action, deadline=1.):
        return {"commandId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"],
            "binding": deepcopy(self.bound), "action": action, "expectedState": self.service.status()["lease"]["phase"],
            "deadlineAt": time.time() + deadline, "payload": {}}

    async def test_controller_default_disabled_auth_and_bounded_json(self):
        app = FastAPI()
        app.include_router(create_engine_execution_router(self.service, execution_key=KEY, enabled=False))
        self.assertEqual((await request(app, "GET", self.prefix + "/status"))[0], 503)
        for invalid_key in ("short", "汉" * 32, " " * 32, "x" * 4097):
            app = FastAPI()
            app.include_router(create_engine_execution_router(self.service, execution_key=invalid_key, enabled=True))
            self.assertEqual((await request(app, "GET", self.prefix + "/status", key=None))[0], 503)
        for key in (None, "bad"):
            self.assertEqual((await request(self.app, "GET", self.prefix + "/status", key=key))[0], 401)
        for raw in (b'{"x":NaN}', b'{"x":1,"x":2}', b'[]'):
            self.assertEqual((await request(self.app, "POST", self.prefix + "/lease", raw=raw))[0], 400)
        self.assertEqual((await request(self.app, "POST", self.prefix + "/lease", raw=b" " * 65537))[0], 413)
        self.assertIsNone(self.service.status()["lease"])
        self.assertFalse(self.gate.snapshot()["owned"])

    async def test_raw_download_checks_auth_index_and_native_binary_integrity(self):
        with TemporaryDirectory() as directory:
            archive = RawSensorArchive(directory)
            run = str(uuid.uuid4())
            source = {"worldId": "481", "egoId": 4, "cameraId": None}
            ids = {"kind": "lidar", "sensorId": 5, "parentId": 4, "generation": 1}
            self.assertTrue(archive.begin({"runId": run, "runRecordId": str(uuid.uuid4()),
                "gatewayId": str(uuid.uuid4()), "source": source, "sensors": [ids]},
                100, step_seconds=.05, sensor_ticks={"lidar": 0}))
            payload = bytes(range(16))
            sha = hashlib.sha256(payload).hexdigest()
            self.assertTrue(archive.ingest("lidar", ("481", 5, 4, 1), 101, 5.05, payload,
                                           {"format": "carla-lidar-xyzi-f32le"}))
            archive.confirm(101)
            self.assertEqual(archive.finish()["status"], "complete")
            app = FastAPI()
            app.include_router(create_engine_execution_router(self.service, execution_key=KEY, enabled=True, raw_archive=archive))
            path = self.prefix + f"/raw-sensors/{run}/lidar"
            self.assertEqual((await request(app, "GET", path + "/101", key=None))[0], 401)
            self.assertEqual((await request(app, "GET", path.replace(run, "bad") + "/101"))[0], 400)
            index_status, index = await request(app, "GET", path)
            self.assertEqual((index_status, index["total"], index["samples"][0]["sha256"]), (200, 1, sha))
            status, headers, body = await request(app, "GET", path + "/101", binary=True)
            self.assertEqual((status, headers[b"x-aistar-sha256"], body), (200, sha.encode(), payload))
            self.assertEqual((await request(app, "GET", path + "/100"))[0], 404)
            packet = next((Path(directory) / run).glob("*.packet"))
            packet.write_bytes(packet.read_bytes()[:-1] + b"\x00")
            self.assertEqual((await request(app, "GET", path + "/101"))[0], 503)

    async def test_actual_route_lifecycle_idempotency_gate_and_release(self):
        acquired = await self.acquire()
        self.assertEqual(await self.post("/lease", self.claim), acquired)
        self.assertEqual((await request(self.app, "GET", self.prefix + "/lease-request/" + self.claim["requestId"]))[1], acquired)
        with self.assertRaises(MutationDenied):
            with self.gate.legacy():
                self.fail("A legacy writer entered leased execution")
        for action in ("initialize", "start", "advance", "pause", "step", "resume", "stop"):
            command = self.command(action)
            result = await self.post("/command", command)
            self.assertEqual(result["status"], "succeeded", result)
            status_code, checked = await request(self.app, "GET", self.prefix + "/status")
            self.assertEqual(status_code, 200)
            self.assertIs(checked["providerCapabilities"]["confirmedCommandLease"], True)
            self.assertIs(checked["inFlight"], False)
            confirmation = result["leaseConfirmation"]
            self.assertEqual(set(confirmation), {"leaseId", "fence", "binding", "phase", "remainingMs",
                                                 "invalidReason", "recoveryRequired"})
            self.assertEqual({key: value for key, value in confirmation.items() if key != "remainingMs"},
                             {key: checked["lease"][key] for key in confirmation if key != "remainingMs"})
            self.assertGreaterEqual(confirmation["remainingMs"], checked["lease"]["remainingMs"])
            replay = await self.post("/command", command)
            self.assertEqual(replay["result"], result["result"])
            self.assertEqual(replay["leaseConfirmation"], confirmation)
            self.assertTrue(replay["replayed"])
        self.assertEqual(self.provider.calls, ["initialize", "start", "advance", "pause", "step", "resume", "stop"])
        release = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]}
        self.assertEqual((await self.post("/lease/release", release))["status"], "succeeded")
        self.assertIsNone(self.service.status()["lease"])
        with self.gate.legacy():
            pass

    async def test_explicit_capture_verifies_source_without_claiming_or_writing(self):
        body = {"sceneId": str(uuid.uuid4()), "name": "Native capture",
            "expectedGateway": {key: self.data[key] for key in ("gatewayId", "source", "sensors")}}
        value = await self.post("/capture", body)
        self.assertEqual(value["snapshot"]["sceneId"], body["sceneId"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertFalse(self.gate.snapshot()["owned"])
        self.assertEqual(self.provider.calls, [])
        body["expectedGateway"] = deepcopy(body["expectedGateway"])
        body["expectedGateway"]["source"]["worldId"] = "99"
        self.assertEqual((await request(self.app, "POST", self.prefix + "/capture", body))[0], 409)

    async def test_cancelled_capture_retains_single_native_read_slot_until_worker_finishes(self):
        entered, resume = threading.Event(), threading.Event()
        calls = []
        original = self.provider.capture_scene
        def blocked(scene_id, name):
            calls.append(scene_id); entered.set()
            if not resume.wait(2):
                raise RuntimeError("Isolated test did not release its capture")
            return original(scene_id, name)
        self.provider.capture_scene = blocked
        body = {"sceneId": str(uuid.uuid4()), "name": "Bounded capture",
            "expectedGateway": {key: self.data[key] for key in ("gatewayId", "source", "sensors")}}
        task = asyncio.create_task(request(self.app, "POST", self.prefix + "/capture", body))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual((await request(self.app, "POST", self.prefix + "/capture", body))[0], 409)
            self.assertEqual(len(calls), 1)
            self.assertGreater(self.gate.snapshot()["legacyInFlight"], 0)
        finally:
            resume.set()
            for _ in range(100):
                if self.gate.snapshot()["legacyInFlight"] == 0:
                    break
                await asyncio.sleep(.005)
        self.assertEqual(self.gate.snapshot()["legacyInFlight"], 0)
        body["expectedGateway"] = {key: self.data[key] for key in ("gatewayId", "source", "sensors")}
        await self.acquire()
        # A read that traverses native handles cannot race a leased mutation.
        with self.assertRaises(MutationDenied):
            self.service.capture(body)
        self.assertEqual((await request(self.app, "POST", self.prefix + "/capture", body))[0], 409)

    async def test_claim_conflicts_with_actual_legacy_operation_and_failed_acquire_rolls_back(self):
        with self.gate.legacy():
            claim = {"requestId": str(uuid.uuid4()), "binding": self.bound, "ttl": 30.}
            self.assertEqual((await self.post("/lease", claim))["status"], "rejected")
        claim["requestId"] = str(uuid.uuid4()); claim["binding"] = {**self.bound, "sceneSnapshotHash": "bad"}
        result = await self.post("/lease", claim)
        self.assertEqual((result["status"], result["code"]), ("rejected", "invalid_binding"))
        self.assertFalse(self.gate.snapshot()["owned"])
        self.assertEqual((await self.post("/lease", claim)), result)
        await self.acquire()

    async def test_unknown_native_operation_keeps_ownership_until_actual_completion(self):
        await self.acquire()
        self.provider.block = True
        command = self.command("initialize", .03)
        result = await self.post("/command", command)
        self.assertEqual(result["status"], "unknown")
        self.assertNotIn("leaseConfirmation", result)
        self.assertTrue(self.service.status()["inFlight"])
        with self.assertRaises(MutationDenied):
            with self.gate.legacy(): pass
        self.provider.resume.set()
        for _ in range(100):
            if not self.service.status()["inFlight"]:
                break
            await asyncio.sleep(.005)
        status, receipt = await request(self.app, "GET", self.prefix + "/receipt/" + command["commandId"])
        self.assertEqual(status, 200)
        self.assertEqual(receipt["status"], "unknown")
        self.assertNotIn("leaseConfirmation", receipt)
        self.assertTrue(self.gate.snapshot()["owned"])
        self.assertEqual(self.provider.calls, [])  # Actual write guard rejected after deadline.

    async def test_known_prewrite_rejection_preserves_leased_state_and_evidence(self):
        await self.acquire()
        error = ExecutionNotApplied("scene_preparation_failed", "fixture mismatch")
        error.preparation = {"preparationReady": False, "checks": [{"field": "map.mapId", "status": "mismatch"}]}
        self.provider.failure = error
        result = await self.post("/command", self.command("initialize"))
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("leaseConfirmation", result)
        self.assertFalse(result["result"]["preparation"]["preparationReady"])
        self.assertEqual(self.service.status()["lease"]["phase"], "LEASED")

    async def test_source_change_and_ready_settings_cannot_release_or_rewrite(self):
        await self.acquire()
        self.assertEqual((await self.post("/command", self.command("initialize")))["status"], "succeeded")
        release = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]}
        self.assertEqual((await self.post("/lease/release", release))["code"], "stop_required")
        self.data["source"]["egoId"] = 99
        self.assertEqual((await self.post("/command", self.command("start")))["status"], "rejected")
        self.assertTrue(self.gate.snapshot()["owned"])

    async def test_ledger_capacity_is_bounded_and_keeps_one_release_slot(self):
        self.service._capacity = 3
        await self.acquire()
        renew = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"], "ttl": 30.}
        self.assertEqual((await self.post("/lease/renew", renew))["status"], "succeeded")
        renew["requestId"] = str(uuid.uuid4())
        self.assertEqual((await request(self.app, "POST", self.prefix + "/lease/renew", renew))[0], 503)
        release = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]}
        self.assertEqual((await self.post("/lease/release", release))["status"], "succeeded")
        self.assertEqual(self.service.status()["requestCount"], 3)

    async def test_rejected_command_id_cannot_later_execute_after_state_changes(self):
        await self.acquire()
        command = self.command("start")
        command["expectedState"] = "READY"
        first = await self.post("/command", command)
        self.assertEqual((first["status"], first["code"]), ("rejected", "illegal_state"))
        self.assertEqual((await request(self.app, "GET", self.prefix + "/receipt/" + command["commandId"]))[1], first)
        await self.post("/command", self.command("initialize"))
        second = await self.post("/command", command)
        self.assertEqual((second["status"], second["code"]), ("rejected", "illegal_state"))
        self.assertTrue(second["replayed"])
        self.assertEqual(self.provider.calls, ["initialize"])
        command["deadlineAt"] += .01
        self.assertEqual((await request(self.app, "POST", self.prefix + "/command", command))[0], 409)

    async def test_owner_release_failure_keeps_kernel_lease_for_explicit_retry(self):
        await self.acquire()
        original = self.gate.release
        def denied(ticket):
            raise MutationDenied("mutation_busy", "isolated safety race")
        self.gate.release = denied
        release = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]}
        self.assertEqual((await self.post("/lease/release", release))["code"], "mutation_busy")
        self.assertEqual(self.service.status()["lease"]["leaseId"], self.lease["leaseId"])
        self.assertTrue(self.gate.snapshot()["owned"])
        self.gate.release = original
        release["requestId"] = str(uuid.uuid4())
        self.assertEqual((await self.post("/lease/release", release))["status"], "succeeded")
        self.assertIsNone(self.service.status()["lease"])
        self.assertFalse(self.gate.snapshot()["owned"])

    async def test_command_ledger_reserves_capacity_for_current_owner_valid_stop(self):
        self.service._command_capacity = 2
        self.service.kernel._capacity = 2
        self.service._capacity = 3
        await self.acquire()
        renew = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"], "ttl": 30.}
        self.assertEqual((await self.post("/lease/renew", renew))["status"], "succeeded")
        initialized = self.command("initialize")
        self.assertEqual((await self.post("/command", initialized))["status"], "succeeded")
        self.assertEqual((await request(self.app, "POST", self.prefix + "/command", self.command("start")))[0], 503)
        invalid_stop = self.command("stop"); invalid_stop["binding"]["runId"] = "different-run"
        self.assertEqual((await request(self.app, "POST", self.prefix + "/command", invalid_stop))[0], 503)
        stopped = await self.post("/command", self.command("stop"))
        self.assertEqual(stopped["status"], "succeeded")
        self.assertEqual(self.service.status()["commandCount"], 2)
        self.assertEqual(self.service.status()["receiptCount"], 2)
        self.assertEqual(stopped["leaseConfirmation"]["phase"], "STOPPED")
        self.assertEqual((await self.post("/command", initialized))["status"], "succeeded")
        release = {"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]}
        self.assertEqual((await self.post("/lease/release", release))["status"], "succeeded")
        self.assertEqual(self.service.status()["requestCount"], 3)
        self.assertFalse(self.gate.snapshot()["owned"])

    async def test_busy_stop_cannot_spend_the_last_slot_while_an_advance_is_in_flight(self):
        self.service._command_capacity = self.service.kernel._capacity = 4
        await self.acquire()
        for action in ("initialize", "start"):
            await self.post("/command", self.command(action))
        self.provider.entered.clear()
        self.provider.block = True
        advance = asyncio.create_task(self.post("/command", self.command("advance")))
        try:
            self.assertTrue(await asyncio.to_thread(self.provider.entered.wait, 1.))
            busy = self.command("stop")
            status, _ = await request(self.app, "POST", self.prefix + "/command", busy)
            self.assertEqual(status, 503)
            self.assertIsNone(self.service.receipt(busy["commandId"]))
            self.assertEqual(self.service.status()["commandCount"], 3)
        finally:
            self.provider.resume.set()
            await advance
        stop = self.command("stop")
        self.assertEqual((await self.post("/command", stop))["status"], "succeeded")
        self.assertTrue((await self.post("/command", stop))["replayed"])
        self.assertEqual(self.provider.calls, ["initialize", "start", "advance", "stop"])

    async def test_final_slot_requires_full_stop_admission_before_recording_any_id(self):
        self.service._command_capacity = self.service.kernel._capacity = 2
        await self.acquire()
        await self.post("/command", self.command("initialize"))
        invalid_identity = self.command("stop")
        invalid_identity["binding"]["sensors"][0]["generation"] = 3.0
        for stop in (self.command("stop", -1.), self.command("stop", 11.),
                     {**self.command("stop"), "unexpected": True}, invalid_identity):
            with self.subTest(stop=stop):
                status, _ = await request(self.app, "POST", self.prefix + "/command", stop)
                self.assertEqual(status, 503)
                self.assertIsNone(self.service.receipt(stop["commandId"]))
                self.assertEqual(self.service.status()["commandCount"], 1)
                self.assertEqual(self.service.status()["receiptCount"], 1)
        self.assertEqual((await self.post("/command", self.command("stop")))["status"], "succeeded")
        self.assertEqual(self.provider.calls, ["initialize", "stop"])


class LeaseLedgerRegressionTests(unittest.IsolatedAsyncioTestCase):
    """Real gate, execution ledger and worker with an isolated synchronous provider."""
    setUp = ExecutionServiceTests.setUp
    acquire = ExecutionServiceTests.acquire
    command = ExecutionServiceTests.command
    post = ExecutionServiceTests.post

    def ordered_id(self):
        # Distinct RFC 9562 timestamps, independent of wall-clock resolution.
        self.sequence = getattr(self, "sequence", 0) + 1
        return str(uuid.UUID(int=(self.sequence << 80) | (7 << 76) | (2 << 62)))

    def owner(self, **kw):
        return {"requestId": self.ordered_id(), "leaseId": self.lease["leaseId"],
                "fence": self.lease["fence"], **kw}

    async def test_p01_first_152_failed_preparation_and_repeated_240_step_generations(self):
        self.service.kernel._capacity = 512
        completed = []
        for run, steps in enumerate((152, 0, 240, 240, 240, 240, 240)):
            self.bound["runId"] = str(uuid.uuid4())
            claim = {"requestId": self.ordered_id(), "binding": self.bound, "ttl": 30.}
            self.lease = self.service.lease(claim)["lease"]
            if not steps:
                self.provider.failure = ExecutionNotApplied("brake_preparation_rolled_back", "injected")
                refused = await self.service.command(self.command("initialize"))
                self.assertEqual(refused["code"], "brake_preparation_rolled_back")
                self.provider.failure = None
            else:
                for stage in ("initialize", "start"):
                    self.assertEqual((await self.service.command(self.command(stage)))["status"], "succeeded")
                    self.assertEqual(self.service.renew(self.owner(ttl=30.))["status"], "succeeded")
                for index in range(steps):
                    renewal = self.owner(ttl=30.)
                    status, receipt = await request(self.app, "POST", self.prefix + "/lease/renew", renewal)
                    self.assertEqual(status, 200, (run, index, self.service.status()["requestCount"], receipt))
                    self.assertEqual(receipt["status"], "succeeded")
                    self.assertEqual((await self.service.command(self.command("advance")))["status"], "succeeded")
                self.assertEqual((await self.service.command(self.command("stop")))["status"], "succeeded")
            self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
            state = self.service.status()
            self.assertIsNone(state["lease"])
            self.assertFalse(state["mutationGate"]["owned"])
            self.assertFalse(state["inFlight"])
            completed.append((state["requestCount"], state["commandCount"], state["receiptCount"]))
        self.assertEqual(completed[-5:], [(244, 243, 243)] * 5)
        self.assertEqual(state["requestEvictions"], sum(i[0] for i in completed[:-1]))
        self.assertEqual(state["commandEvictions"], sum(i[1] for i in completed[:-1]))
        self.assertEqual(state["legacyAcquireCount"], 0)

    async def test_p01_far_future_id_cannot_poison_replay_window(self):
        await self.acquire()
        forged = self.owner(ttl=30., requestId="ffffffff-ffff-7000-8000-000000000000")
        with self.assertRaises(ExecutionError) as caught:
            self.service.renew(forged)
        self.assertEqual(caught.exception.code, "invalid_request")
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
        claim = {**self.claim, "requestId": self.ordered_id()}
        self.assertEqual(self.service.lease(claim)["status"], "succeeded")

    async def test_p03_stop_and_release_repeated_intent_never_writes_twice(self):
        await self.acquire()
        await self.service.command(self.command("initialize"))
        stop = self.command("stop")
        done = await self.service.command(stop)
        for released in (False, True):
            if released:
                self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
                repeated = self.owner()
                second = self.service.release(repeated)
                self.assertEqual(second["status"], "succeeded")
                self.assertEqual(self.service.lease_request(repeated["requestId"]), second)
            again = await self.service.command({**stop, "commandId": str(uuid.uuid4())})
            self.assertTrue(again["replayed"])
            self.assertEqual(again["result"], done["result"])
            self.assertEqual(self.service.receipt(again["commandId"]), again)
            forbidden = await self.service.command({**stop, "commandId": str(uuid.uuid4()), "fence": 99})
            self.assertEqual(forbidden["status"], "rejected")
        self.assertEqual(self.provider.calls, ["initialize", "stop"])

    async def test_p03_restart_during_renew_and_restore_quarantines_owner_across_processes(self):
        with TemporaryDirectory() as directory:
            owner = Path(directory) / "owner.json"
            self.service = ExecutionService(lambda: self.data, self.provider, self.gate, enabled=True,
                                            owner_file=owner)
            claim = {"requestId": self.ordered_id(), "binding": self.bound, "ttl": 30.}
            self.lease = self.service.lease(claim)["lease"]
            self.assertTrue(owner.is_file())
            await self.service.command(self.command("initialize"))
            renewal = self.owner(ttl=30.)
            self.service.renew(renewal)  # lose the response before the manager receives it
            for event in ("renew", "restore"):
                if event == "restore":
                    self.provider.entered.clear()
                    self.provider.block = True
                    task = asyncio.create_task(self.service.command(self.command("stop")))
                    self.assertTrue(await asyncio.to_thread(self.provider.entered.wait, 1.))
                try:
                    fresh_gate = MutationGate(lambda: self.source)
                    restarted = ExecutionService(lambda: self.data, Provider(), fresh_gate,
                                                 enabled=True, owner_file=owner)
                    report = restarted.status()["unreconciledOwner"]
                    self.assertEqual(report["leaseId"], self.lease["leaseId"])
                    self.assertEqual(report["fence"], self.lease["fence"])
                    self.assertEqual(report["binding"]["source"], self.bound["source"])
                    self.assertIsNone(restarted.status()["lease"])
                    with self.assertRaises(ExecutionError) as blocked:
                        restarted.lease({**claim, "requestId": self.ordered_id()})
                    self.assertEqual(blocked.exception.code, "reconciliation_required")
                    with self.assertRaises(MutationDenied):
                        with fresh_gate.legacy():
                            self.fail("No legacy write may replace unfinished ownership")
                finally:
                    if event == "restore":
                        self.provider.resume.set()
                        await task
            self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
            self.assertFalse(owner.exists())
            clean = ExecutionService(lambda: self.data, Provider(), MutationGate(lambda: self.source),
                                     enabled=True, owner_file=owner)
            self.assertIsNone(clean.status()["unreconciledOwner"])

    async def test_p01_failed_release_cannot_consume_reserve_or_reexecute_on_replay(self):
        self.service._capacity = 3
        await self.acquire()
        self.service.renew(self.owner(ttl=30.))
        release = self.owner()
        original = self.gate.release
        def deny(ticket):
            raise MutationDenied("mutation_busy", "simulated active writer")
        self.gate.release = deny
        first = self.service.release(release)
        self.gate.release = original
        self.assertEqual(first["status"], "rejected")
        self.assertEqual(first, self.service.release(release))
        self.assertTrue(self.gate.snapshot()["owned"])
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
        self.assertLessEqual(self.service.status()["requestCount"], 3)

    async def test_p01_rejected_invalid_owner_does_not_poison_the_next_claim(self):
        bad = {"requestId": self.ordered_id(), "binding": {}, "ttl": 30.}
        self.assertEqual(self.service.lease(bad)["code"], "invalid_binding")
        await self.acquire()
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p03_corrupt_or_replaced_marker_never_grants_or_releases_ownership(self):
        with TemporaryDirectory() as directory:
            owner = Path(directory) / "owner.json"
            self.service = ExecutionService(lambda: self.data, self.provider, self.gate, enabled=True,
                                            owner_file=owner)
            claim = {"requestId": self.ordered_id(), "binding": self.bound, "ttl": 30.}
            self.lease = self.service.lease(claim)["lease"]
            original = owner.read_bytes()
            invalid = {"requestId": "x", "leaseId": "x", "binding": {}, "fence": -1}
            owner.write_text(json.dumps(invalid))
            self.assertEqual(self.service.release(self.owner())["code"], "owner_record_changed")
            self.assertTrue(self.gate.snapshot()["owned"])
            with self.assertLogs(level="ERROR"):
                restarted = ExecutionService(lambda: self.data, Provider(), MutationGate(lambda: self.source),
                                             enabled=True, owner_file=owner)
            self.assertEqual(restarted.status()["unreconciledOwner"], {"code": "invalid_owner_record"})
            owner.write_bytes(original)
            self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p01_legacy_claim_budget_does_not_block_ordered_acquire_or_release(self):
        self.service._capacity = 3
        for _ in range(3):
            await self.acquire()
            self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
        with self.assertRaises(ExecutionError) as caught:
            self.service.lease({**self.claim, "requestId": str(uuid.uuid4())})
        self.assertEqual(caught.exception.code, "request_capacity")
        self.lease = self.service.lease({**self.claim, "requestId": self.ordered_id()})["lease"]
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
        self.assertEqual(self.service.status()["legacyAcquireCount"], 3)

    async def test_p03_changed_source_blocks_release_without_deleting_owner(self):
        await self.acquire()
        self.data["source"]["worldId"] = "321"
        self.assertEqual(self.service.release(self.owner())["code"], "source_changed")
        self.assertTrue(self.gate.snapshot()["owned"])
        self.data["source"]["worldId"] = self.source["worldId"]
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p03_evicted_renewal_cannot_claim_missing_and_trigger_stop(self):
        self.service._capacity = 4
        await self.acquire()
        await self.service.command(self.command("initialize"))
        old = self.owner(ttl=30.)
        self.service.renew(old)
        for _ in range(4):
            self.service.renew(self.owner(ttl=30.))
        stop = self.command("stop")
        stop["payload"] = {"reconcileRenewId": old["requestId"]}
        result = await self.service.command(stop)
        self.assertEqual(result["code"], "receipt_expired")
        self.assertEqual(self.provider.calls, ["initialize"])
        await self.service.command(self.command("stop"))
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p01_unauthorized_traffic_cannot_retire_a_renewal_or_hide_a_known_outcome(self):
        self.service._capacity = 3
        self.service._command_capacity = 2
        await self.acquire()
        await self.service.command(self.command("initialize"))
        known = self.owner(ttl=30.)
        confirmed = self.service.renew(known)
        with self.assertRaises(ExecutionError) as refused:
            self.service.renew(self.owner(ttl=30., fence=99))
        self.assertEqual(refused.exception.code, "request_capacity")
        self.assertEqual(self.service.lease_request(known["requestId"]), confirmed)
        stop = self.command("stop")
        stop["payload"] = {"reconcileRenewId": known["requestId"]}
        result = await self.service.command(stop)
        self.assertEqual(result["code"], "renew_receipt_exists")
        self.assertEqual(self.service.status()["commandCount"], 1)
        self.assertEqual((await self.service.command(self.command("stop")))["status"], "succeeded")
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p01_ordered_renewals_reclaim_only_settled_ids_and_reject_replay(self):
        self.service._capacity = 6
        await self.acquire()
        first = self.owner(ttl=30.)
        with self.assertLogs(level="WARNING") as messages:
            self.service.renew(first)
            for _ in range(16):
                last = self.owner(ttl=30.)
                result = self.service.renew(last)
                self.assertEqual(result["status"], "succeeded")
        self.assertIn("request", " ".join(messages.output))
        self.assertGreater(self.service.status()["requestEvictions"], 0)
        self.assertLess(self.service.status()["requestCount"], 6)
        self.assertEqual(self.service.renew(last), result)
        with self.assertRaises(ExecutionError) as caught:
            self.service.renew(first)
        self.assertEqual(caught.exception.code, "receipt_expired")
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p01_released_generation_cannot_be_resurrected_by_reordered_requests(self):
        for ordered in (False, True):
            claim = {"requestId": self.ordered_id() if ordered else str(uuid.uuid4()),
                     "binding": self.bound, "ttl": 30.}
            self.lease = self.service.lease(claim)["lease"]
            old = self.owner(ttl=30.)
            self.service.renew(old)
            old_init = self.command("initialize")
            await self.service.command(old_init)
            await self.service.command(self.command("stop"))
            released = self.owner()
            result = self.service.release(released)
            self.assertEqual(self.service.release(released), result)
            await self.acquire()
            self.assertEqual(self.service.release(self.owner())["status"], "succeeded")
            for f, body in ((self.service.lease, claim), (self.service.renew, old),
                            (self.service.release, released)):
                with self.assertRaises(ExecutionError) as caught:
                    f(body)
                self.assertEqual(caught.exception.code, "receipt_expired")
            retired = await self.service.command(old_init)
            self.assertEqual(retired["status"], "rejected")
            self.assertEqual(retired["code"], "receipt_expired")
            self.assertFalse(self.service.status()["mutationGate"]["owned"])

    async def test_p03_missing_renew_barrier_preserves_command_identity_and_stop_ownership(self):
        await self.acquire()
        await self.service.command(self.command("initialize"))
        known = self.owner(ttl=30.)
        self.service.renew(known)
        collision = self.command("stop")
        collision["payload"] = {"reconcileRenewId": known["requestId"]}
        self.assertEqual((await self.service.command(collision))["code"], "renew_receipt_exists")
        renewal = self.owner(ttl=30.)
        stop = self.command("stop")
        stop["payload"] = {"reconcileRenewId": renewal["requestId"]}
        for field, bad in (("fence", stop["fence"] + 1), ("leaseId", str(uuid.uuid4())),
                           ("binding", {**self.bound, "runId": "forged"})):
            refused = await self.service.command({**stop, field: bad, "commandId": str(uuid.uuid4())})
            self.assertEqual(refused["code"], "binding_mismatch")
        self.provider.entered.clear()
        self.provider.block = True
        task = asyncio.create_task(self.service.command(stop))
        try:
            self.assertTrue(await asyncio.to_thread(self.provider.entered.wait, 1.))
            self.assertEqual(self.service.renew(renewal)["status"], "rejected")
            self.assertEqual(self.service.lease({**self.claim, "requestId": str(uuid.uuid4())})["code"],
                             "lease_conflict")
            self.assertEqual((await self.service.command(stop))["status"], "pending")
            raced = await self.service.command({**stop, "commandId": str(uuid.uuid4()), "payload": {}})
            self.assertEqual(raced["code"], "busy")
        finally:
            self.provider.resume.set()
            result = await task
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue((await self.service.command(stop))["replayed"])
        with self.assertRaises(ExecutionError):
            await self.service.command({**stop, "payload": {}})
        self.assertEqual(self.service.renew(self.owner(ttl=30.))["status"], "rejected")
        self.assertEqual(self.provider.calls, ["initialize", "stop"])
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p01_concurrent_duplicates_are_linearizable_and_restart_rejects_old_identity(self):
        await self.acquire()
        renew = self.owner(ttl=30.)
        calls = [asyncio.to_thread(self.service.renew, renew) for _ in range(12)]
        results = await asyncio.gather(*calls)
        self.assertEqual(results, [results[0]] * 12)
        self.assertEqual(self.service.status()["requestCount"], 2)
        old_gateway = self.data["gatewayId"]
        self.data["gatewayId"] = str(uuid.uuid4())
        fresh = ExecutionService(lambda: self.data, self.provider, self.gate, enabled=True)
        self.assertEqual(fresh.renew(renew)["status"], "rejected")
        self.assertEqual(fresh.lease(self.claim)["status"], "rejected")
        self.data["gatewayId"] = old_gateway
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")

    async def test_p04_preparation_details_survive_compensated_dynamics_receipt(self):
        await self.acquire()
        failure = ExecutionRolledBack({"state": "restored"})
        failure.preparation = {"checks": [{"field": "speed", "expected": 0, "actual": 3}]}
        self.provider.failure = failure
        cmd = self.command("initialize")
        result = await self.service.command(cmd)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["result"]["dynamicsReceipt"], failure.receipt)
        self.assertEqual(result["result"]["preparation"], failure.preparation)
        self.assertEqual(self.service.receipt(cmd["commandId"]), result)
        self.assertEqual(self.service.release(self.owner())["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
