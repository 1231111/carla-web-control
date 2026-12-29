"""Fault plan and receipt gates, independent of a running gateway."""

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
import os
import unittest
from unittest.mock import patch

from app import main
from app.execution_preflight import content_hash
from app.models import TestTaskCreate
from app.sensor_rest_contract import validate_fault_plan, validate_sensor_rest_step
from modules.data_storage.modules.replay.tests.test_carla_run_archive import run_fixture, sensor_step_receipt
import modules.platform.modules.tasks.tests.test_simulation_snapshot as fixtures


def plan(effect="failure", **extra):
    return {"schemaVersion": "aw-hil.sensor-fault/1", "kind": "lidar", "effect": effect,
            "startStep": 1, "length": 1, **extra}


class FaultContractTests(unittest.TestCase):
    def setUp(self):
        self.run, _ = run_fixture()
        lidar = {"kind": "lidar", "sensorId": 37, "parentId": 27, "generation": 2}
        self.run["executionBinding"]["gateway"]["sensors"] = [lidar]
        self.identities = {"lidar": lidar}

    def check(self, result, config, index=1):
        return validate_sensor_rest_step(result["algorithmStep"], result["recordedFrame"], self.identities,
                                         first_frame=False, fault_plan=config, input_step=index)

    def test_plan_rejects_implicit_or_unapplied_fields(self):
        for invalid in (plan("camera"), plan("drop", length=2), plan("occlusion", halfAngleDeg=0),
                        plan("range", maxRangeM=float("nan")), plan("delay"), plan("drop", other=True),
                        plan("delay", delayMs=.5), plan("delay", delayMs=41), plan("freeze"),
                        plan("distortion", rangeScale=1), plan("soiling", transmission=1),
                        plan("soiling", kind="radar", transmission=.5),
                        plan("range", maxRangeM=False), plan(startStep=True), plan(length=0), plan(startStep=240)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_fault_plan(invalid)
        with self.assertRaises(ValueError):
            validate_fault_plan(plan(), ["radar"])

    def test_injected_safety_stop_requires_target_frame_hash_identity_and_full_braking(self):
        for effect in ("drop", "failure"):
            config = plan(effect)
            applied = sensor_step_receipt(self.run, 102, 500.1, "applied")["result"]
            native = applied["algorithmStep"]["observation"]["sensorAlgorithm"]["inputSensors"][0]
            stopped = sensor_step_receipt(self.run, 102, 500.1, "safe-stop")["result"]
            decision = stopped["algorithmStep"]["observation"]["sensorAlgorithm"]
            decision.update(reason="injected-" + effect, fault={"kind": "lidar", "effect": effect, "step": 1,
                "planSha256": content_hash(config), "original": native, "injected": None})
            self.assertEqual(self.check(stopped, config), decision)
            for invalid_plan, index in ((None, 1), (config, 2), (plan(startStep=2), 1)):
                with self.assertRaises(ValueError):
                    self.check(stopped, invalid_plan, index)
            with self.assertRaises(ValueError):
                self.check(applied, config)
            for mutate in (lambda row: row.update(step=True), lambda row: row.update(injected=native),
                           lambda row: row["original"].update(frame=99), lambda row: row.update(planSha256="0" * 64)):
                damaged = deepcopy(stopped)
                mutate(damaged["algorithmStep"]["observation"]["sensorAlgorithm"]["fault"])
                with self.assertRaises(ValueError):
                    self.check(damaged, config)
            for item in (stopped["algorithmStep"]["control"], stopped["recordedFrame"]["control"]):
                item["brake"] = .2
            with self.assertRaises(ValueError):
                self.check(stopped, config)

    def test_filter_must_correspond_to_actual_algorithm_descriptor(self):
        config = plan("range", maxRangeM=12)
        raw = sensor_step_receipt(self.run, 102, 500.1, "applied")["result"]
        decision = raw["algorithmStep"]["observation"]["sensorAlgorithm"]
        filtered = decision["inputSensors"][0]
        decision["fault"] = {"kind": "lidar", "effect": "range", "step": 1, "planSha256": content_hash(config),
                             "original": {**filtered, "bytes": 512, "sha256": "b" * 64}, "injected": deepcopy(filtered)}
        self.assertEqual(self.check(raw, config), decision)
        filtered["bytes"] = 128
        with self.assertRaises(ValueError):
            self.check(raw, config)

    def test_delay_requires_measured_stage_and_unchanged_payload(self):
        config = plan("delay", delayMs=8)
        raw = sensor_step_receipt(self.run, 102, 500.1, "applied")["result"]
        decision = raw["algorithmStep"]["observation"]["sensorAlgorithm"]
        native = decision["inputSensors"][0]
        raw["algorithmStep"]["timing"].update(requestBuildMs=9, totalMs=12, decisionMs=11)
        decision["fault"] = {"kind": "lidar", "effect": "delay", "step": 1, "planSha256": content_hash(config),
                             "original": deepcopy(native), "injected": deepcopy(native), "actualDelayMs": 8.5}
        self.assertEqual(self.check(raw, config), decision)
        for invalid in (7, 10, True, float("nan")):
            decision["fault"]["actualDelayMs"] = invalid
            with self.assertRaises(ValueError):
                self.check(raw, config)
        decision["fault"]["actualDelayMs"] = 8.5
        decision["fault"]["original"]["sha256"] = "c" * 64
        with self.assertRaises(ValueError):
            self.check(raw, config)

    def test_held_sample_needs_precise_pre_fault_source(self):
        config = plan("freeze", startStep=2, length=2)
        raw = sensor_step_receipt(self.run, 104, 500.2, "applied")["result"]
        decision = raw["algorithmStep"]["observation"]["sensorAlgorithm"]
        native = decision["inputSensors"][0]
        source = {**native, "frame": 101, "timestamp": 500.05}
        decision["fault"] = {"kind": "lidar", "effect": "freeze", "step": 3, "planSha256": content_hash(config),
                             "original": {**native, "sha256": "c" * 64}, "injected": deepcopy(native), "source": source}
        self.assertEqual(self.check(raw, config, index=3), decision)
        for changed in ({"frame": 102}, {"timestamp": 500.1}, {"sha256": "b" * 64}, {"generation": 3}):
            decision["fault"]["source"] = {**source, **changed}
            with self.assertRaises(ValueError):
                self.check(raw, config, index=3)


class FaultBindingTests(fixtures.SimulationSnapshotTests):
    async def test_fault_configuration_is_frozen_and_forwarded_only_when_enabled(self):
        config = plan()
        body = TestTaskCreate(projectId="project", name="Isolated sensor test",
            scenarioVersionId=self.version["id"], algorithmVersionId=self.algorithm["id"],
            executionConfig={"executionTarget": "carla-gateway", "mode": "single-ai", "faults": config,
                             "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                                                 "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                                               "resourceVersion": 1, "resourceType": "vehicle"}]}},
            evaluationConfig={"ruleId": self.rule["id"], "ruleVersion": self.rule["version"]})
        task_id = (await main.create_test_task(None, body))["data"]["id"]
        with patch.dict(os.environ, {"AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS": "0"}):
            blocked = await self.preflight(task_id)
            self.assertFalse(self.checks(blocked)["simulation_snapshot"]["passed"])
        self.assertEqual(self.provider_calls, [])
        with patch.dict(os.environ, {"AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS": "1"}):
            record = await self.create_bound(task_id)
            self.assertEqual(record["simulationSnapshot"]["components"]["faults"]["value"], config)
            await self.manager.gateway_action("initialize")
            command, = [body for method, path, body in self.wire.calls if method == "POST" and path.endswith("/command")]
            self.assertEqual(command["binding"]["sensorFaultHash"], content_hash(config))
            self.assertEqual(command["payload"]["sensorFault"], config)
            await self.manager.stop_run()


for _name in vars(fixtures.SimulationSnapshotTests):
    if _name.startswith("test_"):
        setattr(FaultBindingTests, _name, None)
