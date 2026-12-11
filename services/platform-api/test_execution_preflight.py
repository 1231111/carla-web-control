"""R02a in-process/ASGI fixtures: no listening service or real engine calls."""
from __future__ import annotations

import asyncio
import copy
import json
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from app import main
from app.engine_gateway import EngineGatewayError
from app.execution_preflight import algorithm_binding, content_hash, same_gateway
from app.models import AlgorithmUpdate, EngineConnect
from app.scene_models import default_snapshot
from test_engine_gateway import descriptor


class ExecutionPreflightTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = ExitStack()
        self.manager = main.EngineManager()
        self.stack.enter_context(patch.object(main, "manager", self.manager))
        self.session = descriptor()
        self.gateway = Mock(observe=AsyncMock(side_effect=lambda: {
            "status": "available", "session": copy.deepcopy(self.session)}))
        self.stack.enter_context(patch.object(main, "gateway_client", self.gateway))
        self.snapshot = default_snapshot("r02-scene", "中文场景", "Town03", created_at="2026-12-04T00:00:00Z").model_dump(mode="json")
        self.scene = {"id": "r02-scene", "name": "中文场景", "snapshot": self.snapshot}
        self.version = {"id": "r02-version", "version": "v1", "snapshot": self.snapshot}
        self.algorithm = {"id": "r02-alg", "name": "Fixture algorithm", "version": 1, "type": "control", "protocol": "http",
            "contract": {"input": {"ego": {"type": "object"}}, "output": {"control": {"type": "object"}}},
            "params": {"gain": .5}, "environment": {"endpoint": "http://fixture.invalid/infer"},
            "health": "contract_valid", "updatedAt": "not version configuration", "history": []}
        self.stack.enter_context(patch.dict(main.scenarios, {self.scene["id"]: self.scene}))
        self.stack.enter_context(patch.dict(main.scenario_versions, {self.scene["id"]: [self.version]}))
        self.stack.enter_context(patch.dict(main.algorithms, {self.algorithm["id"]: self.algorithm}))
        self.task = {"id": "r02-task", "scenarioVersionId": self.version["id"],
            "algorithmVersionId": "r02-alg@v1", "executionConfig": {"executionTarget": "carla-gateway"},
            "status": "draft", "runIds": []}
        self.stack.enter_context(patch.dict(main.test_tasks, {self.task["id"]: self.task}))
        self.auto_evaluate = self.stack.enter_context(patch.object(main, "_auto_evaluate_run", AsyncMock()))
        self.replay = self.stack.enter_context(patch.object(main, "replay_store", Mock()))
        self.cfg = {"executionTarget": "carla-gateway", "scenarioId": self.scene["id"],
                    "versionId": self.version["id"], "algorithmVersionId": "r02-alg@v1"}

    async def asyncTearDown(self):
        task = self.manager._loop_task
        if task is not None and not task.done():
            task.cancel(); await asyncio.gather(task, return_exceptions=True)
        self.stack.close()

    def checks(self, report):
        return {row["name"]: row for row in report["checks"]}

    async def test_run_write_routes_enforce_existing_roles_before_a_manager_action(self):
        routes = {
            "": "create_run", "/start": "start_run", "/pause": "pause_run", "/resume": "resume_run",
            "/stop": "stop_run", "/step": "step_once", "/restart": "restart_run", "/fixture/retry": "retry_run",
            "/participants/fixture/trigger": "trigger_participant",
        }
        manager = Mock(run_record={"id": "fixture", "state": "READY"}, snapshot=AsyncMock(return_value={"status": "ready"}))
        for method in routes.values():
            setattr(manager, method, AsyncMock(return_value={"state": "READY"}))
        users = {"run-role-viewer": {"role": "viewer"}, "run-role-operator": {"role": "operator"}}

        async def call(method, suffix, identity):
            sent = []
            path = "/api/v1/engine/run" + suffix
            headers = [(b"content-type", b"application/json")]
            if identity is not None:
                headers.append((b"x-aw-user", identity.encode()))
            async def receive():
                return {"type": "http.request", "body": b"{}", "more_body": False}
            async def send(message):
                sent.append(message)
            await main.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"", "headers": headers,
                "client": ("fixture", 1), "server": ("fixture", 80)}, receive, send)
            return sent[0]["status"]

        with patch.object(main, "manager", manager), patch.dict(main.users, users):
            for route, method in routes.items():
                with self.subTest(route=route):
                    self.assertEqual(await call("POST", route, "run-role-viewer"), 403)
                    self.assertEqual(await call("POST", route, "run-role-unknown"), 403)
                    dispatch = getattr(manager, method)
                    dispatch.assert_not_awaited()
                    for authorized in ("run-role-operator", "admin", None):
                        self.assertEqual(await call("POST", route, authorized), 200)
                    self.assertEqual(dispatch.await_count, 3)
            self.assertEqual(await call("GET", "/fixture", "run-role-viewer"), 200)

    def forbid_adapter(self):
        adapter = Mock()
        for name in ("connect", "start_run", "load_scenario", "set_environment", "step",
                     "pause_run", "resume_run", "stop_run", "apply_vehicle_control", "disconnect"):
            setattr(adapter, name, AsyncMock(side_effect=AssertionError(f"unexpected adapter {name}")))
        adapter.snapshot.side_effect = AssertionError("Demo snapshot must not be associated with gateway")
        self.manager.adapter = adapter
        self.stack.enter_context(patch.object(main, "_connect_demo", AsyncMock(side_effect=AssertionError("Demo fallback forbidden"))))
        self.stack.enter_context(patch.object(main, "_connect_carla", AsyncMock(side_effect=AssertionError("old CARLA adapter forbidden"))))
        self.stack.enter_context(patch.object(self.manager, "_snapshot_to_run_config", Mock(side_effect=AssertionError("legacy config branch forbidden"))))
        return adapter

    async def test_preflight_has_no_business_side_effects_and_freezes_complete_bindings(self):
        before = copy.deepcopy(self.task)
        self.forbid_adapter()
        report = await self.manager.execution_preflight(self.cfg)
        self.assertIsNone(self.manager.run_record)
        self.assertEqual(self.task, before)
        self.assertFalse(report["executionReady"])
        self.assertTrue(self.checks(report)["scene_binding"]["passed"])
        self.assertTrue(self.checks(report)["algorithm_contract"]["passed"])
        self.assertFalse(self.checks(report)["algorithm_runtime"]["passed"])
        self.assertFalse(self.checks(report)["platform_execution_transport"]["passed"])
        binding = report["binding"]
        self.assertEqual(binding["scene"]["snapshotHash"], main._snapshot_hash(self.snapshot))
        self.assertEqual(binding["algorithm"]["snapshot"]["params"], {"gain": .5})
        self.assertNotIn("health", binding["algorithm"]["snapshot"])
        self.assertNotIn("updatedAt", binding["algorithm"]["snapshot"])
        self.algorithm["params"]["gain"] = 999
        self.snapshot["metadata"]["name"] = "changed"
        self.assertEqual(binding["algorithm"]["snapshot"]["params"]["gain"], .5)
        self.assertEqual(binding["scene"]["snapshotHash"], content_hash(binding["scene"]["snapshot"]))
        self.assertIsNone(self.manager.run_id)
        self.replay.save.assert_not_called(); self.auto_evaluate.assert_not_called()

    async def test_gateway_create_start_retry_restart_and_actions_never_call_demo(self):
        adapter = self.forbid_adapter()
        self.manager.run_id = "old-demo-execution"
        self.manager.run_record = {"state": "COMPLETED"}
        record = await self.manager.create_run(self.cfg)
        self.assertEqual(record["engine"], "carla-gateway")
        self.assertEqual(record["state"], "CREATED")
        self.assertEqual([row["state"] for row in record["history"]], ["CREATED", "VALIDATING", "CREATED"])
        self.assertIsNone(record["runId"]); self.assertIsNone(self.manager.run_id)
        self.assertEqual(record["snapshotHash"], record["executionBinding"]["scene"]["snapshotHash"])
        self.assertEqual(record["targetOrigin"], "explicit")
        snap = await self.manager.snapshot()
        self.assertEqual((snap["source"], snap["frameId"], snap["simulationTime"], snap["runId"]),
                         ("carla-gateway", None, None, None))
        status = (await main.engine_status())["data"]
        self.assertEqual(status["adapter"], "carla-gateway"); self.assertIsNone(status["run"])
        for action in (lambda: self.manager.start_run({}), self.manager.restart_run,
                       self.manager.pause_run, self.manager.resume_run, self.manager.stop_run,
                       self.manager.step_once, lambda: self.manager.trigger_participant("id"),
                       self.manager.disconnect, lambda: self.manager._begin_execution(record)):
            with self.assertRaises(HTTPException): await action()
        record["state"] = "FAILED"  # isolated failure fixture, not a real execution
        self.assertEqual((await self.manager.retry_run(record["id"]))["state"], "CREATED")
        for call in adapter.mock_calls:
            self.fail(f"adapter was called: {call}")
        self.assertIsNone(self.manager._recorder)
        self.replay.save.assert_not_called(); self.auto_evaluate.assert_not_called()

    async def test_retry_retains_scene_algorithm_and_identity_even_when_stores_change(self):
        self.forbid_adapter()
        record = await self.manager.create_run(self.cfg)
        frozen = copy.deepcopy(record["executionBinding"])
        self.snapshot["environment"]["weather"] = "rain"
        self.algorithm["params"]["gain"] = 20
        self.session["clock"]["frame"] += 10
        record["state"] = "FAILED"
        await self.manager.retry_run(record["id"])
        self.assertTrue(self.checks(record["precheck"])["gateway_identity"]["passed"])
        self.assertEqual(record["executionBinding"], frozen)
        self.session["source"]["egoId"] = 50
        record["state"] = "FAILED"
        await self.manager.retry_run(record["id"])
        self.assertFalse(self.checks(record["precheck"])["gateway_identity"]["passed"])
        self.assertEqual(record["executionBinding"], frozen)
        self.assertEqual(record["state"], "CREATED")

    async def test_offline_gateway_keeps_available_parts_without_later_silent_rebinding(self):
        self.forbid_adapter()
        self.gateway.observe.side_effect = EngineGatewayError("gateway_unreachable", "fixture offline")
        record = await self.manager.create_run(self.cfg)
        binding = copy.deepcopy(record["executionBinding"])
        self.assertIsNotNone(binding["scene"]); self.assertIsNotNone(binding["algorithm"])
        self.assertIsNone(binding["gateway"])
        self.gateway.observe.side_effect = lambda: {"session": copy.deepcopy(self.session)}
        record["state"] = "FAILED"
        await self.manager.retry_run(record["id"])
        self.assertFalse(self.checks(record["precheck"])["gateway_identity"]["passed"])
        self.assertEqual(record["executionBinding"], binding)

    async def test_missing_bindings_never_fill_during_retry(self):
        self.forbid_adapter()
        record = await self.manager.create_run({"executionTarget": "carla-gateway"})
        self.assertIsNone(record["executionBinding"]["scene"])
        self.assertIsNone(record["executionBinding"]["algorithm"])
        record["state"] = "FAILED"
        await self.manager.retry_run(record["id"])
        self.assertIsNone(record["executionBinding"]["scene"])
        self.assertIsNone(record["executionBinding"]["algorithm"])

    async def test_capabilities_true_stale_clock_and_contract_do_not_grant_execution(self):
        self.session["capabilities"] = dict.fromkeys(self.session["capabilities"], True)
        report = await self.manager.execution_preflight(self.cfg)
        self.assertTrue(self.checks(report)["gateway_run_lifecycle"]["passed"])
        self.assertFalse(report["executionReady"])
        self.session["clock"]["ageMs"] = 999999
        self.algorithm["contract"]["output"]["control"]["type"] = "banana"
        report = await self.manager.execution_preflight(self.cfg)
        self.assertFalse(self.checks(report)["gateway_clock"]["passed"])
        self.assertFalse(self.checks(report)["algorithm_contract"]["passed"])

    async def test_expected_identity_is_strict_and_source_generations_are_checked(self):
        for mutate in (lambda e: e["source"].update(worldId=13359419336507122940),
                lambda e: e["source"].update(egoId=True), lambda e: e.pop("sensors"),
                lambda e: e["sensors"].__setitem__(0, None),
                lambda e: e["sensors"][0].update(generation=True),
                lambda e: e["sensors"][0].update(generation=999),
                lambda e: e.update(gatewayId="bad")):
            expected = copy.deepcopy(self.session); mutate(expected)
            report = await self.manager.execution_preflight({**self.cfg, "expectedGateway": expected})
            self.assertFalse(self.checks(report)["gateway_identity"]["passed"])
            self.assertIsNone(report["binding"]["gateway"])
        self.assertFalse(same_gateway({}, self.session))

    async def test_invalid_target_and_legacy_preflight_do_not_observe_gateway(self):
        for target in (False, "CARLA", "", "carla", {}, []):
            with self.subTest(target=target), self.assertRaises((ValueError, HTTPException)):
                await self.manager.create_run({"executionTarget": target})
        for target in (None, "demo"):
            report = await self.manager.execution_preflight({"executionTarget": target})
            self.assertFalse(report["executionReady"])
        self.gateway.observe.assert_not_awaited()
        with self.assertRaises(HTTPException): await main.engine_connect(EngineConnect(adapter="carla-gateway"))
        self.gateway.observe.assert_not_awaited()

    async def test_task_submit_carries_target_algorithm_and_does_not_mutate_task_on_block(self):
        self.forbid_adapter()
        before = copy.deepcopy(self.task)
        with self.assertRaises(HTTPException): await main._submit_test_task(self.task)
        self.assertEqual(self.task, before)
        record = self.manager.run_record
        self.assertEqual(record["executionTarget"], "carla-gateway")
        self.assertEqual(record["algorithmVersionId"], self.task["algorithmVersionId"])
        self.assertEqual(record["executionBinding"]["algorithm"]["reference"], "r02-alg@v1")
        report = (await main.test_task_execution_preflight(self.task["id"]))["data"]
        self.assertFalse(report["executionReady"])
        self.assertEqual(self.task, before)

    async def test_algorithm_parameter_and_environment_updates_have_complete_old_versions(self):
        self.stack.enter_context(patch.object(main, "_require_perm", return_value={"id": "fixture"}))
        self.stack.enter_context(patch.object(main, "_mgmt_persist"))
        self.stack.enter_context(patch.object(main, "_audit"))
        old = algorithm_binding(self.algorithm)
        await main.update_algorithm(None, self.algorithm["id"], AlgorithmUpdate(params={"gain": .8}))
        self.assertEqual(self.algorithm["version"], 2)
        historical, version = main._resolve_algorithm_version("r02-alg@v1")
        self.assertEqual(version, 1)
        self.assertEqual(algorithm_binding(historical), old)
        await main.update_algorithm(None, self.algorithm["id"], AlgorithmUpdate(environment={"endpoint": "http://new.invalid"}))
        self.assertEqual(self.algorithm["version"], 3)
        second, _ = main._resolve_algorithm_version("r02-alg@v2")
        self.assertEqual(second["environment"]["endpoint"], "http://fixture.invalid/infer")
        self.assertNotIn("health", second)

    async def test_incomplete_old_algorithm_version_never_uses_current_configuration(self):
        self.algorithm.update(version=2, history=[{"version": 1, "contract": self.algorithm["contract"],
                                                 "type": "control", "protocol": "http"}])
        with self.assertRaisesRegex(HTTPException, "complete configuration"):
            main._resolve_algorithm_version("r02-alg@v1")
        report = await self.manager.execution_preflight(self.cfg)
        self.assertIsNone(report["binding"]["algorithm"])
        self.assertFalse(self.checks(report)["algorithm_binding"]["passed"])

    async def test_explicit_demo_and_legacy_compatibility_stay_labelled_and_target_cannot_change(self):
        record = await self.manager.create_run({"executionTarget": "demo"})
        self.assertEqual(record["state"], "READY")
        self.assertEqual(record["targetOrigin"], "explicit")
        with self.assertRaises(HTTPException):
            await self.manager.start_run({"executionTarget": "carla-gateway"})
        await self.manager.stop_run()
        record = await self.manager.create_run({})
        self.assertIsNone(record["executionTarget"])
        self.assertEqual(record["targetOrigin"], "legacy")
        self.gateway.observe.assert_not_awaited()

    async def test_concurrent_creation_has_no_queue_or_manager_overwrite(self):
        entered, gate = asyncio.Event(), asyncio.Event()
        async def slow():
            entered.set(); await gate.wait()
            return {"session": copy.deepcopy(self.session)}
        self.gateway.observe.side_effect = slow
        pending = asyncio.create_task(self.manager.create_run(self.cfg))
        await entered.wait()
        with self.assertRaises(HTTPException): await self.manager.create_run({"executionTarget": "demo"})
        gate.set()
        self.assertEqual((await pending)["executionTarget"], "carla-gateway")

    async def test_creation_cancellation_releases_admission_without_replacing_terminal_history(self):
        terminal = {"id": "old-record", "state": "COMPLETED", "runId": "old-execution"}
        self.manager.run_record = terminal; self.manager.run_id = "old-execution"
        entered = asyncio.Event()
        async def slow():
            entered.set(); await asyncio.Event().wait()
        self.gateway.observe.side_effect = slow
        pending = asyncio.create_task(self.manager.create_run(self.cfg))
        await entered.wait(); pending.cancel()
        with self.assertRaises(asyncio.CancelledError): await pending
        self.assertIs(self.manager.run_record, terminal)
        self.assertEqual(self.manager.run_id, "old-execution")
        self.assertFalse(self.manager._creating_run)
        self.gateway.observe.side_effect = lambda: {"session": copy.deepcopy(self.session)}
        self.assertEqual((await self.manager.create_run(self.cfg))["engine"], "carla-gateway")

    async def test_illegal_gateway_retry_restart_start_have_zero_record_mutation(self):
        self.forbid_adapter()
        record = await self.manager.create_run(self.cfg)
        original = copy.deepcopy(record)
        observed = self.gateway.observe.await_count
        for action in (lambda: self.manager.retry_run(record["id"]), self.manager.restart_run,
                       lambda: self.manager.start_run({}), lambda: self.manager.create_run({})):
            with self.assertRaises(HTTPException): await action()
            self.assertEqual(record, original)
        self.assertEqual(self.gateway.observe.await_count, observed)
        for terminal in ("FAILED", "STOPPED", "COMPLETED"):
            record["state"] = terminal
            frozen = copy.deepcopy(record)
            with self.assertRaises(HTTPException): await self.manager.start_run({})
            with self.assertRaises(HTTPException): await self.manager.restart_run()
            self.assertEqual(record, frozen)
        self.assertEqual(self.gateway.observe.await_count, observed)

    async def test_concurrent_start_is_rejected_before_second_adapter_call(self):
        record = await self.manager.create_run({"executionTarget": "demo"})
        entered, gate = asyncio.Event(), asyncio.Event()
        async def slow(config):
            entered.set(); await gate.wait()
            return {"runId": "isolated-fixture-execution"}
        start = AsyncMock(side_effect=slow)
        self.stack.enter_context(patch.object(self.manager.adapter, "start_run", start))
        self.stack.enter_context(patch.object(self.manager, "_loop", AsyncMock()))
        pending = asyncio.create_task(self.manager.start_run({}))
        await entered.wait()
        with self.assertRaises(HTTPException): await self.manager.start_run({"durationSec": 10})
        self.assertIsNone(record["durationSec"])
        self.assertIsNone(record["runId"])
        self.assertEqual(start.await_count, 1)
        gate.set()
        self.assertEqual((await pending)["state"], "RUNNING")
        self.assertEqual(start.await_count, 1)

    async def test_cancelled_adapter_start_is_unknown_and_does_not_claim_execution(self):
        record = await self.manager.create_run({"executionTarget": "demo"})
        entered = asyncio.Event()
        async def blocked(config):
            entered.set(); await asyncio.Event().wait()
        self.stack.enter_context(patch.object(self.manager.adapter, "start_run", AsyncMock(side_effect=blocked)))
        pending = asyncio.create_task(self.manager.start_run({}))
        await entered.wait(); pending.cancel()
        with self.assertRaises(asyncio.CancelledError): await pending
        self.assertEqual(record["state"], "FAILED")
        self.assertIn("unknown", record["stateReason"])
        self.assertIsNone(record["runId"])
        self.assertIsNone(self.manager._recorder)
        self.assertTrue(self.manager._start_outcome_unknown)
        with self.assertRaises(HTTPException): await self.manager.start_run({"executionTarget": "demo"})
        with self.assertRaises(HTTPException): await self.manager.create_run({"executionTarget": "demo"})

    async def test_start_revalidates_record_ownership_after_awaiting_adapter_lock(self):
        record = await self.manager.create_run({"executionTarget": "demo"})
        start = self.stack.enter_context(patch.object(self.manager.adapter, "start_run", AsyncMock()))
        await self.manager.lock.acquire()
        pending = asyncio.create_task(self.manager.start_run({}))
        await asyncio.sleep(0)
        self.manager.run_record = copy.deepcopy(record)
        self.manager.lock.release()
        with self.assertRaises(HTTPException): await pending
        start.assert_not_awaited()
        self.assertEqual(record["state"], "READY")

    async def test_invalid_start_receipts_never_leave_ready_for_duplicate_execution(self):
        for receipt in (None, {}, {"runId": None}, {"runId": True}, {"runId": ""}, {"runId": " "}, {"runId": "x" * 257}):
            with self.subTest(receipt=receipt):
                isolated = main.EngineManager()
                with patch.object(main, "manager", isolated):
                    record = await isolated.create_run({"executionTarget": "demo"})
                    with patch.object(isolated.adapter, "start_run", AsyncMock(return_value=receipt)) as start:
                        with self.assertRaises(HTTPException): await isolated.start_run({})
                        self.assertEqual(record["state"], "FAILED")
                        self.assertIn("unknown", record["stateReason"])
                        self.assertTrue(isolated._start_outcome_unknown)
                        self.assertIsNone(record["runId"])
                        self.assertIsNone(isolated._recorder)
                        with self.assertRaises(HTTPException): await isolated.start_run({})
                        with self.assertRaises(HTTPException): await isolated.create_run({"executionTarget": "demo"})
                        self.assertEqual(start.await_count, 1)

    async def test_exception_after_adapter_submission_is_unknown_without_retry(self):
        for exception in (HTTPException(503, "fixture error after submitted write"), RuntimeError("fixture native error")):
            with self.subTest(exception=type(exception).__name__):
                isolated = main.EngineManager()
                with patch.object(main, "manager", isolated):
                    record = await isolated.create_run({"executionTarget": "demo"})
                    with patch.object(isolated.adapter, "start_run", AsyncMock(side_effect=exception)) as start:
                        with self.assertRaises(HTTPException): await isolated.start_run({})
                        self.assertEqual(record["state"], "FAILED")
                        self.assertTrue(isolated._start_outcome_unknown)
                        self.assertIsNone(record["runId"])
                        self.assertIsNone(isolated._recorder)
                        with self.assertRaises(HTTPException): await isolated.start_run({})
                        self.assertEqual(start.await_count, 1)

    async def test_gateway_run_cannot_sample_demo_for_evaluation_or_stream(self):
        adapter = self.forbid_adapter()
        record = await self.manager.create_run(self.cfg)
        # Even an inconsistent caller-supplied execution ID cannot open the
        # Demo sampler for a record whose immutable target is the gateway.
        record["runId"] = "fixture-no-real-execution"
        self.replay.load.side_effect = FileNotFoundError
        with patch.object(main, "_node_info", return_value={}):
            sources = await main._gather_evaluation_sources(record["runId"])
        self.assertIsNone(sources["scan"])
        self.assertIsNone(sources["stepStats"])
        self.assertIsNone(sources["latencyStats"])
        socket = Mock(accept=AsyncMock(), send_json=AsyncMock(), close=AsyncMock())
        await main.ws_run(socket, "fixture")
        socket.close.assert_awaited_once_with(code=4409)
        self.assertEqual(socket.send_json.await_args.args[0]["type"], "error")
        self.assertEqual(adapter.mock_calls, [])

    async def test_algorithm_protocol_and_contract_updates_preserve_previous_configuration(self):
        self.stack.enter_context(patch.object(main, "_require_perm", return_value={"id": "fixture"}))
        self.stack.enter_context(patch.object(main, "_mgmt_persist"))
        self.stack.enter_context(patch.object(main, "_audit"))
        old = algorithm_binding(self.algorithm)
        await main.update_algorithm(None, self.algorithm["id"], AlgorithmUpdate(protocol="grpc",
            contract={"input": {"image": {"type": "object"}}, "output": {"path": {"type": "array"}}}))
        historical, _ = main._resolve_algorithm_version("r02-alg@v1")
        self.assertEqual(algorithm_binding(historical), old)
        self.assertEqual(self.algorithm["version"], 2)

    async def test_shared_gateway_client_identity_and_new_task_target_validation(self):
        from app.engine_gateway import gateway_client as singleton
        from app import engine_gateway_controller
        route = engine_gateway_controller.create_engine_gateway_router(lambda value: value).routes[0]
        values = [cell.cell_contents for cell in route.endpoint.__closure__]
        self.assertTrue(any(value is singleton for value in values))
        for target in (False, "carla", "typo"):
            self.assertTrue(main._validate_execution_config({"executionTarget": target}))
        self.assertEqual(main._validate_execution_config({"executionTarget": "carla-gateway"}), [])
        self.task["executionConfig"] = {}
        view = main._task_view(self.task)
        self.assertIsNone(view["executionTarget"])
        self.assertEqual(view["targetOrigin"], "legacy")

    async def test_asgi_preflight_routes_validate_target_without_mutating_run(self):
        async def call(method, path, body=None):
            sent = []
            async def receive(): return {"type": "http.request", "body": json.dumps(body or {}).encode(), "more_body": False}
            async def send(value): sent.append(value)
            await main.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
                "headers": [(b"content-type", b"application/json")] if body is not None else [],
                "client": ("fixture", 1), "server": ("fixture", 80)}, receive, send)
            return sent[0]["status"], json.loads(b"".join(v.get("body", b"") for v in sent[1:]))
        status, response = await call("POST", "/api/v1/engine/preflight", self.cfg)
        self.assertEqual(status, 200); self.assertFalse(response["data"]["executionReady"])
        self.assertEqual(response["code"], 0)
        status, response = await call("GET", "/api/v1/test-tasks/r02-task/preflight")
        self.assertEqual(status, 200); self.assertEqual(response["data"]["executionTarget"], "carla-gateway")
        status, response = await call("POST", "/api/v1/engine/preflight", {"executionTarget": "typo"})
        self.assertEqual(status, 422)
        self.assertIsNone(self.manager.run_record)


if __name__ == "__main__":
    unittest.main()
