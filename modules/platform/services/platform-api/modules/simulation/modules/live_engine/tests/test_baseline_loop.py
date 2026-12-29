"""Bounded functional baseline orchestration through the actual gateway chain."""
from __future__ import annotations

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))



import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
import asyncio
import base64
import copy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from fastapi import FastAPI
from unittest.mock import patch

from fastapi import HTTPException

from modules.simulation.modules.live_engine.tests.test_gateway_execution_chain import ActualGatewayChainTests
from modules.simulation.modules.live_engine.tests.test_gateway_execution_chain import AsgiWire
from app import main
from app.models import CaptureExistingScenarioRequest
from app.native_scene_models import validate_scene_snapshot
from test_pid_baseline_chain import make_chain
from interfaces.http.engine_execution_controller import create_engine_execution_router
from application.runtime.brake_service_client import RemoteBrakePlugin
from application.runtime.wasm_brake_plugin import WasmBrakePlugin
import test_brake_service_client as http_fixture
from app.braking_plugin_contract import braking_contract


class BaselineLoopTests(ActualGatewayChainTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.algorithm.update(type="control", protocol="none")
        self.algorithm["params"] = {"runtime": "carla-pid-baseline/v1", "targetSpeedKmh": 5,
            "lookaheadM": 4, "maxSteps": 40}
        self.algorithm["environment"] = {"runtime": "carla-python-api", "controlSource": "map-ground-truth-baseline"}
        profile = {"id": "dyn-fixture", "type": "vehicle", "version": 1, "history": [],
                   "config": {"model": "tesla-model3", "nativePhysics": {
                       "schemaVersion": "aw-hil.native-dynamics/2",
                       "blueprintId": "vehicle.tesla.model3", "source": "fixture",
                       "params": {"massKg": 1550.0}}}}
        self.stack.enter_context(patch.dict(main.resources, {"dyn-fixture": profile}))

    async def running(self):
        record = await self.initialized()
        await self.manager.start_run({})
        return record

    async def test_loop_runs_bounded_confirmed_steps_and_stops_without_demo_or_clock_fabrication(self):
        record = await self.running()
        began = record["gatewayExecution"]["clock"]["simulationTime"]
        await self.manager.start_baseline_loop(record["id"], 3)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        loop = record["baselineLoop"]
        self.assertEqual(loop["state"], "stopped")
        self.assertEqual(loop["completedSteps"], 3)
        self.assertEqual(len(loop["stepWallMs"]), 3)
        self.assertGreater(loop["totalWallMs"], 0)
        self.assertAlmostEqual(record["gatewayExecution"]["clock"]["simulationTime"] - began, .225)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])
        self.assertIsNone(self.manager._active_gateway_loop())
        self.assertIsNotNone(record["gatewayExecution"]["lease"])
        self.auto_evaluate.assert_not_called()
        self.replay.save.assert_not_called()

    async def test_loop_pause_waits_current_owned_step_then_sends_one_pause(self):
        record = await self.running()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.client.execute_request
        async def held(method, path, payload=None):
            if method == "POST" and path.endswith("/command") and payload.get("action") == "advance":
                entered.set(); await release.wait()
            return await original(method, path, payload)
        with patch.object(self.client, "execute_request", side_effect=held):
            await self.manager.start_baseline_loop(record["id"], 20)
            await entered.wait()
            pause = asyncio.create_task(self.manager.pause_run())
            await asyncio.sleep(0)
            self.assertFalse(pause.done())
            release.set()
            await pause
        self.assertEqual(record["state"], "PAUSED")
        self.assertEqual(record["baselineLoop"]["completedSteps"], 1)
        self.assertEqual(record["baselineLoop"]["state"], "paused")
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertEqual(self.provider_calls.count("pause"), 1)

    async def test_concurrent_stop_then_pause_never_demotes_stop_intent(self):
        record = await self.running()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.client.execute_request
        async def held(method, path, payload=None):
            if method == "POST" and path.endswith("/command") and payload.get("action") == "advance":
                entered.set(); await release.wait()
            return await original(method, path, payload)
        with patch.object(self.client, "execute_request", side_effect=held):
            await self.manager.start_baseline_loop(record["id"], 20)
            await entered.wait()
            stop = asyncio.create_task(self.manager.stop_run())
            await asyncio.sleep(0)
            pause = asyncio.create_task(self.manager.pause_run())
            await asyncio.sleep(0)
            self.assertEqual(self.manager._gateway_loop_requested_action, "stop")
            release.set()
            stopped, paused_response = await asyncio.gather(stop, pause)
        self.assertEqual(stopped["state"], "STOPPED")
        self.assertEqual(paused_response["state"], "STOPPED")
        self.assertEqual(self.provider_calls.count("stop"), 1)
        self.assertEqual(self.provider_calls.count("pause"), 0)

    async def test_stop_arriving_after_pause_submission_waits_then_confirms_stopped(self):
        record = await self.running()
        paused, release = asyncio.Event(), asyncio.Event()
        step, first = asyncio.Event(), True
        original = self.client.execute_request
        async def held(method, path, payload=None):
            nonlocal first
            if method == "POST" and path.endswith("/command"):
                if payload.get("action") == "advance" and first:
                    first = False; step.set()
                    await asyncio.sleep(.01)
                if payload.get("action") == "pause":
                    paused.set(); await release.wait()
            return await original(method, path, payload)
        with patch.object(self.client, "execute_request", side_effect=held):
            await self.manager.start_baseline_loop(record["id"], 20)
            await step.wait()
            pause = asyncio.create_task(self.manager.pause_run())
            await paused.wait()
            stop = asyncio.create_task(self.manager.stop_run())
            await asyncio.sleep(0)
            release.set()
            await asyncio.gather(pause, stop)
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls.count("pause"), 1)
        self.assertEqual(self.provider_calls.count("stop"), 1)

    async def test_loop_unknown_step_stops_advancing_and_only_reads_reconciliation(self):
        record = await self.running()
        self.wire.lose = "/api/engine/execution/command"
        await self.manager.start_baseline_loop(record["id"], 10)
        await self.manager._gateway_loop_task
        self.assertEqual(record["baselineLoop"]["state"], "reconciled-stop-required")
        self.assertEqual(record["baselineLoop"]["completedSteps"], 0)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertEqual(self.provider_calls.count("stop"), 0)
        commands = [row[2]["action"] for row in self.wire.calls if row[0] == "POST" and row[1].endswith("/command")]
        self.assertEqual(commands, ["initialize", "start", "advance"])
        self.assertEqual(record["state"], "RUNNING")

    async def test_loop_lost_stop_receipt_reconciles_terminal_summary_as_stopped(self):
        record = await self.running()
        original = self.client.execute_request
        async def lose_stop(method, path, payload=None):
            if method == "POST" and path.endswith("/command") and payload.get("action") == "stop":
                self.wire.lose = path
            return await original(method, path, payload)
        with patch.object(self.client, "execute_request", side_effect=lose_stop):
            await self.manager.start_baseline_loop(record["id"], 1)
            await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["baselineLoop"]["state"], "stopped")
        self.assertEqual(record["baselineLoop"]["completedSteps"], 1)
        self.assertEqual(self.provider_calls.count("stop"), 1)
        self.assertFalse(record["gatewayOutcomeUnknown"])
        commands = [row[2]["action"] for row in self.wire.calls if row[0] == "POST" and row[1].endswith("/command")]
        self.assertEqual(commands, ["initialize", "start", "advance", "stop"])

    async def test_loop_limit_and_algorithm_guard_reject_without_commands(self):
        record = await self.running()
        before = len(self.wire.calls)
        for count in (0, 61, True, 41):
            with self.assertRaises(HTTPException): await self.manager.start_baseline_loop(record["id"], count)
        record["executionBinding"]["algorithm"]["snapshot"]["params"]["runtime"] = "external-ai"
        with self.assertRaises(HTTPException): await self.manager.start_baseline_loop(record["id"], 1)
        self.assertEqual(len(self.wire.calls), before)
        self.assertIsNone(self.manager._gateway_loop_task)

    async def test_actual_native_capture_to_real_pid_provider_loop_and_settings_restore(self):
        fixture, service, provider, read_native = make_chain()
        def full_session():
            native = read_native()
            value = copy.deepcopy(self.session)
            value.update(gatewayId=native["gatewayId"], source=native["source"], clock=native["clock"])
            value["sensors"] = [{**row, "frame": native["clock"]["frame"], "ageMs": 5., "status": "live"} for row in native["sensors"]]
            return value
        application = FastAPI()
        @application.get("/api/engine/session")
        async def session(): return full_session()
        application.include_router(create_engine_execution_router(service, execution_key=self.key, enabled=True))
        wire = AsgiWire(application)
        expected = {key: copy.deepcopy(full_session()[key]) for key in ("gatewayId", "source", "sensors")}
        with patch("asyncio.open_connection", side_effect=wire.open), \
                patch.object(main, "_require_perm", return_value={"id": "isolated-user"}), \
                patch.object(main, "_persist_scenario"), patch.object(main, "_audit"):
            scenario = (await main.capture_existing_scenario(None,
                CaptureExistingScenarioRequest(name="Actual native PID chain", expectedGateway=expected)))["data"]
            self.assertEqual(validate_scene_snapshot(scenario["snapshot"]), [])
            self.algorithm["params"]["maxSteps"] = 3
            record = await self.manager.create_run({"executionTarget": "carla-gateway", "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                    "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                  "resourceVersion": 1, "resourceType": "vehicle"}]}, "scenarioId": scenario["id"],
                "versionId": scenario["currentVersionId"], "algorithmVersionId": "r02-alg@v1"})
            await self.manager.gateway_action("initialize")
            self.assertEqual(record["state"], "READY")
            self.assertTrue(provider.has_active_settings)
            await self.manager.start_run({})
            await self.manager.start_baseline_loop(record["id"], 3)
            await self.manager._gateway_loop_task
            self.assertEqual(record["state"], "STOPPED")
            self.assertEqual(record["baselineLoop"]["completedSteps"], 3)
            self.assertEqual(fixture.world.ticks, 7)  # 2 dynamics + 3 loop + 2 restore
            self.assertGreaterEqual(len(fixture.ego.controls), 4)
            self.assertEqual(fixture.ego.controls[-1].brake, 1.)
            self.assertFalse(fixture.world.settings.synchronous_mode)
            self.assertFalse(provider.has_active_settings)
            await self.manager.release_gateway(record["id"])
            self.assertIsNone(service.kernel.snapshot()["lease"])
        self.assertIsNone(self.manager._active_gateway_loop())
        self.assertAlmostEqual(record["gatewayExecution"]["clock"]["simulationTime"], 500.25)
        receipt = record["gatewayExecution"]["lastReceipt"]
        self.assertEqual(receipt["status"], "succeeded")
        archive = self.replay.load(record["runId"])
        self.assertEqual(archive["recordId"], record["id"])
        self.assertEqual(archive["recording"]["gateway"]["source"], expected["source"])
        self.assertEqual(archive["recording"]["algorithmVersionId"], "r02-alg@v1")
        self.assertEqual([f["frameId"] for f in archive["frames"]], [103, 104, 105])
        self.assertEqual([f["simTime"] for f in archive["frames"]], [.05, .1, .15])
        self.assertEqual(archive["gaps"], [])
        self.auto_evaluate.assert_awaited_once_with(record)

    def plugin_gateway(self, plugin_factory):
        fixture, service, provider, read_native = make_chain(plugin_factory)
        def session():
            native = read_native()
            value = copy.deepcopy(self.session)
            value.update(gatewayId=native["gatewayId"], source=native["source"], clock=native["clock"])
            value["sensors"] = [{**row, "frame": native["clock"]["frame"], "ageMs": 5., "status": "live"}
                                for row in native["sensors"]]
            return value
        application = FastAPI()
        application.get("/api/engine/session")(session)
        application.include_router(create_engine_execution_router(service, execution_key=self.key, enabled=True))
        wire = AsgiWire(application)
        identity = {key: session()[key] for key in ("gatewayId", "source", "sensors")}
        return fixture, service, provider, wire, identity

    async def test_uploaded_example_file_reaches_frozen_run_and_applies_brake(self):
        binary = (_REPOSITORY_ROOT / "apps/sim-workstation/public/contracts/example-brake.wasm").read_bytes()
        plugin = {"transport": "wasm", "contractVersion": "aw-hil.braking/1.0", "abi": "aw-hil.brake-wasm/1",
                  "sha256": hashlib.sha256(binary).hexdigest(), "moduleBase64": base64.b64encode(binary).decode()}
        fixture, service, provider, wire, identity = self.plugin_gateway(WasmBrakePlugin.from_snapshot)
        original_snapshot = fixture.world.get_snapshot
        def moving_snapshot():
            snapshot = original_snapshot()
            actor = snapshot.find(fixture.ego.id)
            actor.get_velocity = lambda: SimpleNamespace(x=0., y=2., z=0.)
            return snapshot
        self.stack.enter_context(patch.object(fixture.world, "get_snapshot", moving_snapshot))
        store_dir = self.stack.enter_context(TemporaryDirectory())
        self.stack.enter_context(patch.object(main, "management_store", main.JsonFileManagementStore(store_dir)))
        self.stack.enter_context(patch.dict(main._MGMT, {"algorithms": main.algorithms}))
        with patch("asyncio.open_connection", side_effect=wire.open), patch.object(main, "_require_perm", return_value={"id": "tester"}), \
                patch.object(main, "_persist_scenario"), patch.object(main, "_audit"):
            scenario = (await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(
                name="Uploaded WASM / isolated scene", expectedGateway=identity)))["data"]
            params = {**self.algorithm["params"], "brakePlugin": plugin}
            algorithm = (await main.create_algorithm(None, main.AlgorithmCreate(name="Uploaded binary", type="control",
                protocol="none", params=params, contract=braking_contract())))["data"]
            reloaded = main.JsonFileManagementStore(store_dir).load("algorithms", algorithm["id"])
            self.assertEqual(reloaded["params"]["brakePlugin"], plugin)
            main.algorithms[algorithm["id"]] = reloaded
            reference = f"{algorithm['id']}@v1"
            record = await self.manager.create_run({"executionTarget": "carla-gateway", "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                    "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                  "resourceVersion": 1, "resourceType": "vehicle"}]}, "scenarioId": scenario["id"],
                "versionId": scenario["currentVersionId"], "algorithmVersionId": reference})
            await main.update_algorithm(None, algorithm["id"], main.AlgorithmUpdate(params=self.algorithm["params"]))
            frozen = record["executionBinding"]["algorithm"]["snapshot"]
            self.assertEqual(frozen["params"]["brakePlugin"], plugin)
            await self.manager.gateway_action("initialize")
            await self.manager.start_run({})
            await self.manager.start_baseline_loop(record["id"], 2)
            await self.manager._gateway_loop_task
            decision = record["lastBrakeDecision"]
            self.assertEqual(decision["policy"]["state"], "ok", decision)
            self.assertEqual(decision["requested"]["algorithmVersionId"], reference)
            self.assertEqual(decision["requested"]["reason"], "speed-at-or-above-1.5-mps")
            self.assertEqual(decision["applied"]["brake"], .35)
            brakes = [(c.brake, c.throttle) for c in fixture.ego.controls]
            self.assertEqual(brakes.count((.35, 0.)), 2)
            self.assertEqual(brakes[-1], (1., 0.))
            self.assertEqual(fixture.world.ticks, 6)  # 2 dynamics + 2 loop + 2 restore
            self.assertEqual(record["state"], "STOPPED")
            self.assertFalse(provider.has_active_settings)
            await self.manager.release_gateway(record["id"])
            self.assertIsNone(service.kernel.snapshot()["lease"])
            archive = self.replay.load(record["runId"])
            self.assertEqual(archive["recording"]["algorithmVersionId"], reference)
            self.assertEqual(archive["recording"]["algorithmSnapshotHash"],
                             record["executionBinding"]["algorithm"]["snapshotHash"])
            self.assertEqual([frame["recordedFrame"]["control"]["brake"] for frame in archive["frames"]],
                             [.35, .35])
            self.assertEqual([frame["algorithmStep"]["observation"]["brakePluginOutput"]["brake"]
                              for frame in archive["frames"]], [.35, .35])

    async def test_brake_contract_to_http_plugin_and_acknowledged_controls_across_runs(self):
        endpoint = http_fixture.RemoteBrakeHttpTests()
        endpoint.setUp()
        self.stack.callback(endpoint.doCleanups)
        fixture, service, provider, wire, identity = self.plugin_gateway(RemoteBrakePlugin.from_snapshot)
        with patch("asyncio.open_connection", side_effect=wire.open), patch.object(main, "_require_perm", return_value={"id":"tester"}), \
                patch.object(main, "_persist_scenario"), patch.object(main, "_audit"), patch.object(main, "_mgmt_persist"):
            scenario = (await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(
                name="HTTP brake plugin comparison", expectedGateway=identity)))["data"]
            config = endpoint.config("/brake/v1", 1)
            alg = (await main.create_algorithm(None, main.AlgorithmCreate(
                name="braking", type="control", protocol="none", contract=braking_contract(), params=config["params"])))["data"]
            for path in ("/brake/v2", "/wrong-frame"):
                params = copy.deepcopy(alg["params"])
                params["brakePlugin"]["endpoint"] = endpoint.origin + path
                alg = (await main.update_algorithm(None, alg["id"], main.AlgorithmUpdate(params=params)))["data"]
            for version, brake, expected_steps in ((1, .2, 2), (2, .7, 2), (3, 1., 1)):
                reference = f"{alg['id']}@v{version}"
                record = await self.manager.create_run({"executionTarget": "carla-gateway", "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                    "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                  "resourceVersion": 1, "resourceType": "vehicle"}]}, "scenarioId": scenario["id"],
                    "versionId": scenario["currentVersionId"], "algorithmVersionId": reference})
                await self.manager.gateway_action("initialize")
                await self.manager.start_run({})
                await self.manager.start_baseline_loop(record["id"], 2)
                await self.manager._gateway_loop_task
                self.assertEqual(record["state"], "STOPPED")
                self.assertEqual(record["baselineLoop"]["completedSteps"], expected_steps)
                decision = record["lastBrakeDecision"]
                self.assertEqual(decision["applied"]["brake"], brake)
                if version < 3:
                    self.assertEqual(decision["requested"]["algorithmVersionId"], reference)
                    self.assertEqual(decision["policy"]["state"], "ok")
                else:
                    self.assertIsNone(decision["requested"])
                    self.assertEqual(decision["policy"]["state"], "safe-stop")
                self.assertFalse(fixture.world.settings.synchronous_mode)
                self.assertFalse(provider.has_active_settings)
                await self.manager.release_gateway(record["id"])
                self.assertIsNone(service.kernel.snapshot()["lease"])
            self.assertEqual([row[0] for row in endpoint.received], ["/brake/v1"]*2 + ["/brake/v2"]*2 + ["/wrong-frame"])


for _name in list(vars(ActualGatewayChainTests)):
    if _name.startswith("test_"): setattr(BaselineLoopTests, _name, None)
