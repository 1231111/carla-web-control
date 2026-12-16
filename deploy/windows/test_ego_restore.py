"""Offline tests for launcher restoration. No live CARLA or HTTP operations."""
from copy import deepcopy
from email.message import Message
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import ego_restore as restore


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.world = "18446744073709551615"
        self.model = "vehicle.nissan.patrol"
        self.claim = self.directory / f"ego-restore-{self.world}.json"
        self.session = {"engine": "carla", "schemaVersion": "1.0", "gatewayId": "gateway-A",
                        "capabilities": {"runLifecycle": True, "synchronousStep": True},
                        "connected": False, "sensors": [],
                        "source": {"worldId": self.world, "cameraId": 2, "egoId": None}}
        self.fresh = {**self.session, "connected": True,
                      "source": {"worldId": self.world, "cameraId": 11, "egoId": 10}}
        self.status = {"connected": True, "connected_at": 123.5, "ego": None, "autopilot_enabled": False,
                       "ai_loop": {"enabled": False}, "safety": {"emergency_stop": False},
                       "operation_queue": {"pending_count": 0, "waiting": [], "current": {"status": "succeeded"}}}
        self.management = {"status": "idle", "adapter": "carla-gateway", "connected": False, "runRecord": None}
        self.execution = {"inFlight": False, "enabled": True, "lease": None, "mutationGate": {
            "legacyInFlight": 0, "executionInFlight": 0, "safetyLatched": False, "owned": False, "ownerId": None}}
        self.manual = {"active": False, "worldId": self.world, "egoId": None}
        self.plan = {"camera": "sensor.camera.rgb", "lidar": "sensor.lidar.ray_cast",
                     "radar": "sensor.other.radar", "collision": "sensor.other.collision"}
        identity = {"worldId": self.world, "connectedAt": 123.5, "blueprint": self.model}
        self.check = {**identity, "spawnPoints": 6, "sensors": self.plan, "ok": True}
        self.receipt = {**identity, "state": "committed", "ok": True, "actorId": 10,
                        "ego": {"id": 10, "type": self.model}, "sensors": {
                            name: {"type": model, "id": index, "parentId": 10}
                            for index, (name, model) in enumerate(self.plan.items(), 11)}}
        self.posts, self.lookups = [], []
        self.timeout = self.lag = False
        self.enterContext(patch.object(restore.platform, "_request", side_effect=self.request))
        self.auth = self.enterContext(patch.object(restore.runtime, "get_json", return_value=self.execution))
        self.client = self.enterContext(patch.object(restore.gateway, "_client")).return_value
        self.client.get_client_version.return_value = self.client.get_server_version.return_value = "0.9.16"
        self.native = self.client.get_world.return_value
        self.native.id = int(self.world)
        self.native.get_settings.return_value.synchronous_mode = False
        anchor = SimpleNamespace(id=1, type_id="sensor.other.gnss", parent=None)
        self.native.get_actors.return_value = [anchor, SimpleNamespace(id=2, type_id="sensor.camera.rgb", parent=anchor)]
        self.enterContext(patch.object(restore.time, "sleep"))

    def request(self, origin, path, *, body=None, **options):
        self.assertEqual(origin, restore.platform.WORKSTATION)
        if path == "/api/v1/engine/status":
            return {"code": 0, "data": self.management}
        self.assertIs(options["require_platform_proxy"], True)
        self.assertTrue(path.startswith("/engine-api/"))
        if path == "/engine-api/status":
            if self.posts and not self.lag:
                return {**self.status, "ego": self.receipt["ego"]}
            self.lag = False if self.posts else self.lag
            return self.status
        if path == "/engine-api/engine/session":
            return self.fresh if self.posts and not self.lag else self.session
        if path == "/engine-api/manual-driving/traffic-review":
            return self.manual
        command = {"expected_world_id": self.world, "expected_connected_at": 123.5, "blueprint_filter": self.model}
        if path.startswith("/engine-api/spawn/if-empty/check?"):
            self.assertEqual(parse_qs(urlsplit(path).query), {k: [str(v)] for k, v in command.items()})
            return self.check
        if path == "/engine-api/spawn/if-empty/verified":
            saved = json.loads(self.claim.read_text(encoding="utf-8"))
            op = saved["identity"]["operationId"]
            self.assertEqual(body, {**command, "operation_id": op})
            self.assertEqual(saved["sensors"], self.plan)
            self.assertNotIn("private-key", str(saved))
            self.posts.append(body)
            self.receipt.setdefault("operationId", op)
            if self.timeout:
                return None
            return self.receipt
        self.assertEqual(path, "/engine-api/spawn/if-empty/operations/" + self.posts[0]["operation_id"])
        self.assertIsNone(body)
        self.lookups.append(path)
        return self.receipt

    def restore(self):
        return restore.restore_ego(self.session, "private-key", self.model, self.directory)

    def test_uses_exact_source_and_enabled_sensor_ids_after_cache_catches_up(self):
        self.lag = True
        self.assertEqual(self.restore(), (self.fresh, self.receipt["sensors"]))
        self.assertEqual(len(self.posts), 1)
        self.assertFalse(self.claim.exists())
        self.auth.assert_called_once_with(restore.platform.GATEWAY + "/api/engine/execution/status",
                                          headers={"X-AIStar-Execution-Key": "private-key"})

    def test_active_or_unverified_owner_blocks_write(self):
        for record, changes in [
            (self.session, {"connected": True}), (self.session["source"], {"egoId": 42}),
            (self.session["source"], {"worldId": "18446744073709551616"}),
            (self.session["source"], {"worldId": "../other"}), (self.manual, {"active": True}),
            (self.management, {"status": "running"}), (self.execution, {"lease": {}}),
            (self.manual, {"worldId": "1"}), (self.status, {"operation_queue": "unknown"}),
            (self.status, {"platform": {"tasks": [{"status": "running"}]}}),
            (self.execution, {"inFlight": True}), (self.execution["mutationGate"], {"owned": True}),
            (self.execution["mutationGate"], {"safetyLatched": True}),
            (self.management, {"status": "failed", "runRecord": {"state": "FAILED", "gatewayOutcomeUnknown": True}}),
            (self.management, {"status": "stopped", "runRecord": {"state": "STOPPED",
                "gatewayExecution": {"pending": {"action": "stop"}}}}),
            (self.status, {"ego": {"id": 10}}), (self.status, {"autopilot_enabled": True}),
            (self.status["ai_loop"], {"enabled": True}), (self.status["safety"], {"emergency_stop": True}),
            (self.status["operation_queue"], {"pending_count": 1}), (self.status, {"connected_at": float("nan")}),
            (self.check, {"worldId": 1}), (self.check, {"blueprint": "vehicle.tesla.model3"}),
            (self.check, {"spawnPoints": 0}), (self.check, {"sensors": {"camera": "sensor.camera.rgb"}}),
        ]:
            with self.subTest(changes=changes), patch.dict(record, changes), self.assertRaises(RuntimeError):
                self.restore()
        self.assertEqual(self.posts, [])
        self.assertFalse(self.claim.exists())

    def test_native_world_must_only_have_observer_and_anchor(self):
        self.native.get_settings.return_value.synchronous_mode = True
        with self.assertRaises(RuntimeError):
            self.restore()
        self.native.get_settings.return_value.synchronous_mode = False
        actors = self.native.get_actors.return_value
        for kind in ("walker.pedestrian.0001", "sensor.other.gnss", "vehicle.tesla.model3", "controller.ai.walker"):
            self.native.get_actors.return_value = actors + [SimpleNamespace(id=3, type_id=kind)]
            with self.subTest(kind=kind), self.assertRaises(RuntimeError):
                self.restore()
        self.assertEqual(self.posts, [])

    def test_sdk_mismatch_blocks_native_world_decoding_and_writes(self):
        self.client.get_server_version.return_value = "1.0"
        with self.assertRaisesRegex(ValueError, "must match"):
            self.restore()
        self.client.get_world.assert_not_called()
        self.assertEqual(self.posts, [])

    def test_timeout_resolves_by_read_only_lookup(self):
        self.timeout = True
        self.assertEqual(self.restore(), (self.fresh, self.receipt["sensors"]))
        self.assertEqual((len(self.posts), len(self.lookups)), (1, 1))

    def test_ambiguous_result_survives_restart_without_resubmission(self):
        self.receipt.update(state="unknown", ok=False)
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "unconfirmed"):
                self.restore()
            self.assertTrue(self.claim.exists())
        with self.assertRaisesRegex(RuntimeError, "prior"):
            restore.restore_ego(self.session, "private-key", "vehicle.tesla.model3", self.directory)
        self.receipt.update(state="committed", ok=True)
        self.assertEqual(self.restore()[0], self.fresh)
        self.assertEqual((len(self.posts), len(self.lookups)), (1, 2))
        self.assertFalse(self.claim.exists())

    def test_reconcile_existing_ego_requires_same_source_and_uses_no_native_writes(self):
        self.assertEqual(restore.reconcile_ego(self.fresh, self.directory), (self.fresh, None))
        self.receipt.update(state="unknown", ok=False)
        with self.assertRaises(RuntimeError):
            self.restore()
        self.receipt.update(state="committed", ok=True)
        other = deepcopy(self.fresh)
        other["source"]["egoId"] += 1
        with self.assertRaisesRegex(RuntimeError, "existing vehicle differs"):
            restore.reconcile_ego(other, self.directory)
        self.assertTrue(self.claim.exists())
        self.assertEqual(restore.reconcile_ego(self.fresh, self.directory), (self.fresh, self.receipt["sensors"]))
        self.assertFalse(self.claim.exists())
        self.assertEqual(len(self.posts), 1)
        self.client.get_world.assert_called_once()

    def test_missing_receipt_and_corrupt_journal_never_retry(self):
        self.timeout = True
        self.receipt["state"] = "pending"
        with patch.object(restore.time, "monotonic", side_effect=[0, 6]), self.assertRaises(RuntimeError):
            self.restore()
        self.assertTrue(self.claim.exists())
        self.claim.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual(len(self.posts), 1)

    def test_mismatched_receipts_never_confirm_a_vehicle(self):
        for target, changes in [
            (self.receipt, {"operationId": "another"}), (self.receipt, {"actorId": 11}),
            (self.receipt, {"connectedAt": 999}), (self.receipt, {"worldId": "1"}),
            (self.receipt, {"sensors": {}}), (self.receipt["sensors"]["lidar"], {"parentId": 11}),
            (self.receipt["sensors"]["lidar"], {"type": "sensor.other.radar"}),
            (self.receipt["sensors"]["radar"], {"id": 11}), (self.fresh, {"gatewayId": "gateway-B"}),
            (self.fresh["source"], {"cameraId": 77}),
        ]:
            self.posts.clear()
            self.receipt.pop("operationId", None)
            with self.subTest(changes=changes), patch.dict(target, deepcopy(changes)), self.assertRaises(RuntimeError):
                self.restore()
            self.assertTrue(self.claim.exists())
            self.claim.unlink()

    def test_confirmed_rollback_does_not_retry_in_this_invocation(self):
        self.receipt.update(state="rolledBack", ok=False)
        with self.assertRaisesRegex(RuntimeError, "rolled back"):
            self.restore()
        self.assertFalse(self.claim.exists())
        self.assertEqual(len(self.posts), 1)


class VerifiedTransportTests(unittest.TestCase):
    @patch.object(restore.platform, "HTTPConnection")
    def test_only_trusted_json_rejections_are_definitive(self, connection):
        response = connection.return_value.getresponse.return_value
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        response.read.return_value = b'{"detail":"refused"}'
        response.status = 409
        def write():
            return restore._bridge("spawn/if-empty/verified", body={}, timeout=31, raise_rejected=True)
        self.assertIsNone(write())
        response.headers["X-AW-Workstation-Proxy"] = "platform-api"
        for code in (409, 422):
            response.status = code
            with self.assertRaises(restore.platform.RequestRejected):
                write()
        response.status = 503
        self.assertIsNone(write())
        response.status = 409
        response.headers["X-AW-Workstation-Proxy"] = "platform-api"
        self.assertIsNone(write())
        connection.assert_called_with("127.0.0.1", 5173, timeout=31)
