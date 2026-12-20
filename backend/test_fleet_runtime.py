"""Isolated fleet gateway tests. No CARLA process, live ports or user archive."""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from backend import fleet_gateway
from backend.application.runtime import fleet_runtime as runtime
from backend.application.runtime.mutation_gate import MutationDenied


class World:
    def __init__(self):
        self.id = 18446744073709551613
        self.settings = NS(synchronous_mode=False, fixed_delta_seconds=None, substepping=True)
        self.writes = []
        self.actors = []

    def get_settings(self):
        return deepcopy(self.settings)

    def apply_settings(self, settings):
        self.writes.append(deepcopy(settings))
        self.settings = deepcopy(settings)

    def get_actors(self):
        return self.actors

    def get_map(self):
        return NS(name="/Game/Carla/Maps/Isolated", to_opendrive=lambda: "<OpenDRIVE/>")


class FleetRuntimeTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.world = World()
        self.initial = deepcopy(self.world.settings)
        self.client = NS(get_world=lambda: self.world, get_server_version=lambda: "1.0.0",
                         get_client_version=lambda: "1.0.0")
        self.run_id, self.key = str(uuid4()), secrets.token_hex(24)
        self.entered, self.resume = Event(), Event()
        self.resume.set()
        self.engine = self.new_engine()
        self.addCleanup(self.finish)
        self.addCleanup(self.resume.set)
        self.app = fleet_gateway.create_app(self.engine, self.key)
        self.calls, self.fault = [], ""
        self.snapshot = self.binding()

    def new_engine(self):
        return runtime.FleetRuntime(self.client, NS(), self.root, key=self.key, fleet_factory=self.fleet, health=lambda: None)

    def binding(self):
        ready = self.engine.ready()
        data = {k: ready[k] for k in ("worldId", "gatewayId", "map", "scenarioVersionId")}
        data.update(schemaVersion="aw-hil.fleet-snapshot/1", mode="multi-vut", productionAccepted=False,
                    taskId="task1", projectId="test", evaluation={"id": "aw-hil.fleet-evaluation/1"},
                    capabilityRegistry={"productionAccepted": False},
                    dynamicsBinding={"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "per-vehicle",
                                     "vehicles": [{"vehicleKey": f"V{i + 1}", "resourceId": "dyn",
                                                   "resourceVersion": 1, "resourceType": "vehicle"}
                                                  for i in range(4)]},
                    dynamicsResources=[{"vehicleKey": f"V{i + 1}", "kind": "vehicle", "id": "dyn",
                                        "version": 1, "sha256": "0" * 64, "value": {}} for i in range(4)],
                    executionConfig={"mode": "multi-vut", "executionTarget": "carla-gateway", "bsm": None,
                        "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "per-vehicle",
                                            "vehicles": [{"vehicleKey": f"V{i + 1}", "resourceId": "dyn",
                                                          "resourceVersion": 1, "resourceType": "vehicle"}
                                                         for i in range(4)]},
                        "cloudControl": {"cloudVersion": runtime.CLOUD, "policyVersion": runtime.POLICY,
                        "steps": 12, "blueprints": ["vehicle.tesla.model3", "vehicle.nissan.patrol"] * 2}})
        return {**data, "sha256": runtime.digest(data)}

    def fleet(self, world, carla, config, run_id, *, check_owner):
        def prepare():
            check_owner()
            self.calls.append("prepare")
            self.entered.set()
            if not self.resume.wait(5):
                raise TimeoutError("test synchronization failure")
            if self.fault == "prepare":
                raise RuntimeError("partial creation")
            return {"vehicles": [{"actorId": i + 1, "vutId": "V" + str(i + 1), "blueprint": bp}
                                 for i, bp in enumerate(config["blueprints"])]}

        def step():
            check_owner()
            self.calls.append("step")
            index = self.calls.count("step")
            if self.fault == "handoff":
                self.world = World()
                self.world.id = 111
                check_owner()
            if self.fault == "transport" and index == 3:
                raise TimeoutError("ack timeout")
            if self.fault == "jump" and index == 2:
                index += 1
            return {"step": index, "inputFrame": index + 300, "frame": index + 301}

        def close():
            check_owner()
            self.calls.append("close")
            return {"restored": self.fault != "cleanup"}

        return NS(prepare=prepare, step=step, close=close)

    def finish(self):
        if self.engine.thread is not None:
            self.engine.thread.join(5)
            self.assertFalse(self.engine.thread.is_alive())

    def http(self, suffix, body=None, *, key=None, peer="127.0.0.1", headers=()):
        out = []
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}
        async def send(message):
            out.append(message)
        asyncio.run(self.app({"type": "http", "method": "GET" if body is None else "POST",
            "path": "/api/engine/fleet/" + suffix, "query_string": b"", "scheme": "http",
            "headers": [(b"content-type", b"application/json"),
                        (b"x-aistar-execution-key", (self.key if key is None else key).encode()), *headers],
            "client": (peer, 1000)}, receive, send))
        return out[0]["status"], json.loads(out[1]["body"])

    def test_gateway_start_records_exact_binding_12_frames_and_releases_only_after_restore(self):
        self.assertTrue(self.http("readiness")[1]["ready"])
        self.assertEqual(self.http(self.run_id)[0], 404)
        body = {"simulationSnapshot": self.snapshot}
        code, response = self.http(self.run_id + "/start", body)
        self.assertEqual((code, response["snapshotHash"]), (200, self.snapshot["sha256"]))
        self.finish()
        code, record = self.http(self.run_id)
        self.assertEqual((code, record["state"], record["completedSteps"]), (200, "STOPPED", 12))
        self.assertEqual([row["step"] for row in record["frames"]], list(range(1, 13)))
        self.assertEqual(record["framesSha256"], runtime.digest(record["frames"]))
        self.assertEqual(record["bindingSha256"], runtime.digest({"runId": self.run_id, **body}))
        self.assertEqual(self.calls, ["prepare", *(["step"] * 12), "close"])
        self.assertEqual(self.world.settings, self.initial)
        self.assertTrue(self.world.writes[0].synchronous_mode)
        self.assertEqual(self.world.writes[0].fixed_delta_seconds, .05)
        self.assertTrue(record["restored"])
        self.assertTrue(self.engine.ready()["ready"])
        self.assertEqual(self.http(self.run_id + "/start", body)[0], 409)
        self.assertEqual(self.http(self.run_id + "/stop", {})[0], 200)
        self.assertEqual(self.calls.count("prepare"), 1)
        restarted = self.new_engine()
        self.assertEqual(restarted.read(self.run_id), record)
        self.assertTrue(restarted.ready()["ready"])
        with self.assertRaises(ValueError):
            restarted.start(self.run_id, self.snapshot)
        self.assertEqual(len(self.world.writes), 2)

    def test_stop_during_preparation_is_observed_before_first_step_and_excludes_other_writers(self):
        self.resume.clear()
        self.engine.start(self.run_id, self.snapshot)
        self.assertTrue(self.entered.wait(3))
        self.assertTrue(self.world.settings.synchronous_mode)
        self.assertEqual(self.http(self.run_id)[1]["state"], "RUNNING")
        self.assertFalse(self.http("readiness")[1]["ready"])
        with self.assertRaises(MutationDenied):
            self.engine.gate.claim("another-owner")
        with self.assertRaises(ValueError):
            self.engine.start(str(uuid4()), self.snapshot)
        self.assertEqual(self.http(self.run_id + "/stop", {})[0], 200)
        self.resume.set()
        self.finish()
        record = self.engine.read(self.run_id)
        self.assertEqual((record["state"], record["reason"], record["frames"]), ("STOPPED", "operator-stop", []))
        self.assertTrue(record["restored"])
        self.assertEqual(self.calls, ["prepare", "close"])
        self.assertEqual(self.world.settings, self.initial)

    def test_single_owner_rejects_cloud_before_any_new_binding(self):
        ticket = self.engine.gate.claim("single-run")
        try:
            self.assertFalse(self.http("readiness")[1]["ready"])
            self.assertEqual(self.http(self.run_id + "/start", {"simulationSnapshot": self.snapshot})[0], 409)
            self.assertFalse(self.world.writes or list(self.root.iterdir()))
        finally:
            self.engine.gate.release(ticket)

    def test_revoked_ticket_before_worker_admission_is_terminal(self):
        with patch.object(self.engine.gate, "execution", side_effect=MutationDenied("expired", "revoked")):
            with self.assertLogs(runtime.__name__, "ERROR"):
                self.engine.start(self.run_id, self.snapshot)
                self.finish()
        self.assertIsNone(self.engine.active)
        self.assertTrue(self.engine.blocked and self.engine.gate.snapshot()["owned"])
        self.assertEqual(self.engine.read(self.run_id)["state"], "UNKNOWN")
        self.assertFalse(self.world.writes)

    def test_mismatched_scene_world_and_hash_are_rejected_without_clock_mutations(self):
        for change in ({"worldId": "111"}, {"gatewayId": str(uuid4())}, {"map": {}},
                       {"productionAccepted": True}, {"mode": "single-ai"}):
            snap = {**self.snapshot, **change}
            snap.pop("sha256")
            snap["sha256"] = runtime.digest(snap)
            with self.assertRaises(ValueError):
                self.engine.start(self.run_id, snap)
        self.snapshot["executionConfig"]["cloudControl"]["steps"] += 1
        self.assertEqual(self.http(self.run_id + "/start", {"simulationSnapshot": self.snapshot})[0], 409)
        self.assertFalse(self.world.writes)
        self.assertFalse(list(self.root.iterdir()))

    def test_no_nonlocal_proxy_or_uncredentialed_access_and_no_oversized_write(self):
        for flags in ({"key": ""}, {"key": "bad"}, {"peer": "192.0.2.25"},
                      {"headers": [(b"x-aistar-execution-key", self.key.encode())]},
                      {"headers": [(b"x-forwarded-host", b"example.invalid")]}, {"headers": [(b"via", b"proxy")]},
                      {"headers": [(b"x-forwarded-for", b"127.0.0.1")]}):
            self.assertEqual(self.http("readiness", **flags)[0], 403)
            self.assertEqual(self.http(self.run_id + "/start", {"simulationSnapshot": self.snapshot}, **flags)[0], 403)
        self.assertEqual(self.http(self.run_id + "/start", b" " * 65537)[0], 413)
        self.assertEqual(self.http(self.run_id + "/stop", {})[0], 409)
        self.assertFalse(self.world.writes)

    def test_rejects_ambiguous_body_and_noncanonical_run_before_clock_write(self):
        for body in (b'{"simulationSnapshot":{},"simulationSnapshot":{}}', b'{"simulationSnapshot":NaN}',
                     b'{"simulationSnapshot":null}'):
            self.assertEqual(self.http(self.run_id + "/start", body)[0], 409)
        with self.assertRaises(ValueError):
            self.engine.start("00000000-0000-0000-0000-000000000000", self.snapshot)
        self.assertFalse(self.world.writes)

    def test_isolation_requires_empty_async_world_and_matching_carla_version(self):
        for kind in ("vehicle.nissan.patrol", "sensor.camera.rgb", "walker.pedestrian.001", "controller.ai.walker"):
            self.world.actors = [NS(type_id=kind)]
            with self.assertRaises(ValueError):
                self.engine.start(self.run_id, self.snapshot)
        self.world.actors.clear()
        self.world.settings.synchronous_mode = True
        self.assertFalse(self.http("readiness")[1]["ready"])
        self.world.settings.synchronous_mode = False
        self.client.get_client_version = lambda: "0.9.16"
        self.assertFalse(self.http("readiness")[1]["ready"])
        self.assertFalse(self.world.writes)

    def test_cluster_rejects_bsm_injection_before_world_or_archive_changes(self):
        cfg = self.snapshot["executionConfig"]
        cfg["bsm"] = {"kind": "conflict", "vutId": "V2", "step": 3, "value": 0}
        self.snapshot["sha256"] = runtime.digest({k: v for k, v in self.snapshot.items() if k != "sha256"})
        with patch.dict(os.environ, {"AW_CLOUD_URL": "https://i1.example.test:18102"}):
            with self.assertRaisesRegex(ValueError, "forbids BSM injection"):
                self.engine.start(self.run_id, self.snapshot)
        self.assertFalse(self.world.writes)
        self.assertFalse((self.root / self.run_id).exists())
        self.assertFalse(self.engine.gate.snapshot()["owned"])

    def test_cloud_health_refuses_production_remote_and_reused_credentials_without_network(self):
        env = {"AW_CLOUD_MODE": "isolated", "AW_CLOUD_URL": "http://127.0.0.1:18085",
               **{"AW_CLOUD_" + k + "_KEY": secrets.token_hex(20) for k in ("ADMIN", "TEST", "V1", "V2", "V3", "V4")}}
        with patch.object(runtime.http.client, "HTTPConnection") as connect:
            for change in ({"AW_CLOUD_URL": "http://192.0.2.1:18085"}, {"AW_CLOUD_MODE": "production"},
                           {"AW_HIL_FLEET_KEY": env["AW_CLOUD_ADMIN_KEY"]},
                           {"AW_CLOUD_ADMIN_KEY": env["AW_CLOUD_TEST_KEY"]}):
                with patch.dict(os.environ, {**env, **change}), self.assertRaises(ValueError):
                    runtime.cloud_health()
            connect.assert_not_called()
            reply = connect.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = json.dumps({"status": "ok", "mode": "production", "cloudVersion": runtime.CLOUD,
                "policyVersion": runtime.POLICY, "productionAccepted": False}).encode()
            with patch.dict(os.environ, env), self.assertRaises(ValueError):
                runtime.cloud_health()
            connect.return_value.close.assert_called_once()

    def test_partial_preparation_releases_only_after_successful_cleanup(self):
        self.fault = "prepare"
        with self.assertLogs(runtime.__name__, "ERROR"):
            self.engine.start(self.run_id, self.snapshot)
            self.finish()
        receipt = self.engine.read(self.run_id)
        self.assertEqual(receipt["state"], "FAILED")
        self.assertTrue(receipt["restored"])
        self.assertEqual(self.calls, ["prepare", "close"])
        self.assertTrue(self.engine.ready()["ready"])

    def test_lost_ack_keeps_verified_prefix_and_never_retries(self):
        self.fault = "transport"
        with self.assertLogs(runtime.__name__, "ERROR"):
            self.engine.start(self.run_id, self.snapshot)
            self.finish()
        receipt = self.engine.read(self.run_id)
        self.assertEqual((receipt["state"], receipt["completedSteps"]), ("FAILED", 2))
        self.assertEqual(self.calls.count("step"), 3)
        self.assertNotIn("ack timeout", json.dumps(receipt))
        self.assertEqual(self.world.settings, self.initial)
        self.assertTrue(receipt["restored"])
        with self.assertRaises(ValueError):
            self.engine.start(self.run_id, self.snapshot)

    def test_skipped_frame_is_not_archived_as_a_complete_run(self):
        self.fault = "jump"
        with self.assertLogs(runtime.__name__, "ERROR"):
            self.engine.start(self.run_id, self.snapshot)
            self.finish()
        receipt = self.engine.read(self.run_id)
        self.assertEqual((receipt["state"], receipt["completedSteps"]), ("FAILED", 1))

    def test_failed_cleanup_retains_ownership_and_restart_blocks_new_runs(self):
        self.fault = "cleanup"
        self.engine.start(self.run_id, self.snapshot)
        self.finish()
        self.assertFalse(self.engine.read(self.run_id)["restored"])
        with self.assertRaises(MutationDenied):
            self.engine.gate.claim("next-run")
        with self.assertRaises(ValueError):
            self.new_engine().ready()

    def test_world_change_never_restores_old_clock_onto_replacement(self):
        self.fault = "handoff"
        with self.assertLogs(runtime.__name__, "ERROR"):
            self.engine.start(self.run_id, self.snapshot)
            self.finish()
        record = self.engine.read(self.run_id)
        self.assertFalse(record["restored"])
        self.assertEqual(record["reason"], "unconfirmed-cleanup")
        self.assertFalse(self.world.writes)
        self.assertTrue(self.new_engine().blocked)

    def test_seal_io_failure_is_unknown_to_a_fresh_archive_reader(self):
        original = runtime._save
        def write(path, data):
            if path.name == "seal.json":
                raise OSError("archive unavailable")
            original(path, data)
        with patch.object(runtime, "_save", side_effect=write):
            self.engine.start(self.run_id, self.snapshot)
            self.finish()
        self.assertTrue(self.engine.blocked)
        restarted = self.new_engine()
        self.assertEqual(restarted.read(self.run_id)["state"], "UNKNOWN")
        with self.assertRaises(ValueError):
            restarted.start(str(uuid4()), self.snapshot)

    def test_corrupted_frame_blocks_replay_and_fresh_writer_after_restart(self):
        self.engine.start(self.run_id, self.snapshot)
        self.finish()
        (self.root / self.run_id / "0001.json").write_text("{}", encoding="utf8")
        self.assertEqual(self.http(self.run_id)[0], 409)
        self.assertTrue(self.new_engine().blocked)

    def test_recomputed_unkeyed_seal_cannot_forge_success(self):
        self.fault = "transport"
        with self.assertLogs(runtime.__name__, "ERROR"):
            self.engine.start(self.run_id, self.snapshot)
            self.finish()
        path = self.root / self.run_id / "seal.json"
        seal = json.loads(path.read_bytes())
        seal.pop("sealSha256")
        seal.update(state="STOPPED", reason="")
        seal["sealSha256"] = runtime.digest(seal)
        path.write_text(json.dumps(seal), encoding="utf8")
        self.assertEqual(self.http(self.run_id)[0], 409)
        self.assertTrue(self.new_engine().blocked)

    def test_failed_restoration_cannot_be_erased_by_flipping_seal_after_restart(self):
        self.fault = "cleanup"
        self.engine.start(self.run_id, self.snapshot)
        self.finish()
        path = self.root / self.run_id / "seal.json"
        seal = json.loads(path.read_bytes())
        self.assertFalse(seal["restored"])
        seal["restored"] = True
        path.write_text(json.dumps(seal), encoding="utf8")
        self.assertEqual(self.http(self.run_id)[0], 409)
        self.assertTrue(self.new_engine().blocked)
