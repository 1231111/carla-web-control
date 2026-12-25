"""Isolated lease inputs and exact source handoff; no CARLA/bootstrap imports."""
import asyncio
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

from application.runtime.authoring_inputs import AuthoringInputs, AuthoringInputError, canonical, MAX_PLAN_BYTES, MAX_ROAD_BYTES
from application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied, _binding
from application.runtime.execution_service import ExecutionService
from application.runtime.mutation_gate import MutationGate, MutationDenied


ROAD = b"<OpenDRIVE/>"
PLAN = {"schemaVersion": "aw-hil.authoring-plan/1", "road": {"fileSha256": sha256(ROAD).hexdigest(), "bytes": len(ROAD)},
        "fixture": "isolated contract; not a running or engine-verified scene"}
PLAN_RAW = canonical(PLAN)
PLAN_HASH = sha256(PLAN_RAW).hexdigest()


class InputTests(unittest.TestCase):
    def test_exact_canonical_plan_road_idempotency_and_copy(self):
        store = AuthoringInputs(PLAN_HASH)
        self.assertFalse(store.stage(PLAN_HASH, "plan", PLAN_RAW)["replayed"])
        self.assertTrue(store.stage(PLAN_HASH, "plan", PLAN_RAW)["replayed"])
        self.assertFalse(store.stage(PLAN["road"]["fileSha256"], "road", ROAD)["replayed"])
        self.assertTrue(store.stage(PLAN["road"]["fileSha256"], "road", ROAD)["replayed"])
        view = store.read(); view["plan"]["road"]["bytes"] = 0
        self.assertEqual(len(ROAD), store.read()["plan"]["road"]["bytes"])
        self.assertEqual(ROAD, store.read()["road"])

    def test_rejects_wrong_bytes_noncanonical_nonfinite_duplicate_and_limits(self):
        cases = [(PLAN_HASH, "road", ROAD), ("a" * 64, "plan", PLAN_RAW),
                 (sha256(b"{\"a\":1,\"a\":2}").hexdigest(), "plan", b'{"a":1,"a":2}'),
                 (PLAN_HASH, "plan", b""), (PLAN_HASH, "invalid", PLAN_RAW),
                 (PLAN_HASH, "plan", b"x" * (MAX_PLAN_BYTES + 1)),
                 (PLAN_HASH, "road", b"x" * (MAX_ROAD_BYTES + 1))]
        for digest, kind, raw in cases:
            with self.subTest(kind=kind, size=len(raw)), self.assertRaises(AuthoringInputError):
                AuthoringInputs(digest if kind == "plan" else PLAN_HASH).stage(digest, kind, raw)
        for raw in (json.dumps(PLAN, indent=2).encode(), b'{"schemaVersion":"aw-hil.authoring-plan/1","road":{},"x":NaN}'):
            with self.subTest(raw=raw), self.assertRaises(AuthoringInputError):
                AuthoringInputs(sha256(raw).hexdigest()).stage(sha256(raw).hexdigest(), "plan", raw)
        with self.assertRaises(AuthoringInputError):
            AuthoringInputs(PLAN_HASH).read()


class Provider:
    def __init__(self, fixture):
        self.fixture, self.calls, self.old_tickets = fixture, [], []
        self.fail_stage = None
        self.fail_after = None
        self.background_handoff = False
        self.handoff_stage_override = None
        self.handoff_after_override = None
        self.skip_cleanup = False
        self.prewrite_exception_after_handoff = False
        self.leaked_guard = None

    def capabilities(self):
        return {"runLifecycle": True, "pause": True, "synchronousStep": True, "authoringPreparation": True}

    def execute(self, *, binding, action, payload, guard):
        f = self.fixture
        self.calls.append((action, deepcopy(binding)))
        with f.gate.execution(f.service.read_ticket()):
            guard()
            if action == "initialize":
                self.leaked_guard = guard
                self.asserted_inputs = guard.read_authoring_inputs()
                self.asserted_origin = guard.origin_binding
                for stage in ("streams-retired", "world-loaded", "ego-created", "sensors-created"):
                    if stage == self.fail_stage:
                        raise RuntimeError("injected preparation failure")
                    after = deepcopy(f.identity())
                    if stage == "world-loaded": after["source"].update(worldId="2", egoId=None, cameraId=None); after["sensors"] = []
                    if stage == "ego-created": after["source"]["egoId"] = 42
                    if stage == "sensors-created":
                        after["source"]["cameraId"] = 50
                        after["sensors"] = [{"kind": "camera", "sensorId": 50, "parentId": 42, "generation": 1}]
                    old = f.service.read_ticket()
                    if self.background_handoff:
                        errors = []
                        def foreign():
                            try: guard.handoff(stage, after, lambda: f.adopt(after))
                            except Exception as exc: errors.append(exc)
                        thread = threading.Thread(target=foreign); thread.start(); thread.join(1)
                        if thread.is_alive() or not errors: raise AssertionError("foreign thread handoff accepted")
                    handoff_stage = self.handoff_stage_override or stage
                    if self.handoff_after_override:
                        after = self.handoff_after_override(deepcopy(after))
                    binding = guard.handoff(handoff_stage, after, lambda: f.adopt(after))
                    self.old_tickets.append(old)
                    try: f.gate.check(old)
                    except MutationDenied: pass
                    else: raise AssertionError("old execution ticket survived handoff")
                    guard()
                    if stage == self.fail_after:
                        if self.prewrite_exception_after_handoff:
                            raise ExecutionNotApplied("injected_not_applied", "cannot erase a prior handoff")
                        raise RuntimeError("injected failure after source adoption")
                return {"state": "READY", "frame": 1, "simulationTime": 0.0}
            if action == "stop":
                after = deepcopy(f.identity())
                after["source"].update(egoId=None, cameraId=None); after["sensors"] = []
                if not self.skip_cleanup:
                    guard.cleanup_handoff(after, lambda: f.adopt(after))
                guard()
                return {"state": "STOPPED", "frame": 1, "simulationTime": 0.0, "cleanup": {"restored": True}}
            return {"state": "RUNNING" if action == "start" else "PAUSED", "frame": 1, "simulationTime": 0.0}


class CoordinationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.session = {"schemaVersion": "aw-hil.authoring-preparation-source/1", "worldConnected": True,
                        "gatewayId": str(uuid.uuid4()), "source": {"worldId": "1", "egoId": None, "cameraId": None},
                        "sensors": [], "capabilities": {"runLifecycle": True, "pause": True, "synchronousStep": True},
                        "clock": {"frame": 0, "simulationTime": 0.0, "ageMs": 0}}
        self.gate = MutationGate(lambda: self.identity())
        self.provider = Provider(self)
        self.service = ExecutionService(lambda: {"connected": False}, self.provider, self.gate, enabled=True,
                                        read_preparation_session=lambda: self.session,
                                        owner_file=Path(self.tmp.name) / "owner.json")
        self.binding = {"runRecordId": "record", "runId": "run", "scenarioVersionId": "version", "sceneSnapshotHash": "a" * 64,
                        "algorithmVersionId": "algorithm@v1", "algorithmSnapshotHash": "b" * 64,
                        **self.identity(), "authoringPlanHash": PLAN_HASH}
        acquired = self.service.lease({"requestId": str(uuid.uuid4()), "binding": self.binding, "ttl": 30.0})
        self.assertEqual("succeeded", acquired["status"], acquired)
        self.lease = acquired["lease"]

    def identity(self):
        return {key: deepcopy(self.session[key]) for key in ("gatewayId", "source", "sensors")}

    def adopt(self, identity):
        self.session.update(deepcopy(identity))

    def stage(self):
        for digest, kind, raw in ((PLAN_HASH, "plan", PLAN_RAW), (PLAN["road"]["fileSha256"], "road", ROAD)):
            self.service.stage_authoring_input(self.lease["leaseId"], self.lease["fence"], digest, kind, raw)

    def command(self, action, state):
        return {"commandId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"],
                "binding": self.binding, "action": action, "expectedState": state,
                "deadlineAt": time.time() + 5, "payload": {}}

    async def confirm_original(self, command):
        result = await self.service.command(command)
        while result["status"] == "pending" and time.time() < command["deadlineAt"]:
            # The response wait is intentionally shorter than preparation.
            # Query the original receipt; never submit initialization again.
            await asyncio.sleep(.005)
            result = self.service.receipt(command["commandId"])
        self.assertEqual("succeeded", result["status"], result)
        return result

    async def test_empty_ego_authoring_only_handoff_keeps_origin_and_replays_without_writes(self):
        self.stage()
        command = self.command("initialize", "LEASED")
        result = await self.service.command(command)
        self.assertEqual("succeeded", result["status"], result)
        self.assertEqual(self.binding, self.provider.asserted_origin)
        self.assertEqual(ROAD, self.provider.asserted_inputs["road"])
        self.assertEqual(self.binding, self.service.status()["lease"]["binding"])
        self.assertEqual(self.identity(), self.service.status()["lease"]["runtimeIdentity"])
        self.assertEqual(4, len(result["result"]["sourceHandoffs"]))
        replay = await self.service.command(command)
        self.assertTrue(replay["replayed"])
        self.assertEqual(1, len(self.provider.calls))
        await self.service.command(self.command("start", "READY"))
        self.assertEqual("2", self.provider.calls[-1][1]["source"]["worldId"])
        stopped = await self.service.command(self.command("stop", "RUNNING"))
        self.assertEqual("succeeded", stopped["status"], stopped)
        released = self.service.release({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]})
        self.assertEqual("succeeded", released["status"], released)
        self.assertIsNone(self.service._authoring_inputs)
        self.assertFalse(self.gate.snapshot()["owned"])
        with self.assertRaises(MutationDenied):
            self.gate.check(self.provider.old_tickets[-1])

    async def test_inputs_must_be_complete_before_provider_write_and_stale_fence_cannot_stage(self):
        with self.assertRaises(ExecutionError):
            self.service.stage_authoring_input(self.lease["leaseId"], self.lease["fence"] + 1, PLAN_HASH, "plan", PLAN_RAW)
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("rejected", result["status"], result)
        self.assertEqual([], self.provider.calls)
        self.stage()
        initialized = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("succeeded", initialized["status"], initialized)
        with self.assertRaises(ExecutionError): self.stage()
        self.assertEqual("rejected", (await self.service.command(self.command("initialize", "READY")))["status"])

    async def test_foreign_thread_and_post_operation_callback_cannot_handoff(self):
        self.stage(); self.provider.background_handoff = True
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("succeeded", result["status"], result)
        with self.assertRaises(ExecutionError):
            self.provider.leaked_guard.handoff("streams-retired", self.identity(), lambda: None)

    async def test_unknown_after_generation_holds_ownership_until_original_abort(self):
        self.stage(); self.provider.fail_after = "world-loaded"
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("2", self.service.status()["lease"]["runtimeIdentity"]["source"]["worldId"])
        release = self.service.release({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]})
        self.assertEqual("rejected", release["status"])
        abort = await self.service.command(self.command("stop", "UNKNOWN"))
        self.assertEqual("succeeded", abort["status"], abort)
        self.assertEqual("STOPPED", self.service.status()["lease"]["phase"])

    async def test_owner_intent_failure_retains_unknown_and_no_adoption(self):
        self.stage()
        with patch.object(self.service, "_replace_owner", side_effect=OSError("injected owner disk failure")):
            result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("1", self.identity()["source"]["worldId"])
        self.assertTrue(self.gate.snapshot()["owned"])
        self.assertEqual("UNKNOWN", self.service.status()["lease"]["phase"])

    async def test_post_adoption_persistence_failure_keeps_known_custody_but_no_drive(self):
        self.stage(); original = self.service._replace_owner; count = 0
        def record(value):
            nonlocal count
            count += 1
            if count == 4: raise OSError("injected committed handoff persistence failure")
            original(value)
        with patch.object(self.service, "_replace_owner", side_effect=record):
            result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("2", self.service.status()["lease"]["runtimeIdentity"]["source"]["worldId"])
        rejected = await self.service.command(self.command("start", "UNKNOWN"))
        self.assertEqual("rejected", rejected["status"])
        saved = json.loads((Path(self.tmp.name) / "owner.json").read_text())
        self.assertIsNotNone(saved["authoring"]["pendingHandoff"])

    async def test_world_or_ego_change_outside_handoff_still_invalidates_authoring_owner(self):
        self.stage(); self.session["source"]["worldId"] = "foreign"
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("rejected", result["status"])
        self.assertEqual([], self.provider.calls)

    async def test_foreign_gateway_handoff_is_rejected_before_local_adoption(self):
        self.stage()
        def foreign(after):
            after["gatewayId"] = str(uuid.uuid4())
            return after
        self.provider.handoff_after_override = foreign
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("invalid_handoff_identity", result["code"])
        self.assertEqual([], self.service.status()["lease"]["sourceHandoffs"])
        self.assertEqual(self.binding["gatewayId"], self.identity()["gatewayId"])

    async def test_expired_original_owner_may_abort_but_never_start_or_renew(self):
        self.stage(); self.provider.fail_after = "world-loaded"
        await self.service.command(self.command("initialize", "LEASED"))
        self.service.kernel._lease["expiresMono"] = time.monotonic() - 1
        writes = len(self.provider.calls)
        self.assertEqual("rejected", (await self.service.command(self.command("start", "UNKNOWN")))["status"])
        renewal = self.service.renew({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"], "ttl": 30.0})
        self.assertEqual("rejected", renewal["status"])
        self.assertEqual(writes, len(self.provider.calls))
        stopped = await self.service.command(self.command("stop", "UNKNOWN"))
        self.assertEqual("succeeded", stopped["status"], stopped)
        self.assertTrue(stopped["recovery"]["expiredLease"])

    async def test_not_applied_label_after_world_handoff_cannot_erase_unknown_native_history(self):
        self.stage(); self.provider.fail_after = "world-loaded"; self.provider.prewrite_exception_after_handoff = True
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("UNKNOWN", self.service.status()["lease"]["phase"])

    async def test_wrong_handoff_stage_or_gateway_never_adopts_next_source(self):
        self.stage(); self.provider.handoff_stage_override = "world-loaded"
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual([], self.service.status()["lease"]["sourceHandoffs"])
        self.assertEqual("1", self.identity()["source"]["worldId"])

    async def test_stop_without_empty_source_cleanup_proof_never_releases_ownership(self):
        self.stage()
        self.assertEqual("succeeded", (await self.service.command(self.command("initialize", "LEASED")))["status"])
        self.provider.skip_cleanup = True
        result = await self.service.command(self.command("stop", "READY"))
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("cleanup_handoff_incomplete", result["code"])
        released = self.service.release({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]})
        self.assertEqual("rejected", released["status"])

    async def test_original_cleanup_command_replays_without_repeating_adoption(self):
        self.stage()
        await self.confirm_original(self.command("initialize", "LEASED"))
        stop = self.command("stop", "READY")
        result = await self.service.command(stop)
        self.assertEqual("succeeded", result["status"], result)
        self.assertEqual("actors-cleaned", result["result"]["cleanupHandoff"]["stage"])
        before = len(self.provider.calls)
        again = await self.service.command(stop)
        self.assertEqual(before, len(self.provider.calls)); self.assertTrue(again["replayed"])
        self.assertEqual(result["result"]["cleanupHandoff"], again["result"]["cleanupHandoff"])

    async def test_restart_with_handoff_marker_quarantines_without_restoring_write_authority(self):
        self.stage()
        await self.service.command(self.command("initialize", "LEASED"))
        gate = MutationGate(lambda: self.identity())
        restarted = ExecutionService(lambda: {"connected": False}, self.provider, gate, enabled=True,
                                     read_preparation_session=lambda: self.session,
                                     owner_file=Path(self.tmp.name) / "owner.json")
        self.assertIsNotNone(restarted.unreconciled_owner)
        self.assertTrue(gate.snapshot()["owned"])
        self.assertIsNone(restarted.kernel.snapshot()["lease"])
        with self.assertRaises(ExecutionError):
            restarted.stage_authoring_input(self.lease["leaseId"], self.lease["fence"], PLAN_HASH, "plan", PLAN_RAW)


class PreparationObservationTests(unittest.TestCase):
    def test_independent_observation_is_read_only_and_does_not_fake_normal_session_connected(self):
        source = {"schemaVersion": "aw-hil.authoring-preparation-source/1", "worldConnected": True,
                  "gatewayId": str(uuid.uuid4()), "source": {"worldId": "1", "egoId": None, "cameraId": None},
                  "sensors": [], "capabilities": {"runLifecycle": True}, "clock": {"frame": 1, "simulationTime": 0.0, "ageMs": 0}}
        gate = MutationGate(lambda: source["source"])
        calls = []
        class Native:
            def capabilities(self): return {"runLifecycle": True, "authoringPreparation": True}
        service = ExecutionService(lambda: {"connected": False}, Native(), gate, enabled=True,
                                   read_preparation_session=lambda: source,
                                   capture_preparation_source=lambda: calls.append("native-read") or deepcopy(source))
        result = service.preparation_source({})
        self.assertEqual(source, result); self.assertEqual(["native-read"], calls)
        self.assertFalse(gate.snapshot()["owned"]); self.assertIsNone(service.status()["lease"])
        with self.assertRaises(ExecutionError): service.preparation_source({"command": "spawn"})


class BindingTests(unittest.TestCase):
    def test_missing_ego_only_allowed_with_exact_authoring_hash_and_provider_capability(self):
        binding = {"runRecordId": "record", "runId": "run", "scenarioVersionId": "v", "sceneSnapshotHash": "a" * 64,
                   "algorithmVersionId": "a@1", "algorithmSnapshotHash": "b" * 64, "gatewayId": str(uuid.uuid4()),
                   "source": {"worldId": "1", "egoId": None, "cameraId": None}, "sensors": []}
        with self.assertRaises(ExecutionError): _binding(binding)
        with self.assertRaises(ExecutionError): _binding({**binding, "authoringPlanHash": "not-a-hash"})
        self.assertIsNone(_binding({**binding, "authoringPlanHash": PLAN_HASH})["source"]["egoId"])

    def test_provider_must_explicitly_support_preparation_and_read_source_cannot_fall_back(self):
        identity = {"gatewayId": str(uuid.uuid4()), "source": {"worldId": "1", "egoId": None, "cameraId": None}, "sensors": []}
        binding = {"runRecordId": "record", "runId": "run", "scenarioVersionId": "v", "sceneSnapshotHash": "a" * 64,
                   "algorithmVersionId": "a@1", "algorithmSnapshotHash": "b" * 64, **identity, "authoringPlanHash": PLAN_HASH}
        class ProviderWithoutPreparation:
            def capabilities(self): return {"runLifecycle": True}
        gate = MutationGate(lambda: identity)
        service = ExecutionService(lambda: {"connected": True, **identity}, ProviderWithoutPreparation(), gate, enabled=True)
        result = service.lease({"requestId": str(uuid.uuid4()), "binding": binding, "ttl": 30})
        self.assertEqual(("rejected", "unsupported_authoring"), (result["status"], result["code"]))
        self.assertFalse(gate.snapshot()["owned"])
        class ProviderWithPreparation:
            def capabilities(self): return {"runLifecycle": True, "authoringPreparation": True}
        second = ExecutionService(lambda: {"connected": True, **identity}, ProviderWithPreparation(), gate, enabled=True)
        result = second.lease({"requestId": str(uuid.uuid4()), "binding": binding, "ttl": 30})
        self.assertEqual(("rejected", "preparation_source_unavailable"), (result["status"], result["code"]))
        self.assertFalse(gate.snapshot()["owned"])


if __name__ == "__main__": unittest.main()
