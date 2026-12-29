"""Task → preflight → Run → isolated gateway → replay evidence contract."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app import main, simulation_snapshot
from app.carla_run_archive import MAX_JSON_BYTES, SNAPSHOT_FILE, recover_carla_archives
from app.execution_preflight import content_hash, gateway_binding
from app.models import ExecutionPreflightRequest, RunCreate, TestTaskCreate
from app.replay_store import JsonFileReplayStore, replay_summary
import modules.simulation.modules.live_engine.tests.test_gateway_execution_chain as chain
from modules.platform.modules.scenarios.tests.test_native_scene_models import native_snapshot


class SimulationSnapshotTests(chain.ActualGatewayChainTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.stack.enter_context(patch.object(main, "_require_perm", return_value={"id": "fixture"}))
        self.stack.enter_context(patch.object(main, "_audit"))
        self.stack.enter_context(patch.dict(main.projects, {"project": {"id": "project", "status": "active"}}))
        self.store = JsonFileReplayStore(self.replay.directory)
        self.management = main.JsonFileManagementStore(self.replay.directory / "management")
        self.stack.enter_context(patch.object(main, "management_store", self.management))
        self.rule = main._latest_rule()
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = ["priming", "applied"]
        source = gateway_binding(self.session)
        snapshot = native_snapshot(gateway_id=source["gatewayId"])
        snapshot["map"]["opendriveSha256"] = "5" * 64
        snapshot["identity"] = {k: source[k] for k in ("source", "gatewayId", "sensors")}
        for sensor in source["sensors"]:
            sensor_type = {"camera": "camera.rgb", "radar": "other.radar", "lidar": "lidar.ray_cast"}[sensor["kind"]]
            snapshot["nativeSensors"].append({**sensor, "typeId": "sensor." + sensor_type, "attributes": {},
                                              "attributesHash": content_hash({}), "mountPolicy": "preserve-existing"})
        self.version["snapshot"] = snapshot
        profile = {"id": "dyn-fixture", "type": "vehicle", "version": 1, "history": [],
                   "config": {"model": "tesla-model3", "nativePhysics": {
                       "schemaVersion": "aw-hil.native-dynamics/2",
                       "blueprintId": "vehicle.tesla.model3", "source": "fixture",
                       "params": {"massKg": 1900.0}}}}
        self.stack.enter_context(patch.dict(main.resources, {"dyn-fixture": profile}))

    async def create_task(self, mode="single-ai", versions=None):
        cfg = {"executionTarget": "carla-gateway", "mode": mode,
               "resourceVersions": versions or []}
        if not any(ref.get("type") == "vehicle" for ref in versions or []):
            cfg["dynamicsBinding"] = {"schemaVersion": "aw-hil.dynamics-binding/1",
                                      "mode": "single", "vehicles": [
                                          {"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                           "resourceVersion": 1, "resourceType": "vehicle"}]}
        body = TestTaskCreate(projectId="project", name="Frozen candidate",
            scenarioVersionId=self.version["id"], algorithmVersionId=self.algorithm["id"],
            executionConfig=cfg,
            evaluationConfig={"ruleId": self.rule["id"], "ruleVersion": self.rule["version"]})
        created = (await main.create_test_task(None, body))["data"]
        self.assertNotIn("frozenInputs", created)
        self.assertEqual(created["scenarioId"], self.scene["id"])
        self.assertEqual(created["algorithmVersionId"], "r02-alg@v1")
        self.assertEqual(self.management.load("test-tasks", created["id"]), main.test_tasks[created["id"]])
        return created["id"]

    async def preflight(self, task_id):
        return (await main.test_task_execution_preflight(task_id))["data"]

    async def create_bound(self, task_id):
        report = await self.preflight(task_id)
        self.assertTrue(self.checks(report)["simulation_snapshot"]["passed"], report["checks"])
        snapshot = report["binding"]["simulationSnapshot"]
        self.assertIs(simulation_snapshot.verify_snapshot(snapshot), snapshot)
        other = await main.engine_execution_preflight(ExecutionPreflightRequest(taskId=task_id))
        self.assertEqual(other["data"]["binding"]["simulationSnapshot"], snapshot)
        self.session["observedAt"] += .01
        self.session["clock"]["ageMs"] += 10
        result = await main.run_create(None, RunCreate(taskId=task_id, expectedGateway=report["binding"]["gateway"],
                                                       expectedSimulationSnapshotHash=snapshot["sha256"]))
        record = result["data"]
        self.assertEqual(record["simulationSnapshot"], snapshot)
        self.assertEqual(record["executionBinding"]["simulationSnapshotHash"], snapshot["sha256"])
        self.assertNotIn("simulationSnapshot", record["executionBinding"])
        return record

    async def test_task_versions_persist_into_confirmed_run_and_wal_replay(self):
        task_id = await self.create_task()
        record = await self.create_bound(task_id)
        frozen = record["simulationSnapshot"]
        self.assertFalse(frozen["productionAccepted"])
        self.assertNotIn("127.0.0.1:9440", json.dumps(frozen))
        parts = frozen["components"]
        self.assertEqual(parts["map"]["value"]["openDriveSha256"], "5" * 64)
        self.assertEqual(parts["dynamics"]["value"]["massKg"], 1847)
        self.assertEqual(parts["scene"]["sha256"], record["snapshotHash"])
        self.assertEqual(parts["algorithm"]["value"]["snapshotHash"], record["executionBinding"]["algorithm"]["snapshotHash"])
        self.assertEqual(parts["evaluation"]["value"]["rule"], self.rule)
        self.assertEqual(parts["task"]["id"], task_id)
        self.assertEqual(main.test_tasks[task_id]["runIds"], [])
        await self.manager.gateway_action("initialize")
        self.assertEqual(main.test_tasks[task_id]["runIds"], [])
        submitted = (await main.submit_test_task(None, task_id))["data"]
        self.assertEqual(submitted["status"], "running")
        self.assertEqual(self.management.load("test-tasks", task_id)["runIds"], [record["runId"]])
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        replay = self.store.load(record["runId"])
        self.assertEqual(replay["simulationSnapshot"], frozen)
        self.assertNotIn("simulationSnapshot", replay_summary(replay))
        self.assertEqual(replay_summary(replay)["simulationSnapshotHash"], frozen["sha256"])
        detail = (await main.get_replay(record["runId"], 0, 1))["data"]
        self.assertEqual(detail["simulationSnapshot"], frozen)
        self.assertEqual(detail["totalFrames"], 2)
        self.assertFalse((self.store.directory / ".carla-pending" / record["runId"]).exists())
        self.assertNotIn("simulationSnapshot", json.dumps(replay["frames"]))
        for field in ("algorithmSnapshotHash", "scenarioVersionId", "simulationSnapshotHash"):
            bad = deepcopy(replay)
            bad["recording"][field] = "wrong"
            with self.assertRaises(ValueError):
                self.store.save(bad)
        path = self.store._path(record["runId"])
        payload = json.loads(path.read_bytes())
        del payload["record"]["simulationSnapshot"]
        path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.load(record["runId"])

    async def test_missing_or_changed_asset_does_not_rebind(self):
        task_id = await self.create_task()
        old = (await self.preflight(task_id))["binding"]["simulationSnapshot"]
        with patch.dict(main.metric_latest, {}, clear=True), patch.dict(main.eval_rules, {}, clear=True):
            self.assertEqual((await self.preflight(task_id))["binding"]["simulationSnapshot"], old)
        for invalid in ({"scenarioId": "other"}, {"versionId": "wrong"}, {"algorithmVersionId": "wrong"},
                        {"expectedSimulationSnapshotHash": "0" * 64}, {"seed": 52}):
            with self.assertRaises(HTTPException) as raised:
                await self.manager.create_run({"taskId": task_id, **invalid})
            self.assertEqual(raised.exception.status_code, 409)
        self.algorithm["params"]["endpoint"] = "http://127.0.0.1:9440/other"
        rejected = await self.preflight(task_id)
        self.assertFalse(self.checks(rejected)["simulation_snapshot"]["passed"])
        self.assertNotIn("simulationSnapshot", rejected["binding"])
        self.assertEqual(self.provider_calls, [])
        self.assertIsNone(self.manager.run_record)

    async def test_resource_history_is_pinned_and_unapplied_choices_block(self):
        resource = {"id": "r", "type": "environment", "version": 2, "config": {"weather": "fog"},
                    "history": [{"version": 1, "config": {"weather": "rain"}}]}
        ref = {"type": "environment", "version": 1, "id": "r"}
        with patch.dict(main.resources, {"r": resource}):
            task_id = await self.create_task(versions=[ref])
            self.assertIn(task_id, [r["id"] for r in main._resource_references("r")])
            resource["history"] = []
            report = await self.preflight(task_id)
            frozen = report["binding"]["simulationSnapshot"]["components"]["resources"]["value"]
            self.assertEqual(next(r for r in frozen if r["kind"] == "environment")["value"],
                             {"weather": "rain"})
            self.assertFalse(self.checks(report)["simulation_snapshot"]["passed"])
            with self.assertRaises(HTTPException):
                await self.manager.create_run({"taskId": task_id})
            for refs in ([ref], [{**ref, "version": True}], [{**ref, "version": 2, "type": "vehicle"}]):
                with self.assertRaises(ValueError):
                    simulation_snapshot.freeze_resources({"resourceVersions": refs}, main.resources)
        self.assertFalse(self.provider_calls)

    async def test_task_recovery_requires_the_same_snapshot_and_rechecks_changed_files(self):
        task_id = await self.create_task()
        record = await self.create_bound(task_id)
        await self.manager.gateway_action("initialize")
        await self.manager.start_run({})
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        self.manager.run_record = None
        task = self.management.load("test-tasks", task_id)
        with patch.object(main, "replay_store", self.store), patch.object(self.store, "load", wraps=self.store.load) as load:
            result = main._task_view(task)["aggregation"]["runs"][0]
            self.assertEqual(result["state"], "STOPPED")
            self.assertEqual(result["dataStatus"], "complete")
            self.assertEqual(result["frames"], 2)
            self.assertEqual(result["simulationSnapshotHash"], record["simulationSnapshot"]["sha256"])
            self.assertEqual(main._task_run_states({**task, "id": "other"})[0]["state"], "unknown")
            self.assertEqual(main._task_run_states({**task, "scenarioVersionId": "other"})[0]["state"], "unknown")
            self.assertEqual(load.call_count, 1)
            replay = self.store.load(record["runId"])
            replay["truncated"] = True
            self.store.save(replay)
            self.assertEqual(main._task_run_states(task)[0]["dataStatus"], "incomplete")
            replay["truncated"] = False
            replay["recording"]["rawSensorArchiveError"] = "raw_sensor_finish_failed"
            self.store.save(replay)
            self.assertEqual(main._task_view(task)["status"], "incomplete")
            del replay["recording"]["rawSensorArchiveError"]
            replay["frames"][0]["recordedFrame"]["ego"]["actorId"] = 0
            self.store.save(replay)
            self.assertEqual(main._task_run_states(task)[0]["state"], "unknown")
            del replay["simulationSnapshot"], replay["recording"]["simulationSnapshotHash"]
            replay["recording"].pop("dynamicsReceipts", None)
            self.store.save(replay)
            self.assertEqual(main._task_run_states(task)[0]["state"], "unknown")
            self.store.delete(record["runId"])
            self.assertEqual(main._task_run_states(task)[0]["state"], "unknown")

    async def test_task_submit_before_ready_does_not_replace_another_candidate(self):
        original = await self.create_bound(await self.create_task())
        task_id = await self.create_task()
        with self.assertRaises(HTTPException):
            await main.submit_test_task(None, task_id)
        with self.assertRaises(HTTPException) as missing:
            await main.run_create(None, RunCreate(taskId=task_id))
        self.assertIn("expectedSimulationSnapshotHash", missing.exception.detail)
        self.assertIs(self.manager.run_record, original)
        self.assertEqual(self.provider_calls, [])

    async def test_hidden_modes_and_missing_map_digest_fail_closed(self):
        # multi-vut with a single-vehicle binding is rejected at creation.
        body = TestTaskCreate(projectId="project", scenarioVersionId=self.version["id"],
                              algorithmVersionId=self.algorithm["id"],
                              executionConfig={"executionTarget": "carla-gateway", "mode": "multi-vut",
                                               "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1",
                                                                   "mode": "single", "vehicles": [
                                                                       {"vehicleKey": "ego",
                                                                        "resourceId": "dyn-fixture",
                                                                        "resourceVersion": 1,
                                                                        "resourceType": "vehicle"}]}})
        rejected = await main.create_test_task(None, body)
        self.assertEqual(rejected.status_code, 400)
        for mode in ("hil",):
            task_id = await self.create_task(mode)
            report = await self.preflight(task_id)
            self.assertFalse(self.checks(report)["simulation_snapshot"]["passed"])
            with self.assertRaises(HTTPException):
                await self.manager.create_run({"taskId": task_id})
        del self.version["snapshot"]["map"]["opendriveSha256"]
        report = await self.preflight(await self.create_task())
        self.assertIsNone(report["binding"]["simulationSnapshot"]["components"]["map"]["value"]["openDriveSha256"])
        self.assertIn("地图摘要", self.checks(report)["simulation_snapshot"]["detail"])
        self.assertFalse(self.provider_calls)

    async def test_tampering_blocks_initialization_and_start_but_not_stop(self):
        record = await self.create_bound(await self.create_task())
        frozen = record["simulationSnapshot"]
        record["simulationSnapshot"] = deepcopy(frozen)
        record["simulationSnapshot"]["components"]["dynamics"]["value"]["massKg"] = 1
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("initialize")
        self.assertEqual(self.provider_calls, [])
        record["simulationSnapshot"] = frozen
        await self.manager.gateway_action("initialize")
        record["executionBinding"]["simulationSnapshotHash"] = "0" * 64
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_oversized_for_manifest_strict_snapshot_recovers_only_if_intact(self):
        for index in range(48):
            sensor = self.version["snapshot"]["nativeSensors"][0]
            sensor["attributes"][str(index)] = "x" * 1000
        sensor["attributesHash"] = content_hash(sensor["attributes"])
        record = await self.create_bound(await self.create_task())
        await self.manager.gateway_action("initialize")
        await self.manager.start_run({})
        directory = self.manager._gateway_archive.directory
        path = directory / SNAPSHOT_FILE
        saved = path.read_bytes()
        self.assertGreater(len(saved), MAX_JSON_BYTES)
        await self.manager.gateway_action("advance")
        self.assertLess((directory / "manifest.json").stat().st_size, MAX_JSON_BYTES)
        path.write_text("{}", encoding="utf-8")
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.stop_run()
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        with self.assertRaises(FileNotFoundError):
            self.store.load(record["runId"])
        path.write_bytes(saved)
        recover_carla_archives(self.store)
        self.assertEqual(self.store.load(record["runId"])["simulationSnapshot"], record["simulationSnapshot"])

    async def test_unconfirmed_start_reconciles_once_and_preserves_task_ownership(self):
        task_id = await self.create_task()
        record = await self.create_bound(task_id)
        await self.manager.gateway_action("initialize")
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        self.assertEqual(self.management.load("test-tasks", task_id)["runIds"], [])
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(self.management.load("test-tasks", task_id)["runIds"], [record["runId"]])
        self.assertEqual(self.provider_calls.count("start"), 1)
        await self.manager.stop_run()

    async def test_failed_sidecar_blocks_advance_without_hiding_confirmed_start(self):
        record = await self.create_bound(await self.create_task())
        await self.manager.gateway_action("initialize")
        with patch("app.replay_store.write_replay_json", side_effect=OSError("fixture disk full")), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_run({})
        self.assertEqual(record["state"], "RUNNING")
        self.assertIn("snapshotArchiveError", record)
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])


# Share the isolated controller fixture without rerunning all its inherited cases.
for _name in list(vars(chain.ActualGatewayChainTests)):
    if _name.startswith("test_"):
        setattr(SimulationSnapshotTests, _name, None)


if __name__ == "__main__":
    unittest.main()
