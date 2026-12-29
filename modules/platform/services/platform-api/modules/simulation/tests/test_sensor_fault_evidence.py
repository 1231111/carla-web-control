"""Isolated protocol regression only. No native measurements or acceptance claims."""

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
import os
from unittest.mock import patch

from app import main
from app.carla_run_archive import recover_carla_archives
from app.data_center import build_export
from app.execution_preflight import content_hash
from app.models import TestTaskCreate
from app.sensor_fault_evidence import fault_coverage
from modules.data_storage.modules.replay.tests.test_carla_run_archive import sensor_step_receipt
from modules.simulation.tests.test_sensor_fault_contract import plan
import modules.platform.modules.tasks.tests.test_simulation_snapshot as fixtures


def decision(row):
    return row["algorithmStep"]["observation"]["sensorAlgorithm"]


class SensorFaultEvidenceTests(fixtures.SimulationSnapshotTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.stack.enter_context(patch.dict(os.environ, {"AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS": "1"}))
        self.stack.enter_context(patch.object(main, "_eval_persist"))
        self.stack.enter_context(patch.object(main, "evaluations", {}))
        self.stack.enter_context(patch.object(main, "replay_store", self.store))

    async def create_request(self, config, *, mode="single-ai", algorithm=True):
        body = TestTaskCreate(projectId="project", name="Isolated receipt test",
            scenarioVersionId=self.version["id"], algorithmVersionId=self.algorithm["id"] if algorithm else None,
            executionConfig={"executionTarget": "carla-gateway", "mode": mode, "faults": config,
                             "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                                                 "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                                               "resourceVersion": 1, "resourceType": "vehicle"}]}},
            evaluationConfig={"ruleId": self.rule["id"], "ruleVersion": self.rule["version"]})
        return await main.create_test_task(None, body)

    async def launch(self, config):
        task_id = (await self.create_request(config))["data"]["id"]
        record = await self.create_bound(task_id)
        await self.manager.gateway_action("initialize")
        await self.manager.start_run({})
        return record

    async def run_loop(self, config, *, mode="strict", count=2, change=True, invalidate=False, missing_ego=False):
        record = await self.launch(config)
        block = config["effect"] in ("drop", "failure")
        self.sensor_evidence = ["priming"] + ["applied"] * (count - 1)
        if block and count > config["startStep"]:
            self.sensor_evidence[config["startStep"]] = "safe-stop"

        held = None

        def inject(result):
            nonlocal held
            step = result["frame"] - self.start_frame - 1
            if config["effect"] == "freeze" and step == config["startStep"] - 1:
                held = next(s for s in decision(result)["inputSensors"] if s["kind"] == config["kind"])
            if not config["startStep"] <= step < config["startStep"] + config["length"]:
                return
            state = decision(result)
            applied = sensor_step_receipt(record, result["frame"], result["simulationTime"], "applied")["result"]
            original = next(s for s in decision(applied)["inputSensors"] if s["kind"] == config["kind"])
            extra = {}
            if block:
                state["reason"] = "injected-" + config["effect"]
                after = None
            else:
                after = next(s for s in state["inputSensors"] if s["kind"] == config["kind"])
                if config["effect"] == "delay":
                    extra["actualDelayMs"] = config["delayMs"] + .125
                    result["algorithmStep"]["timing"].update(requestBuildMs=extra["actualDelayMs"] + 1,
                                                             totalMs=extra["actualDelayMs"] + 5)
                elif config["effect"] == "freeze":
                    extra["source"] = deepcopy(held)
                    if change:
                        original.update(sha256="b" * 64)
                elif change and config["effect"] in ("distortion", "soiling"):
                    after.update(sha256="b" * 64)
                elif change:
                    after.update(bytes=128, sha256="b" * 64)
            state["fault"] = {"kind": config["kind"], "effect": config["effect"], "step": step,
                              "planSha256": content_hash(config), "original": original,
                              "injected": deepcopy(after), **extra}
            if invalidate:
                state["fault"]["original"]["sensorId"] += 1
            if missing_ego:
                result["recordedFrame"]["ego"] = None

        self.sensor_receipt_mutation = inject
        await self.manager.start_algorithm_loop(record["id"], count, mode)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED", record["stateReason"])
        return record

    async def execute(self, config, **options):
        record = await self.run_loop(config, **options)
        replay = self.store.load(record["runId"])
        self.assertEqual(record["sensorFaultCoverage"], replay["recording"]["sensorFaultCoverage"])
        self.assertEqual(record["sensorFaultCoverage"], fault_coverage(replay))
        return record, replay

    async def test_wal_replay_recovery_evaluation_and_exports(self):
        config = plan("range", kind="radar", maxRangeM=30, length=2)
        record, replay = await self.execute(config, count=3, mode="realtime-wal")
        run_id = record["runId"]
        summary = record["sensorFaultCoverage"]
        self.assertEqual(summary["plan"], config)
        self.assertEqual(summary["status"], "verified")
        for key in ("scheduledSteps", "reachedSteps", "observedSteps", "changedSteps", "deliveredSteps"):
            self.assertEqual(summary[key], 2, key)
        self.assertEqual(summary["missingSteps"], 0)
        self.assertEqual(decision(replay["frames"][2])["fault"], record["lastSensorAlgorithmDecision"]["fault"])
        self.assertEqual(replay["recording"]["archiveMode"], "realtime-wal")
        self.manager.run_record = None
        with patch.object(main, "run_history", []):
            detail = (await main.get_replay(run_id, 2, 2))["data"]
            self.assertEqual(detail["recording"]["sensorFaultCoverage"], summary)
            self.assertEqual(decision(detail["frames"][0])["fault"]["step"], 2)
            result = await main._execute_evaluation(run_id, "fixture")
        self.assertEqual(result["sensorFaultCoverage"], summary)
        self.assertEqual(result["completeness"]["sensorFault"]["status"], "complete")
        ctx = {"evaluations": {result["id"]: result}}
        payload = json.loads(build_export({"runId": run_id}, "json", ctx, "test")[2])
        self.assertEqual(payload["runs"][0]["evaluations"][0]["sensorFaultCoverage"], summary)
        pdf = build_export({"runId": run_id}, "pdf", ctx, "test")[2]
        self.assertIn(b"Sensor input fault: radar | range | verified", pdf)
        self.assertIn(summary["evidenceSha256"].encode(), pdf)

    async def test_sealed_wal_recovers_verified_receipts_only_after_snapshot_recheck(self):
        config = plan("range", maxRangeM=2)
        with patch.object(self.store, "save", side_effect=OSError("isolated publication failure")), \
                self.assertLogs("app.main", level="WARNING"):
            record = await self.run_loop(config, mode="realtime-wal")
        self.assertNotIn("sensorFaultCoverage", record)
        run_id = record["runId"]
        path = self.store.directory / ".carla-pending" / run_id / "manifest.json"
        saved = path.read_bytes()
        manifest = json.loads(saved)
        manifest["sensorFaultPlan"]["maxRangeM"] = 3
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        with self.assertRaises(FileNotFoundError):
            self.store.load(run_id)
        path.write_bytes(saved)
        recover_carla_archives(self.store)
        summary = self.store.load(run_id)["recording"]["sensorFaultCoverage"]
        self.assertEqual(summary["status"], "verified")
        self.assertEqual(summary["plan"], config)
        self.assertEqual(summary["changedSteps"], 1)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])

    async def test_unrenderable_ego_is_still_checked_for_sensor_decisions(self):
        with self.assertLogs("app.main", level="WARNING"):
            record, replay = await self.execute(plan("range", maxRangeM=5), missing_ego=True)
        self.assertIn("incomplete CARLA replay", record["algorithmLoop"]["lastError"])
        self.assertEqual(replay["recording"]["missingEgoFrames"], 1)
        self.assertEqual(replay["frameCount"], 1)
        self.assertEqual(record["sensorFaultCoverage"]["observedSteps"], 1)
        self.assertEqual(record["sensorFaultCoverage"]["deliveredSteps"], 1)
        decision(replay["unrenderableFrames"][0])["fault"]["injected"]["bytes"] = 512
        with self.assertRaises(ValueError):
            self.store.save(replay)

    async def test_strict_drop_verifies_full_brake_and_no_delivery(self):
        record, replay = await self.execute(plan("drop"))
        summary = record["sensorFaultCoverage"]
        self.assertEqual(summary["status"], "verified")
        self.assertEqual(summary["interceptedSteps"], 1)
        self.assertEqual(summary["safeStopSteps"], 1)
        self.assertEqual(summary["deliveredSteps"], 0)
        self.assertEqual(replay["frames"][-1]["recordedFrame"]["control"]["brake"], 1)
        self.assertIsNone(decision(replay["frames"][-1])["fault"]["injected"])

    async def check_extra_effect(self, config, line):
        record, replay = await self.execute(config, count=config["startStep"] + config["length"])
        result = await main._execute_evaluation(record["runId"], "fixture")
        summary = result["sensorFaultCoverage"]
        self.assertEqual(summary["status"], "verified")
        self.assertEqual(summary["changedSteps"], config["length"])
        ctx = {"evaluations": {result["id"]: result}}
        pdf = build_export({"runId": record["runId"]}, "pdf", ctx, "test")[2]
        self.assertIn(line, pdf)
        return replay

    async def test_delay_confirms_elapsed_time_without_modifying_bytes(self):
        replay = await self.check_extra_effect(plan("delay", delayMs=7), b"Requested delivery delay: 7 ms")
        event = decision(replay["frames"][-1])["fault"]
        self.assertEqual(event["original"], event["injected"])
        self.assertEqual(event["actualDelayMs"], 7.125)

    async def test_freeze_is_bound_to_the_previous_verified_input(self):
        replay = await self.check_extra_effect(plan("freeze", startStep=2, length=2), b"Frozen measurement source")
        held = decision(replay["frames"][1])["inputSensors"][0]
        for row in replay["frames"][2:]:
            self.assertEqual(decision(row)["fault"]["source"], held)
        held["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.store.save(replay)

    async def test_distortion_keeps_sample_count(self):
        await self.check_extra_effect(plan("distortion", kind="radar", rangeScale=.75), b"Range scale: 0.75")

    async def test_soiling_discloses_synthetic_intensity_scaling(self):
        await self.check_extra_effect(plan("soiling", transmission=.2), b"Synthetic LiDAR intensity transmission: 0.2")

    async def test_missing_changed_and_unbound_evidence_never_qualifies(self):
        _, replay = await self.execute(plan("failure"))
        for change in (lambda r: r["recording"].pop("sensorFaultCoverage"),
                       lambda r: r["recording"]["sensorFaultCoverage"].update(status="partial"),
                       lambda r: r["recording"]["sensorAlgorithmCoverage"].update(appliedFrames=1),
                       lambda r: decision(r["frames"][1]).pop("fault"),
                       lambda r: decision(r["frames"][1])["fault"].update(step=2),
                       lambda r: decision(r["frames"][1])["fault"]["original"].update(sha256="c" * 64),
                       lambda r: r["frames"][1]["recordedFrame"]["control"].update(brake=0),
                       lambda r: r["frames"][1].pop("algorithmStep")):
            damaged = deepcopy(replay)
            change(damaged)
            with self.assertRaises(ValueError):
                self.store.save(damaged)
        replay["recording"].pop("sensorFaultCoverage")
        replay["simulationSnapshot"]["components"]["faults"]["value"] = None
        replay["simulationSnapshot"]["components"]["task"]["value"]["executionConfig"].pop("faults")
        with self.assertRaises(ValueError):
            fault_coverage(replay)

    async def test_filter_that_removed_nothing_has_no_effect(self):
        record, _ = await self.execute(plan("occlusion", halfAngleDeg=5), change=False)
        summary = record["sensorFaultCoverage"]
        self.assertEqual(summary["status"], "no-effect")
        self.assertEqual(summary["unchangedSteps"], 1)
        self.assertEqual(summary["changedSteps"], 0)
        result = await main._execute_evaluation(record["runId"], "fixture")
        self.assertEqual(result["completeness"]["sensorFault"]["status"], "incomplete")

    async def test_early_stop_preserves_partial_window(self):
        record, _ = await self.execute(plan("range", maxRangeM=2, length=3))
        summary = record["sensorFaultCoverage"]
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reachedSteps"], 1)
        self.assertEqual(summary["observedSteps"], 1)
        self.assertEqual(summary["scheduledSteps"], 3)

    async def test_stop_before_first_step_is_distinct_from_missing_archive(self):
        record = await self.launch(plan())
        await self.manager.stop_run()
        run_id = record["runId"]
        replay = self.store.load(run_id)
        self.assertEqual(replay["frames"], [])
        self.assertEqual(record["sensorFaultCoverage"]["status"], "not-reached")
        self.assertEqual(record["sensorFaultCoverage"]["reachedSteps"], 0)
        self.store.delete(run_id)
        report = await main._execute_evaluation(run_id, "fixture")
        self.assertEqual(report["sensorFaultCoverage"]["status"], "unverified")
        self.assertIsNone(report["sensorFaultCoverage"]["reachedSteps"])
        self.assertEqual(report["completeness"]["sensorFault"]["status"], "missing")

    async def test_invalid_sensor_evidence_records_gap_instead_of_success(self):
        with self.assertLogs("app.main", level="WARNING"):
            record, replay = await self.execute(plan("range", maxRangeM=2), invalidate=True)
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "invalid-evidence")
        self.assertNotIn("algorithmStep", replay["frames"][-1])
        self.assertEqual(record["sensorFaultCoverage"]["status"], "unverified")
        self.assertEqual(record["sensorFaultCoverage"]["missingSteps"], 1)

    async def test_incompatible_channel_and_execution_modes_rejected_on_creation(self):
        for config, options in ((plan(kind="camera"), {}), (plan(), {"mode": "hil"}),
                                (plan(), {"algorithm": False})):
            response = await self.create_request(config, **options)
            self.assertEqual(response.status_code, 400)
            self.assertIn("executionConfig.faults", json.loads(response.body)["message"])
        self.assertFalse(self.provider_calls)


for _name in vars(fixtures.SimulationSnapshotTests):
    if _name.startswith("test_"):
        setattr(SensorFaultEvidenceTests, _name, None)
