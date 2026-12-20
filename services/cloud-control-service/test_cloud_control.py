"""Run with python -m unittest discover -v. Isolated fixtures, no external sockets."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aw_cloud_control.api import create_app
from aw_cloud_control.protocol import VUTS, Settings
from aw_cloud_control.service import ControlService

ADMIN = "fixture-admin-" * 3
TEST = "fixture-test-" * 3
KEYS = {v: ("fixture-" + v) * 4 for v in VUTS}


def signed(run, kind, message, key=None):
    encoded = json.dumps([kind, run, message], separators=(",", ":"), sort_keys=True,
                         ensure_ascii=True, allow_nan=False).encode()
    key = key or KEYS[message["vutId"]]
    return {kind: message, "signature": hmac.new(key.encode(), encoded, hashlib.sha256).hexdigest()}


def schedule(step=1, run="r", **updates):
    frame, sim_ms = 99 + step, 1000 + 50 * step
    batch = []
    for index, v in enumerate(VUTS):
        row = {"vutId": v, "frame": frame, "timestampMs": sim_ms, "seq": step,
               "x": 30 * index, "y": 1.0, "speedMps": 0.0, "yawDeg": 0}
        row.update(updates.get(v, {}))
        batch.append(signed(run, "bsm", row))
    return {"frame": frame, "timestampMs": sim_ms, "messages": batch}


def ack(reply, failed=None):
    batch = []
    for command in reply["commands"]:
        row = {key: command[key] for key in ("commandId", "vutId", "frame")}
        row.update(applied=failed != row["vutId"], speedMps=0.12)
        batch.append(signed(reply["runId"], "ack", row))
    return {"frame": reply["frame"], "messages": batch}


async def request(app, op="", body=None, *, key=ADMIN, run="r", peer="127.0.0.1", headers=(), scheme="http"):
    path = "/health" if op == "health" else "/v1/runs/" + run + ("/" + op if op else "")
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()
    sent = []

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(data):
        sent.append(data)

    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
               "method": "GET" if body is None else "POST", "scheme": scheme, "path": path,
               "raw_path": path.encode(), "query_string": b"", "client": (peer, 8000),
               "headers": [(b"content-type", b"application/json"),
                           (b"authorization", ("Bearer " + key).encode()), *headers]}, receive, send)
    return sent[0]["status"], json.loads(sent[1]["body"])


class CloudTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 10000
        self.cfg = Settings(Path(folder.name), "isolated", ADMIN, KEYS, TEST)
        self.app = await self.open(self.cfg)

    async def open(self, cfg):
        service = ControlService(cfg, lambda: self.now)
        app = create_app(service=service)
        self.lifespan = app.router.lifespan_context(app)
        await self.enterAsyncContext(self.lifespan)
        return app

    async def cycle(self, step=1, run="r", failed=None, **updates):
        status, receipt = await request(self.app, "schedule", schedule(step, run, **updates), run=run)
        self.assertEqual(status, 200, receipt)
        status, reply = await request(self.app, "ack", ack(receipt, failed), run=run)
        self.assertEqual(status, 200, reply)
        self.assertTrue(reply["accepted"])
        return receipt

    async def test_group_follow_yield_stop_and_adjust(self):
        status, health = await request(self.app, "health", key="")
        self.assertEqual(status, 200)
        self.assertFalse(health["productionAccepted"])
        self.assertEqual(health["mode"], "isolated")
        reply = await self.cycle(V2={"x": 10}, V3={"x": 0, "y": 4.5})
        self.assertEqual(reply["status"], "normal")
        self.assertEqual(reply["commands"][0]["action"], "follow")
        self.assertLess(reply["commands"][0]["routeOffsetM"], 0)
        self.assertEqual([c["vutId"] for c in reply["commands"]], list(VUTS))
        crossing = await self.cycle(run="cross", V2={"x": 12, "y": -10, "yawDeg": 90})
        self.assertEqual(crossing["commands"][1]["action"], "yield")
        wait = await self.cycle(run="wait", V2={"x": 10, "y": -4, "yawDeg": 90})
        self.assertEqual(wait["commands"][1]["action"], "stop")
        self.assertEqual(wait["commands"][1]["routeOffsetM"], 0)
        self.assertEqual(wait["commands"][1]["targetSpeedMps"], 0)
        self.assertEqual(wait["commands"][0]["action"], "proceed")

    async def test_cluster_only_accepts_direct_https_and_authenticated_non_test_requests(self):
        with self.assertRaises(ValueError):
            create_app(self.cfg, cluster=True)
        cfg = replace(self.cfg, mode="production", test_key="", data_dir=self.cfg.data_dir / "cluster")
        app = create_app(cfg, cluster=True)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        tls = {"scheme": "https", "peer": "192.0.2.2"}
        status, health = await request(app, "health", **tls)
        self.assertEqual((status, health["mode"], health["productionAccepted"]), (200, "production", False))
        for change, code in [({"scheme": "http"}, 403), ({"key": TEST}, 401), ({"key": ""}, 401),
                             ({"headers": [(b"forwarded", b"proto=https")]}, 403),
                             ({"headers": [(b"x-forwarded-for", b"127.0.0.1")]}, 403),
                             ({"headers": [(b"authorization", b"Bearer duplicate")]}, 401)]:
            self.assertEqual((await request(app, "health", **(tls | change)))[0], code)
            self.assertEqual((await request(app, "schedule", schedule(), **(tls | change)))[0], code)
        self.assertEqual((await request(app, "inject", {}, **tls))[0], 403)
        self.assertEqual((await request(app, "schedule", schedule(), run="other", **tls))[0], 401)

    async def test_independent_hmac_strict_schema_and_cross_run(self):
        self.assertEqual((await request(self.app, "schedule", schedule(), key=TEST))[0], 401)
        invalid = schedule()
        row = invalid["messages"][2]["bsm"]
        invalid["messages"][2] = signed("r", "bsm", row, KEYS["V1"])
        self.assertEqual((await request(self.app, "schedule", invalid))[0], 401)
        self.assertEqual((await request(self.app, "schedule", schedule(), run="new"))[0], 401)
        tampered = schedule()
        tampered["messages"][0]["bsm"]["x"] = 0.0
        self.assertEqual((await request(self.app, "schedule", tampered))[0], 401)
        for body, code in [(b'{"x":1,"x":2}', 400), (b'{"x":NaN}', 400), (b"x" * 16385, 413),
                           (schedule(V1={"seq": True}), 422), (schedule(V2={"vutId": "V3"}), 422)]:
            self.assertEqual((await request(self.app, "schedule", body))[0], code)
        self.assertEqual((await request(self.app))[0], 404)
        self.assertEqual((await request(self.app, key=TEST))[0], 401)
        self.assertEqual((await request(self.app, headers=[(b"authorization", b"x")]))[0], 401)

    async def test_all_receiver_injections_and_recovery(self):
        for kind, value, issue in [
            ("position", 300, "position_jump"), ("positionY", -200.12, "position_jump"),
            ("speed", -20, "speed_range"), ("timestamp", 99999, "timestamp_jump"),
            ("delay", 2, "delay"), ("duplicate", 0, "duplicate"), ("reorder", 0, "reorder"),
            ("drop", 0, "packet_loss"), ("disconnect", 0, "packet_loss"), ("conflict", 0, "conflict")
        ]:
            with self.subTest(kind=kind):
                for step in (1, 2):
                    await self.cycle(step, kind)
                plan = {"kind": kind, "value": value, "step": 3, "frame": 102, "vutId": "V1"}
                status, reply = await request(self.app, "inject", plan, key=TEST, run=kind)
                self.assertEqual(status, 200, reply)
                degraded = await self.cycle(3, kind)
                self.assertEqual(degraded["status"], "degraded")
                self.assertTrue(all(c["action"] == "stop" for c in degraded["commands"]))
                self.assertTrue(any(a.endswith("." + issue) for a in degraded["alerts"]))
                change = degraded["injection"]
                self.assertEqual(change["before"], schedule(3, kind)["messages"][0]["bsm"])
                if kind in ("disconnect", "drop"):
                    self.assertIsNone(change["after"])
                else:
                    self.assertNotEqual(change["after"], change["before"])
                _, query = await request(self.app, run=kind)
                self.assertTrue(query["vuts"][0]["isolated"])
                self.assertEqual(query["vuts"][0]["lastTrustedBsm"]["seq"], 2)
                self.assertEqual((await self.cycle(4, kind))["status"], "normal")
                self.assertTrue((await request(self.app, run=kind))[1]["vuts"][0]["online"])

    async def test_unknown_faults_without_injection_classification(self):
        await self.cycle()
        event = await self.cycle(2, V1={"x": 300}, V2={"speedMps": 6},
                                 V3={"seq": 1}, V4={"timestampMs": 0})
        self.assertIsNone(event["injection"])
        self.assertEqual(set(event["alerts"]),
                         {"V1.position_jump", "V2.speed_jump", "V3.duplicate", "V4.delay"})
        self.assertEqual((await self.cycle(3))["status"], "normal")

    async def test_injection_requires_real_loopback_mode_and_dedicated_key(self):
        await self.cycle()
        await self.cycle(2)
        plan = {"kind": "drop", "value": 0, "step": 3, "frame": 102, "vutId": "V1"}
        for kwargs, status in [({"key": ADMIN}, 401), ({"key": TEST, "peer": "192.0.2.5"}, 403),
                               ({"key": TEST, "headers": [(b"x-forwarded-for", b"127.0.0.1")]}, 403),
                               ({"key": TEST, "headers": [(b"forwarded", b"for=127.0.0.1")]}, 403)]:
            self.assertEqual((await request(self.app, "inject", plan, **kwargs))[0], status)
        self.assertIsNone((await self.cycle(3))["injection"])
        with self.assertRaises(ValueError):
            replace(self.cfg, mode="production")
        with self.assertRaises(ValueError):
            replace(self.cfg, test_key=ADMIN)
        prod = await self.open(replace(self.cfg, data_dir=self.cfg.data_dir / "production",
                                       mode="production", test_key=""))
        self.assertEqual((await request(prod, "inject", plan, key=TEST))[0], 403)
        self.assertEqual((await request(prod, "schedule", schedule()))[0], 200)

    async def test_ack_retry_conflict_timeout_and_restart(self):
        body = schedule()
        results = await asyncio.gather(*(request(self.app, "schedule", body) for _ in range(3)))
        self.assertEqual([r[0] for r in results], [200] * 3)
        self.assertEqual(results[0], results[1])
        self.assertEqual((await request(self.app, "schedule", body))[0], 409)
        self.assertEqual((await request(self.app, "schedule", schedule(V1={"x": 42})))[0], 409)
        self.assertEqual((await request(self.app, "schedule", schedule(2)))[0], 409)
        expected = ack(results[0][1])
        corrupted = ack(results[0][1])
        corrupted["messages"][0]["ack"]["applied"] = False
        self.assertEqual((await request(self.app, "ack", corrupted))[0], 401)
        corrupted["messages"][0] = signed("r", "ack", corrupted["messages"][0]["ack"] | {"commandId": "wrong"})
        self.assertEqual((await request(self.app, "ack", corrupted))[0], 409)
        self.now += self.cfg.ack_timeout_ms
        self.assertEqual((await request(self.app, "ack", expected))[0], 409)
        state = (await request(self.app))[1]
        self.assertFalse(state["pendingAck"])
        self.assertIn("ack_timeout", state["alerts"])
        self.assertFalse(state["vuts"][0]["online"])
        self.assertEqual(state["events"]["retry"], 2)
        self.assertEqual((await self.cycle(2))["status"], "degraded")
        self.assertEqual((await self.cycle(3, failed="V2"))["status"], "normal")
        self.assertEqual((await self.cycle(4))["status"], "degraded")
        good = await self.cycle(5)
        self.assertEqual(good["status"], "normal")
        self.assertEqual((await request(self.app, "ack", ack(good)))[0], 200)
        self.assertEqual((await request(self.app, "ack", ack(good, "V4")))[0], 409)
        state = (await request(self.app))[1]
        self.assertEqual(state["events"]["ack"], 4)
        self.assertEqual(state["events"]["schedule"], 5)
        await self.lifespan.__aexit__(None, None, None)
        restarted = await self.open(self.cfg)
        self.assertEqual((await request(restarted))[1], state)
        audit = (self.cfg.data_dir / "cloud-v1.jsonl").read_text()
        for secret in [ADMIN, TEST, *KEYS.values()]:
            self.assertNotIn(secret, audit)

    async def test_audit_fail_closed(self):
        await self.cycle()
        with patch("aw_cloud_control.journal.os.fsync", side_effect=OSError("storage failed")):
            with self.assertLogs("uvicorn.error", level="ERROR"):
                self.assertEqual((await request(self.app, "schedule", schedule(2)))[0], 503)
        self.assertEqual((await request(self.app, "health"))[0], 503)
        await self.lifespan.__aexit__(None, None, None)
        with self.assertRaises(ValueError):
            await self.open(replace(self.cfg, mode="production", test_key=""))
        path = self.cfg.data_dir / "cloud-v1.jsonl"
        path.write_bytes(path.read_bytes().replace(b'"runId":"r"', b'"runId":"q"', 1))
        with self.assertRaises(ValueError):
            await self.open(self.cfg)

    async def test_queued_plan_and_pending_dispatch_survive_restart(self):
        await self.cycle()
        await self.cycle(2)
        plan = {"kind": "speed", "value": 50, "step": 3, "frame": 102, "vutId": "V1"}
        for _ in range(2):
            self.assertEqual((await request(self.app, "inject", plan, key=TEST))[0], 200)
        self.assertEqual((await request(self.app, "inject", plan | {"value": 60}, key=TEST))[0], 409)
        self.assertEqual((await request(self.app, "schedule", schedule(4)))[0], 409)
        self.assertEqual((await request(self.app, "schedule", schedule(3) | {"timestampMs": 6000}))[0], 409)
        await self.lifespan.__aexit__(None, None, None)
        self.app = await self.open(self.cfg)
        status, scheduled = await request(self.app, "schedule", schedule(3))
        self.assertEqual(status, 200)
        self.assertEqual(scheduled["injection"]["after"]["speedMps"], 50)
        await self.lifespan.__aexit__(None, None, None)
        self.app = await self.open(self.cfg)
        self.assertEqual((await request(self.app, "schedule", schedule(3)))[1], scheduled)
        self.assertEqual((await request(self.app, "ack", ack(scheduled)))[0], 200)
        self.assertEqual((await request(self.app, "schedule", schedule(3)))[0], 409)
        self.assertEqual((await self.cycle(4))["status"], "normal")
        counts = (await request(self.app))[1]["events"]
        self.assertEqual((counts["inject"], counts["schedule"], counts["retry"]), (1, 4, 1))

    async def test_single_writer_and_torn_record_rejected(self):
        with self.assertRaises(OSError):
            with ControlService(self.cfg).running():
                self.fail("second writer must not start")
        await self.cycle()
        await self.lifespan.__aexit__(None, None, None)
        self.assertEqual((await request(self.app, "health"))[0], 503)
        path = self.cfg.data_dir / "cloud-v1.jsonl"
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            await self.open(self.cfg)
