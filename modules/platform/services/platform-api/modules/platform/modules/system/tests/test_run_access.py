"""ASGI boundary tests. Ephemeral credentials only, no engine or listener."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_run_access.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import hashlib
import json
import os
import secrets
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import main


def credentials(roles):
    tokens = {user: secrets.token_urlsafe(32) for user in roles}
    config = {user: {"role": role, "sha256": hashlib.sha256(tokens[user].encode()).hexdigest()}
              for user, role in roles.items()}
    return tokens, json.dumps(config)


class RunAccessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        roles = {"operator": "operator", "another": "operator", "readonly": "viewer"}
        self.tokens, self.policy = credentials(roles)
        self.enterContext(patch.dict(os.environ, AW_HIL_RUN_IDENTITIES=self.policy))
        self.record = {"id": "owned", "state": "READY", "ownerId": "operator", "taskId": "fixture"}
        self.manager = Mock(run_record=self.record, stop_run=AsyncMock(return_value=self.record),
                            reconcile_gateway=AsyncMock(return_value=self.record),
                            start_run=AsyncMock(return_value=self.record))
        self.store = Mock()
        self.enterContext(patch.multiple(main, manager=self.manager, management_store=self.store,
            users={key: {"id": key, "name": key, "role": role} for key, role in roles.items()},
            audit_log_entries=[]))

    async def call(self, suffix, user=None, *, method="POST", token=None, extra=()):
        path = suffix if suffix.startswith("/api/") else "/api/v1/engine/run" + suffix
        headers = [(b"content-type", b"application/json")]
        if user:
            headers.append((b"x-aw-user", user.encode()))
        if token is None:
            token = self.tokens.get(user)
        if token:
            headers.append((b"authorization", ("Bearer " + token).encode()))
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def send(message):
            sent.append(message)

        await main.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "scheme": "http", "path": path, "method": method, "raw_path": path.encode(),
            "query_string": b"", "client": ("fixture", 1), "headers": headers + list(extra)}, receive, send)
        data = json.loads(b"".join(m.get("body", b"") for m in sent))
        for secret in self.tokens.values():
            self.assertNotIn(secret, str(data))
        return sent[0]["status"], data

    async def test_no_implicit_admin_no_role_or_header_spoofing(self):
        for user, token, extra, code in [(None, "", (), 401), ("admin", "", (), 401),
                ("another", self.tokens["operator"], (), 401),
                ("operator", None, [(b"x-aw-user", b"operator")], 401),
                ("operator", None, [(b"authorization", b"Bearer duplicate")], 401),
                ("readonly", None, (), 403), ("another", None, (), 409)]:
            with self.subTest(user=user, status=code):
                self.assertEqual((await self.call("/stop", user, token=token, extra=extra))[0], code)
        self.manager.stop_run.assert_not_awaited()
        self.assertEqual((await self.call("/owned", method="GET"))[0], 401)
        self.assertEqual((await self.call("/owned", "readonly", method="GET"))[0], 200)
        self.assertEqual((await self.call("/owned/reconcile", "readonly", method="GET"))[0], 403)
        self.assertEqual((await self.call("/owned/reconcile", "another", method="GET"))[0], 409)
        self.manager.reconcile_gateway.assert_not_awaited()
        self.assertEqual((await self.call("/owned/reconcile", "operator", method="GET"))[0], 200)
        self.manager.reconcile_gateway.assert_awaited_once_with("owned")
        self.assertEqual(main.audit_log_entries[-1]["actorId"], "operator")
        self.assertNotIn(self.tokens["operator"], repr(self.store.mock_calls))

    async def test_bad_or_ambiguous_configuration_fails_closed(self):
        bad = json.loads(self.policy)
        bad["another"]["sha256"] = bad["operator"]["sha256"]
        for value in ("", "{}","{", json.dumps(bad), '{"x":{},"x":{}}'):
            with patch.dict(os.environ, AW_HIL_RUN_IDENTITIES=value):
                self.assertEqual((await self.call("/start", "operator"))[0], 503)
        self.manager.start_run.assert_not_awaited()
        self.record.pop("ownerId")
        self.assertEqual((await self.call("/stop", "operator"))[0], 409)
        self.manager.stop_run.assert_not_awaited()

    async def test_audit_disk_full_blocks_start_but_not_owner_braking(self):
        self.store.save.side_effect = OSError("disk full")
        with self.assertLogs(level="ERROR"):
            self.assertEqual((await self.call("/start", "operator"))[0], 503)
            self.assertEqual((await self.call("/stop", "operator"))[0], 200)
        self.manager.start_run.assert_not_awaited()
        self.manager.stop_run.assert_awaited_once()
        self.assertTrue(self.record["auditIncomplete"])
        self.assertEqual(main.audit_log_entries, [])

    async def test_restore_probe_only_sees_released_terminal_state(self):
        path = "/api/v1/engine/status"
        self.manager._gateway_action_busy = self.manager._creating_run = False
        self.manager._active_gateway_loop.return_value = False
        state = {"released": True, "lease": None, "pending": None}
        self.record.update(state="FAILED", gatewayExecution=state)
        with patch.object(main, "_engine_view", AsyncMock(return_value=(False, {}, None))):
            status, body = await self.call(path, method="GET")
            self.assertEqual(status, 200)
            self.assertEqual(body["data"]["runRecord"], {"state": "FAILED"})
            self.assertIsNone(body["data"]["run"])
            self.assertNotIn("owned", str(body))
            self.assertEqual((await self.call("/state", method="GET"))[0], 401)
            for key, value in (("pending", {}), ("lease", {}), ("recoveryOnly", True), ("released", False)):
                with patch.dict(state, {key: value}):
                    self.assertEqual((await self.call(path, method="GET"))[0], 401)
            self.manager._creating_run = True
            self.assertEqual((await self.call(path, method="GET"))[0], 409)

    async def test_idle_health_cannot_follow_new_owner_during_gateway_read(self):
        self.manager._gateway_action_busy = self.manager._creating_run = False
        self.manager._active_gateway_loop.return_value = False
        self.manager.run_record = None

        async def change_owner():
            self.manager.run_record = self.record
            return False, {}, None

        with patch.object(main, "_engine_view", change_owner):
            status, body = await self.call("/api/v1/engine/status", method="GET")
            self.assertEqual(status, 409)
            self.assertNotIn("owned", str(body))

    async def test_creation_audit_is_linked_to_fresh_record_and_scoped_to_request(self):
        self.record["state"] = "FAILED"
        binding = dict(scenarioId="scene", scenarioName="scene", versionId="v", version=1,
                       snapshotId="snapshot", snapshotHash="a" * 64)
        cfg = dict(npcCount=0, seed=1, timeScale=1, dynamicsModel="carla", participants=None)

        async def replace(_):
            fresh = main.EngineManager._new_run_record(self.manager, binding, cfg)
            self.manager.run_record = fresh
            return fresh

        self.manager.retry_run = AsyncMock(side_effect=replace)
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            status, response = await self.call("/owned/retry", "operator")
        self.assertEqual(status, 200)
        record = response["data"]
        self.assertEqual(record["ownerId"], "operator")
        self.assertEqual(record["creationRequestId"], main.audit_log_entries[-1]["detail"])
        self.assertIn("record=" + record["id"], logs.output[-1])
        self.assertIsNone(main.run_access.request_id.get())
        self.assertIsNone(main.run_access.principal.get())

    def test_bounded_authentication_budget(self):
        from app.run_access import authenticate
        from starlette.datastructures import Headers
        headers = Headers({"X-AW-User": "operator", "Authorization": "Bearer " + self.tokens["operator"]})
        times = []
        for _ in range(1000):
            start = time.perf_counter_ns()
            actor = authenticate(headers, main.users)
            times.append(time.perf_counter_ns() - start)
            self.assertEqual(actor["role"], "operator")
        print("run_access P95 us", sorted(times)[949] / 1000)
        self.assertLess(sorted(times)[949], 5_000_000)
