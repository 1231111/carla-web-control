"""Cross-module traffic binding through the actual ASGI entry point.

Only the native endpoints are replaced with deterministic in-process test
fixtures. Never launch a server, open sockets, or inspect deployed Run data.
"""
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


import asyncio
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app import main
from app.execution_preflight import content_hash, gateway_binding
from app.run_repository import RunRepository
from app.run_traffic import behaviors
import modules.platform.modules.tasks.tests.test_fleet_runs as fleet
from modules.data_storage.modules.replay.tests.test_carla_run_archive import step_receipt
from modules.simulation.modules.live_engine.tests.test_engine_gateway import descriptor
from modules.simulation.modules.live_engine.tests.test_gateway_execution import Wire
from modules.simulation.modules.live_engine.tests.gateway_chain_fixture import dynamics_receipt
from modules.platform.modules.scenarios.tests.test_native_scene_models import native_snapshot
from modules.simulation.tests.test_run_traffic import observations, plan


class LocalNative:
    """Fixture only. Exercise the production manager's validation, clock, lease and persistence."""
    def __init__(self):
        self.session = descriptor()
        self.session["capabilities"].update(runLifecycle=True, pause=True, synchronousStep=True)
        self.session["clock"].update(frame=100, simulationTime=5.)
        self.session["sensors"][0]["frame"] = 100
        self.wire = Wire(self.session)
        self.binding = gateway_binding(self.session)
        self.calls = []
        self.map_hash = "b" * 64
        self.traffic = None

    async def observe(self):
        return {"status": "available", "session": deepcopy(self.session)}

    async def execute_request(self, method, path, body=None):
        self.calls.append((method, path, deepcopy(body)))
        if path.endswith("/capture"):
            snap = native_snapshot(body["sceneId"], self.binding["gatewayId"])
            snap["metadata"]["name"] = body["name"]
            if self.map_hash is not None:
                snap["map"]["opendriveSha256"] = self.map_hash
            snap["identity"] = {k: deepcopy(self.binding[k]) for k in ("source", "gatewayId", "sensors")}
            snap["nativeSensors"] = [{**sensor, "typeId": "sensor.camera.rgb", "attributes": {},
                                      "attributesHash": content_hash({}), "mountPolicy": "preserve-existing"}
                                     for sensor in self.binding["sensors"]]
            return {"snapshot": snap, "profileHash": content_hash(snap),
                    "observedAt": snap["captureEvidence"]["observedAt"], "limitations": ["offline ASGI fixture"]}
        status, data = self.wire.handle(method, path, body)
        if status != 200:
            raise AssertionError(f"Unexpected fixture operation {path}")
        if path.endswith("/command"):
            action, result = body["action"], data["result"]
            if action == "initialize":
                self.traffic = observations(body["payload"]["trafficPlan"])
                result["trafficPreparation"] = deepcopy(self.traffic[0])
                row = body["payload"]["dynamicsResource"]
                self.dynamics = (row, body["payload"]["snapshot"]["ego"]["physics"]["massKg"],
                                 row["value"]["nativePhysics"]["params"])
                # Traffic preparation (frame 100), then two dynamics ticks.
                result["frame"] += 2
                result["simulationTime"] += .1
                self.wire.real_frame, self.wire.real_time = result["frame"], result["simulationTime"]
                result["dynamicsReceipt"] = dynamics_receipt(
                    row, self.dynamics[1], self.dynamics[2], "applied",
                    result["frame"], result["simulationTime"])
            elif action == "advance":
                row = deepcopy(self.traffic[1][result["frame"] - 103])
                row["frame"] = result["frame"]
                native = step_receipt(main.manager.run_record, result["frame"], result["simulationTime"])
                measurement = native["result"]["recordedFrame"]
                measurement["ego"]["actorId"] = self.binding["source"]["egoId"]
                result.update(trafficFrame=row, recordedFrame=measurement)
            elif action == "stop":
                cleanup = deepcopy(self.traffic[2])
                cleanup["frame"] = result["frame"] + 3
                cleanup["cleanupChecks"] = [{"frame": result["frame"] + n, "remaining": []}
                                             for n in (2, 3)]
                result["trafficCleanup"] = cleanup
                row, baseline, params = self.dynamics
                result["dynamicsReceipt"] = dynamics_receipt(
                    row, baseline, params, "restored",
                    cleanup["frame"] + 2, result["simulationTime"] + .25)
        return data


class TrafficMainContracts(IsolatedAsyncioTestCase):
    # This helper dispatches directly to main.app's ASGI callable, including FastAPI model validation.
    call = fleet.FleetTests.call

    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", AW_HIL_FLEET_KEY="testing-isolated-fleet-credential-123",
                                     AW_HIL_ENABLE_GATEWAY_EXECUTION="1"))
        self.enterContext(patch("http.client.HTTPConnection.connect", side_effect=AssertionError("no TCP")))
        self.enterContext(patch("asyncio.open_connection", side_effect=AssertionError("no TCP")))
        self.gateway = LocalNative()
        self.engine = fleet.EngineFixture()
        self.tasks = {}
        self.store = main.JsonFileManagementStore(root / "management")
        self.scenes = main.JsonFileScenarioStorage(root / "scenes")
        self.repository = RunRepository(root / "verified")
        # The registered router retains the repository instance passed at import.
        self.enterContext(patch.dict(vars(main.run_repository), vars(self.repository), clear=True))
        self.enterContext(patch.multiple(main.fleet_runs, directory=root / "fleet", repository=main.run_repository,
                                         watchers={}, locks={}, send=self.engine.send))
        users = {role: {"id": role, "name": role, "role": role} for role in ("viewer", "operator")}
        algorithm = {"id": "offline", "version": 1, "name": "Offline fixture", "type": "control",
                     "protocol": "http", "contract": {"input": {"ego": {"type": "object"}},
                     "output": {"control": {"type": "object"}}}, "params": {"gain": .5},
                     "environment": {"endpoint": "http://isolated.invalid/unused"},
                     "health": "contract_valid", "history": []}
        self.enterContext(patch.multiple(main, gateway_client=self.gateway, users=users, test_tasks=self.tasks,
            management_store=self.store, scenario_storage=self.scenes, scenarios={}, scenario_versions={},
            projects={"fixture": {"id": "fixture", "status": "active"}},
            resources=deepcopy(fleet.PROFILES), algorithms={"offline": algorithm},
            replay_store=main.JsonFileReplayStore(root / "replays"), evaluation_store=main.JsonFileEvaluationStore(root / "evaluations"),
            evaluations={}, audit_log_entries=[], _MGMT={**main._MGMT, "test-tasks": self.tasks},
            run_history=[], _auto_evaluate_run=AsyncMock()))
        self.enterContext(patch.object(main, "manager", main.EngineManager()))

    async def asyncTearDown(self):
        watchers = list(main.fleet_runs.watchers.values())
        for watcher in watchers:
            watcher.cancel()
        await asyncio.gather(*watchers, return_exceptions=True)
        main._archived_task_result.cache_clear()

    async def capture(self):
        scene = await self.call("/scenarios/capture-existing",
            {"name": "Offline native scene", "expectedGateway": self.gateway.binding})
        url = "/scenarios/" + scene["id"]
        self.assertEqual((await self.call(url))["currentVersionId"], scene["currentVersionId"])
        version = await self.call(url + "/versions/" + scene["currentVersionId"])
        stored = self.scenes.load_all()[scene["id"]]
        self.assertEqual(stored["scenario"], scene)
        self.assertEqual(stored["versions"], [version])
        self.assertEqual(version["snapshot"], scene["snapshot"])
        return scene

    def single_body(self, scene):
        return {"name": "Offline single AI", "projectId": "fixture", "algorithmVersionId": "offline",
                "scenarioVersionId": scene["currentVersionId"], "executionConfig": {
                    "mode": "single-ai", "executionTarget": "carla-gateway", "trafficPlan": plan(),
                    "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                                        "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-model3",
                                                      "resourceVersion": 1, "resourceType": "vehicle"}]}}}

    async def create_task(self, body):
        task = await self.call("/test-tasks", body)
        saved = self.store.load("test-tasks", task["id"])
        self.assertEqual(saved["executionConfig"], body["executionConfig"])
        self.assertEqual(saved["frozenInputsHash"], content_hash(saved["frozenInputs"]))
        self.tasks[task["id"]] = saved
        url = "/test-tasks/" + task["id"]
        self.assertEqual(await self.call(url), task)
        check = await self.call(url + "/preflight")
        self.assertIn("simulationSnapshot", check["binding"], check.get("checks"))
        return task, check["binding"]

    async def test_capture_publish_task_preflight_lease_and_native_replay(self):
        scene = await self.capture()
        # A newer version may not silently replace the explicitly selected one.
        await self.call("/scenarios/" + scene["id"] + "/versions", {})
        body = self.single_body(scene)
        task, binding = await self.create_task(body)
        snap = binding["simulationSnapshot"]
        self.assertEqual(task["scenarioId"], scene["id"])
        self.assertEqual(snap["components"]["scene"]["id"], scene["currentVersionId"])
        self.assertEqual(snap["components"]["traffic"]["value"], plan())
        self.assertEqual(snap["components"]["behaviors"]["value"], behaviors(plan()))
        self.assertNotIn("isolated.invalid", str(snap))
        run = await self.call("/engine/run", {"taskId": task["id"], "expectedGateway": binding["gateway"],
                                             "expectedSimulationSnapshotHash": snap["sha256"]})
        url = "/engine/run/" + run["id"]
        self.assertEqual(run["simulationSnapshot"], snap)
        await self.call(url + "/initialize", {})
        command = next(row[2] for row in self.gateway.calls if row[1].endswith("/command"))
        self.assertEqual(command["binding"]["trafficPlanHash"], content_hash(plan()))
        self.assertEqual(command["payload"]["trafficPlan"], plan())
        self.assertEqual(command["payload"]["snapshotHash"], content_hash(scene["snapshot"]))
        await self.call("/test-tasks/" + task["id"] + "/submit", {})
        for _ in range(3):
            await self.call(url + "/advance", {"control": {"throttle": 0., "steer": 0., "brake": .3}})
        await self.call("/engine/run/stop", {})
        run_id, = self.store.load("test-tasks", task["id"])["runIds"]
        replay = await self.call(f"/replays/{run_id}?fromFrame=0&toFrame=2")
        self.assertEqual(replay["recording"]["trafficCoverage"]["status"], "verified")
        self.assertEqual(replay["frames"][1]["trafficFrame"]["actors"][0]["actorId"], 66)
        self.assertEqual(self.repository.summary(run_id)["mode"], "single-ai")
        self.assertEqual((await self.call(f"/runs/{run_id}/timeline"))["frames"][1]["events"], ["npc-1.lead-brake"])
        self.assertFalse(self.engine.calls)

    async def test_invalid_plan_or_version_never_dispatches(self):
        scene = await self.capture()
        body = self.single_body(scene)
        await self.call("/test-tasks", body | {"scenarioVersionId": str(uuid4())}, 400)
        await self.call("/test-tasks", body | {"algorithmVersionId": None}, 400)
        for invalid in ({"faults": {}}, {"seed": 3}, {"participants": []}, {"trafficPlan": plan() | {"seed": True}}):
            await self.call("/test-tasks", body | {"executionConfig": body["executionConfig"] | invalid}, 400)
        self.gateway.map_hash = None
        missing_hash = await self.capture()
        await self.call("/test-tasks", self.single_body(missing_hash), 400)
        self.assertFalse(self.tasks)
        self.assertTrue(all(path.endswith("/capture") for _, path, _ in self.gateway.calls))

    async def start_fleet(self, probability=100):
        traffic_plan = plan("pedestrian", probability=probability)
        body = {"projectId": "fixture", "name": "Offline fleet",
                "scenarioVersionId": self.engine.source["scenarioVersionId"],
                "executionConfig": fleet.config(fleet.PLAN) | {"trafficPlan": traffic_plan}}
        task, binding = await self.create_task(body)
        snap = binding["simulationSnapshot"]
        self.assertEqual(snap["trafficPlanHash"], content_hash(traffic_plan))
        run = await self.call("/engine/run", {"taskId": task["id"], "expectedSimulationSnapshotHash": snap["sha256"]})
        url = "/cloud-control/runs/" + run["id"]
        await self.call(url + "/start", {})
        response = fleet.receipt(run["id"], snap)
        prep, rows, cleanup = observations(traffic_plan, len(response["frames"]))
        response["preparation"]["trafficPreparation"] = prep
        response["cleanup"]["trafficCleanup"] = cleanup
        for frame, traffic in zip(response["frames"], rows):
            frame["trafficFrame"] = traffic
        response["framesSha256"] = content_hash(response["frames"])
        return url, response

    async def test_four_vuts_and_following_pedestrian_share_an_indexed_native_frame(self):
        url, response = await self.start_fleet()
        self.engine.response = response
        view = await self.call(url)
        self.assertEqual(view["state"], "STOPPED")
        page = await self.call(url + "/replay?offset=1&limit=1")
        self.assertEqual(page["trafficCoverage"]["status"], "verified")
        self.assertTrue(page["report"]["complete"])
        task = await self.call("/test-tasks/" + next(iter(self.tasks)))
        self.assertEqual(task["status"], "completed")
        row = page["frames"][0]
        self.assertEqual(row["frame"], row["trafficFrame"]["frame"])
        self.assertEqual(len({v["actorId"] for v in row["vehicles"]} | {row["trafficFrame"]["actors"][0]["actorId"]}), 5)
        self.assertEqual(self.repository.summary(view["runId"])["mode"], "multi-vut")
        timeline = await self.call(f"/runs/{view['runId']}/timeline")
        self.assertIn("npc-1.cross", timeline["frames"][1]["events"])
        self.assertIn("V2.speed_jump", timeline["frames"][3]["alerts"])
        self.assertFalse(self.gateway.calls)

    async def test_four_vuts_without_a_trigger_cannot_report_complete_traffic_coverage(self):
        url, response = await self.start_fleet(probability=0)
        self.engine.response = response
        view = await self.call(url)
        self.assertEqual(view["state"], "STOPPED")
        page = await self.call(url + "/replay?limit=1")
        self.assertEqual(page["trafficCoverage"]["status"], "unverified")
        self.assertEqual(page["trafficCoverage"]["activeFrames"], 0)
        self.assertFalse(page["report"]["complete"])
        task = await self.call("/test-tasks/" + next(iter(self.tasks)))
        self.assertEqual(task["status"], "incomplete")
        self.assertEqual(task["aggregation"]["runs"][0]["dataStatus"], "incomplete")

    async def test_signed_overlapping_actor_or_shifted_frame_is_rejected(self):
        url, response = await self.start_fleet()
        for collision in (True, False):
            forged = deepcopy(response)
            if collision:
                forged["preparation"]["trafficPreparation"]["actors"][0]["actorId"] = 51
                for row in forged["frames"]:
                    row["trafficFrame"]["actors"][0]["actorId"] = 51
                forged["cleanup"]["trafficCleanup"]["destroyedActorIds"] = [51]
            else:
                forged["frames"][0]["trafficFrame"]["frame"] += 1
            forged["framesSha256"] = content_hash(forged["frames"])
            self.engine.response = forged  # The fixture signs the altered body before transport.
            with self.assertLogs("app.fleet_runs", level="WARNING"):
                self.assertEqual((await self.call(url))["state"], "UNKNOWN")
            self.assertEqual(self.repository.runs()["total"], 0)
        self.assertEqual(self.engine.writes, [response["runId"] + "/start"])
