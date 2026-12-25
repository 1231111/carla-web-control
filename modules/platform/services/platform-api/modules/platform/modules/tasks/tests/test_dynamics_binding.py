"""Unified dynamics binding, capability matrix, versioning and report contracts."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_dynamics_binding.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(_REPOSITORY_ROOT))

from fastapi import HTTPException

from app import main
from app.dynamics_binding import (UNBOUND_MESSAGE, binding_from_config,
                                  build_dynamics_report, freeze_binding_resources,
                                  normalize_binding)
from app.dynamics_contract import capability_matrix, validate_profile
from app.models import ResourceCreate, ResourceUpdate, TestTaskCreate, TestTaskUpdate
from application.runtime.dynamics_capability import blocked_params, carla_family


def profile(mass=1900.0, target=None, params=None, model="tesla-model3",
            blueprint="vehicle.tesla.model3"):
    native = {"schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": blueprint,
              "source": "fixture", "params": params or {"massKg": mass}}
    if target:
        native["targetCarlaVersion"] = target
    return {"model": model, "nativePhysics": native}


def catalogue():
    return {
        "dyn-a": {"id": "dyn-a", "type": "vehicle", "version": 2,
                  "config": profile(1950.0),
                  "history": [{"version": 1, "config": profile(1900.0)}]},
        "dyn-b": {"id": "dyn-b", "type": "vehicle", "version": 1,
                  "config": profile(2650.0, model="nissan-patrol",
                                    blueprint="vehicle.nissan.patrol"),
                  "history": []},
    }


def binding(mode="single", rows=(("ego", "dyn-a", 1),)):
    return {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": mode,
            "vehicles": [{"vehicleKey": k, "resourceId": r, "resourceVersion": v,
                          "resourceType": "vehicle"} for k, r, v in rows]}


class BindingTests(unittest.TestCase):
    def test_single_per_vehicle_uniform_and_legacy_normalize(self):
        single = binding_from_config({"mode": "single-ai", "dynamicsBinding": binding()})
        self.assertEqual(single["vehicles"][0]["vehicleKey"], "ego")
        legacy = binding_from_config({"mode": "single-ai", "resourceVersions": [
            {"type": "vehicle", "id": "dyn-a", "version": 1}]})
        self.assertEqual(legacy, single)
        uniform = normalize_binding(binding("uniform", (("V1", "dyn-a", 1),)),
                                    ("V1", "V2", "V3", "V4"))
        self.assertEqual(uniform["mode"], "per-vehicle")
        self.assertEqual([v["vehicleKey"] for v in uniform["vehicles"]],
                         ["V1", "V2", "V3", "V4"])
        per = binding_from_config({"mode": "multi-vut", "dynamicsBinding": binding(
            "per-vehicle", (("V1", "dyn-a", 1), ("V2", "dyn-b", 1),
                            ("V3", "dyn-a", 2), ("V4", "dyn-b", 1)))})
        self.assertEqual(per["vehicles"][2]["resourceVersion"], 2)

    def test_formal_unbound_and_mismatch_rejected_in_chinese(self):
        for cfg in ({"mode": "single-ai"}, {"brakeTest": {}}, {"trafficPlan": {}},
                    {"faults": {}}, {"mode": "multi-vut", "cloudControl": {}}):
            with self.assertRaises(ValueError) as raised:
                binding_from_config(cfg)
            self.assertIn("动力学档案", str(raised.exception))
        self.assertIsNone(binding_from_config({}))  # draft stays unbound
        with self.assertRaises(ValueError):
            binding_from_config({"mode": "single-ai", "dynamicsBinding": binding(),
                                 "resourceVersions": [{"type": "vehicle", "id": "dyn-a",
                                                       "version": 2}]})
        with self.assertRaises(ValueError):  # missing V4
            normalize_binding(binding("per-vehicle", (("V1", "dyn-a", 1),)),
                              ("V1", "V2", "V3", "V4"))

    def test_freeze_is_self_contained_and_blueprint_checked(self):
        cat = catalogue()
        rows = freeze_binding_resources(binding_from_config(
            {"mode": "single-ai", "dynamicsBinding": binding()}), cat)
        self.assertEqual(rows[0]["value"]["nativePhysics"]["params"]["massKg"], 1900.0)
        cat["dyn-a"]["history"] = []  # eviction cannot affect the frozen row
        self.assertEqual(rows[0]["value"]["nativePhysics"]["params"]["massKg"], 1900.0)
        with self.assertRaises(ValueError):
            freeze_binding_resources(binding(), catalogue(), {"ego": "vehicle.nissan.patrol"})
        with self.assertRaises(ValueError):
            freeze_binding_resources(binding(rows=(("ego", "missing", 1),)), catalogue())
        with self.assertRaises(ValueError):
            freeze_binding_resources(binding(rows=(("ego", "dyn-a", 99),)), catalogue())


class CapabilityMatrixTests(unittest.TestCase):
    def test_matrix_statuses_and_backend_mirror_agree(self):
        matrix = capability_matrix()
        by_key = {row["key"]: row for row in matrix["parameters"]}
        self.assertEqual(by_key["massKg"]["versions"]["0.9.16"]["status"], "supported")
        self.assertEqual(by_key["wheels.absEnabled"]["versions"]["0.9.16"]["status"],
                         "unsupported")
        self.assertEqual(by_key["centerOfMassM"]["versions"]["0.9.16"]["status"],
                         "needs-verification")
        self.assertTrue(all(row["versions"]["1.0"]["status"] == "supported"
                            for row in matrix["parameters"]))
        self.assertTrue(all(row["labelZh"] for row in matrix["parameters"]))
        # Backend mirror must not drift from the platform single source.
        for row in matrix["parameters"]:
            key = row["key"]
            if key.startswith("wheels."):
                params = {"wheels": [{"position": "FL", key.split(".", 1)[1]: True}]}
            elif key == "centerOfMassM":
                params = {key: {"x": 0.0}}
            elif key in ("torqueCurve", "steeringCurve"):
                params = {key: [[0, 0], [1, 1]]}
            elif key in ("forwardGearRatios", "reverseGearRatios"):
                params = {key: [1.0]}
            elif key == "useAutomaticGears":
                params = {key: True}
            else:
                params = {key: 1.0}
            blocked = dict(blocked_params(params, "0.9.16"))
            status = row["versions"]["0.9.16"]["status"]
            self.assertEqual(key in blocked, status != "supported", key)
            if key in blocked:
                self.assertEqual(blocked[key], status, key)

    def test_target_version_save_gate_and_legacy_compat(self):
        validate_profile(profile(target="1.0", params={"massKg": 1900.0,
                                                       "dragCoefficient": 0.3}))
        validate_profile(profile(target="0.9.16"))  # mass only
        validate_profile(profile(params={"massKg": 1900.0, "dragCoefficient": 0.3}))
        with self.assertRaises(ValueError) as raised:
            validate_profile(profile(target="0.9.16",
                                     params={"massKg": 1900.0, "dragCoefficient": 0.3}))
        self.assertIn("需真机核验", str(raised.exception))
        with self.assertRaises(ValueError) as raised:
            validate_profile(profile(target="0.9.16", params={
                "wheels": [{"position": "FL", "absEnabled": True}]}))
        self.assertIn("不支持", str(raised.exception))
        with self.assertRaises(ValueError):
            validate_profile(profile(target="0.9.15"))
        self.assertEqual(carla_family("1.0.0"), "1.0")
        self.assertEqual(carla_family("0.9.16"), "0.9.16")
        self.assertIsNone(carla_family("unknown"))


class ReportTests(unittest.TestCase):
    def test_multi_parameter_report_with_wheels_and_legacy_mass(self):
        params = {"massKg": 1900.0, "dragCoefficient": 0.3,
                  "wheels": [{"position": "FL", "frictionMultiplier": 1.2}]}
        cat = {"dyn-a": {"id": "dyn-a", "type": "vehicle", "version": 1,
                         "config": profile(params=params), "history": []}}
        rows = freeze_binding_resources(binding(), cat)
        before = {"massKg": 1847.0, "dragCoefficient": 0.28,
                  "wheels": [{"position": "FL", "frictionMultiplier": 1.0}]}
        receipt = lambda phase, readback, mass: {
            "state": phase, "beforeMassKg": 1847.0, "targetMassKg": 1900.0,
            "readbackMassKg": mass, "beforeParams": before, "readbackParams": readback,
            "paramsApplied": ["massKg", "dragCoefficient", "wheels.FL.frictionMultiplier"]}
        report = build_dynamics_report(binding(), rows, {"ego": {
            "initialize": receipt("applied", params, 1900.0),
            "stop": receipt("restored", before, 1847.0)}})
        self.assertEqual(report["status"], "applied-and-restored")
        by_key = {p["key"]: p for p in report["vehicles"][0]["parameters"]}
        self.assertEqual(by_key["massKg"]["labelZh"], "整车质量")
        self.assertEqual(by_key["massKg"]["unit"], "kg")
        self.assertEqual((by_key["massKg"]["baseline"], by_key["massKg"]["target"],
                          by_key["massKg"]["readback"], by_key["massKg"]["restored"]),
                         (1847.0, 1900.0, 1900.0, 1847.0))
        self.assertIn("wheels.FL.frictionMultiplier", by_key)
        self.assertTrue(all(p["readbackMatched"] and p["restoredMatched"]
                            for p in by_key.values()))
        legacy = build_dynamics_report(binding(), rows, {"ego": {
            "initialize": {"beforeMassKg": 1847.0, "readbackMassKg": 1900.0},
            "stop": {"readbackMassKg": 1847.0}}})
        self.assertEqual(legacy["status"], "legacy-mass-only")
        self.assertEqual(build_dynamics_report(None, None, None)["status"], "legacy-unbound")
        self.assertEqual(build_dynamics_report(binding(), rows, {})["status"],
                         "bound-not-applied")


class EntranceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = []
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = main.JsonFileManagementStore(Path(directory.name) / "mgmt")
        self.tasks, self.plans = {}, {}
        patches = [
            patch.object(main, "_require_perm", return_value={"id": "fixture"}),
            patch.object(main, "_audit"),
            patch.object(main, "management_store", store),
            patch.dict(main.resources, catalogue(), clear=True),
            patch.object(main, "projects", {"p": {"id": "p", "status": "active"}}),
            patch.object(main, "test_tasks", self.tasks),
            patch.object(main, "test_plans", self.plans),
            patch.dict(main._MGMT, {"test-tasks": self.tasks, "test-plans": self.plans,
                                    "resources": main.resources}),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    async def test_formal_task_unbound_blocked_draft_allowed(self):
        scene = {"id": "scene", "snapshot": {"mode": "bind-existing"}}
        version = {"id": "v1", "snapshot": scene["snapshot"]}
        with patch.object(main, "_resolve_scenario_version", return_value=(scene, version)):
            formal = await main.create_test_task(None, TestTaskCreate(
                projectId="p", scenarioVersionId="v1",
                executionConfig={"mode": "single-ai", "executionTarget": "carla-gateway"}))
            self.assertEqual(formal.status_code, 400)
            self.assertIn("动力学档案", json.loads(formal.body)["message"])
            draft = await main.create_test_task(None, TestTaskCreate(
                projectId="p", scenarioVersionId="v1", executionConfig={}))
            self.assertEqual(draft["data"]["dynamicsBindingStatus"], "legacy-unbound")
            bound = await main.create_test_task(None, TestTaskCreate(
                projectId="p", scenarioVersionId="v1",
                executionConfig={"mode": "single-ai", "executionTarget": "carla-gateway",
                                 "dynamicsBinding": binding()}))
            self.assertEqual(bound["data"]["dynamicsBindingStatus"], "bound")
            self.assertEqual(bound["data"]["dynamicsBinding"]["vehicles"][0]["resourceId"],
                             "dyn-a")

    async def test_plan_generation_inherits_binding_atomically(self):
        scene = {"id": "scene", "snapshot": {"mode": "bind-existing"}}
        version = {"id": "v1", "snapshot": scene["snapshot"]}
        self.plans["plan"] = {"id": "plan", "projectId": "p", "name": "计划", "status": "active",
                              "cases": [{"scenarioVersionId": "v1", "name": "用例1"},
                                        {"scenarioVersionId": "v1", "name": "用例2",
                                         "dynamicsBinding": binding(rows=(("ego", "dyn-a", 2),))}]}
        with patch.object(main, "_resolve_scenario_version", return_value=(scene, version)):
            blocked = await main.generate_tasks_from_plan(None, "plan", {
                "executionConfig": {"mode": "single-ai", "executionTarget": "carla-gateway"}})
            self.assertEqual(blocked.status_code, 400)
            self.assertEqual(self.tasks, {})  # nothing created
            created = await main.generate_tasks_from_plan(None, "plan", {
                "executionConfig": {"mode": "single-ai", "executionTarget": "carla-gateway",
                                    "dynamicsBinding": binding()}})
            self.assertEqual(created["data"]["count"], 2)
            versions = sorted(t["dynamicsBinding"]["vehicles"][0]["resourceVersion"]
                              for t in created["data"]["tasks"])
            self.assertEqual(versions, [1, 2])  # template inherited, case overrides

    async def test_update_draft_task_repairs_binding_and_refreezes(self):
        scene = {"id": "scene", "snapshot": {"mode": "bind-existing"}}
        version = {"id": "v1", "snapshot": scene["snapshot"]}
        legacy = {"id": "task-legacy", "projectId": "p", "name": "旧正式任务",
                  "scenarioVersionId": "v1", "algorithmVersionId": None, "testPlanId": None,
                  "executionConfig": {"mode": "single-ai", "executionTarget": "carla-gateway"},
                  "evaluationConfig": {}, "status": "draft", "runIds": [],
                  "createdAt": "2026-01-01T00:00:00+00:00",
                  "updatedAt": "2026-01-01T00:00:00+00:00",
                  "frozenInputs": {"stale": True}, "frozenInputsHash": "stale"}
        self.tasks["task-legacy"] = deepcopy(legacy)
        body = TestTaskUpdate(
            projectId="p", name="旧正式任务（已绑定）", scenarioVersionId="v1",
            executionConfig={"mode": "single-ai", "executionTarget": "carla-gateway",
                             "dynamicsBinding": binding(),
                             "resourceVersions": [{"type": "vehicle", "id": "dyn-a", "version": 1}]},
            evaluationConfig={}, expectedUpdatedAt=legacy["updatedAt"])
        with patch.object(main, "_resolve_scenario_version", return_value=(scene, version)):
            updated = await main.update_test_task(None, "task-legacy", body)
        self.assertEqual(updated["data"]["id"], "task-legacy")
        self.assertEqual(updated["data"]["createdAt"], legacy["createdAt"])
        self.assertEqual(updated["data"]["status"], "draft")
        self.assertEqual(updated["data"]["runIds"], [])
        self.assertEqual(updated["data"]["dynamicsBindingStatus"], "bound")
        stored = self.tasks["task-legacy"]
        self.assertEqual(stored["executionConfig"]["dynamicsBinding"], binding())
        self.assertNotEqual(stored["frozenInputsHash"], "stale")
        self.assertEqual(stored["frozenInputs"]["resources"][0]["id"], "dyn-a")
        self.assertEqual(stored["frozenInputs"]["resources"][0]["version"], 1)

    async def test_update_task_guards_leave_original_unchanged(self):
        scene = {"id": "scene", "snapshot": {"mode": "bind-existing"}}
        version = {"id": "v1", "snapshot": scene["snapshot"]}
        base = {"id": "t", "projectId": "p", "name": "草稿", "scenarioVersionId": "v1",
                "algorithmVersionId": None, "testPlanId": None,
                "executionConfig": {"mode": "single-ai", "executionTarget": "carla-gateway",
                                    "dynamicsBinding": binding()},
                "evaluationConfig": {}, "status": "draft", "runIds": [],
                "createdAt": "2026-01-01T00:00:00+00:00",
                "updatedAt": "2026-01-02T00:00:00+00:00"}
        formal = {"mode": "single-ai", "executionTarget": "carla-gateway"}
        bound = {**formal, "dynamicsBinding": binding()}
        cases = [
            # formal edit without a binding: Chinese rejection
            (deepcopy(base), TestTaskUpdate(projectId="p", scenarioVersionId="v1",
                                            executionConfig=formal), 400, "动力学档案"),
            # stale optimistic-concurrency version
            (deepcopy(base), TestTaskUpdate(projectId="p", scenarioVersionId="v1",
                                            executionConfig=bound,
                                            expectedUpdatedAt="2026-01-01T00:00:00+00:00"),
             409, "版本冲突"),
            # already ran / not draft
            ({**deepcopy(base), "status": "submitted", "runIds": ["run-1"]},
             TestTaskUpdate(projectId="p", scenarioVersionId="v1", executionConfig=bound),
             409, "仅草稿"),
            ({**deepcopy(base), "runIds": ["run-1"]},
             TestTaskUpdate(projectId="p", scenarioVersionId="v1", executionConfig=bound),
             409, "仅草稿"),
            # fleet task and conversion to cloud are both refused here
            ({**deepcopy(base), "executionConfig": {
                "mode": "multi-vut", "executionTarget": "carla-gateway",
                "cloudControl": {}, "bsm": None}},
             TestTaskUpdate(projectId="p", scenarioVersionId="v1", executionConfig=bound),
             409, "四车云控"),
            (deepcopy(base), TestTaskUpdate(projectId="p", scenarioVersionId="v1",
                                            executionConfig={"mode": "multi-vut",
                                                             "cloudControl": {}, "bsm": None}),
             409, "四车云控"),
            # unresolvable dynamics version / plan / algorithm
            (deepcopy(base), TestTaskUpdate(
                projectId="p", scenarioVersionId="v1",
                executionConfig={**formal, "dynamicsBinding": binding(rows=(("ego", "dyn-a", 99),))}),
             400, "动力学档案"),
            (deepcopy(base), TestTaskUpdate(projectId="p", scenarioVersionId="v1",
                                            testPlanId="missing", executionConfig=bound),
             400, "testPlanId"),
        ]
        with patch.object(main, "_resolve_scenario_version", return_value=(scene, version)):
            for original, body, status, needle in cases:
                self.tasks["t"] = deepcopy(original)
                result = await main.update_test_task(None, "t", body)
                self.assertEqual(result.status_code, status, needle)
                self.assertIn(needle, json.loads(result.body)["message"])
                self.assertEqual(self.tasks["t"], original)
            with self.assertRaises(HTTPException) as raised:
                await main.update_test_task(None, "missing", cases[0][1])
            self.assertEqual(raised.exception.status_code, 404)

    async def test_plan_generation_binding_spellings_do_not_conflict(self):
        scene = {"id": "scene", "snapshot": {"mode": "bind-existing"}}
        version = {"id": "v1", "snapshot": scene["snapshot"]}
        # Template declares dynamicsBinding v1; the case restates only
        # resourceVersions v2 — the case binding wins, no false conflict.
        self.plans["plan"] = {"id": "plan", "projectId": "p", "name": "计划", "status": "active",
                              "cases": [{"scenarioVersionId": "v1", "executionConfig": {
                                  "resourceVersions": [{"type": "vehicle", "id": "dyn-a", "version": 2}]}},
                                        {"scenarioVersionId": "v1",
                                         "dynamicsBinding": binding(rows=(("ego", "dyn-a", 2),))}]}
        with patch.object(main, "_resolve_scenario_version", return_value=(scene, version)):
            created = await main.generate_tasks_from_plan(None, "plan", {
                "executionConfig": {"mode": "single-ai", "executionTarget": "carla-gateway",
                                    "dynamicsBinding": binding(),
                                    "resourceVersions": [{"type": "vehicle", "id": "dyn-a",
                                                          "version": 1}]}})
            self.assertEqual(created["data"]["count"], 2)
            self.assertEqual([t["dynamicsBinding"]["vehicles"][0]["resourceVersion"]
                              for t in created["data"]["tasks"]], [2, 2])
            cloud = await main.generate_tasks_from_plan(None, "plan", {
                "executionConfig": {"mode": "single-ai", "cloudControl": {},
                                    "dynamicsBinding": binding()}})
            self.assertEqual(cloud.status_code, 400)
            self.assertIn("四车云控", json.loads(cloud.body)["message"])

    async def test_cloud_markers_and_uniform_expansion(self):
        for cfg in ({"mode": "multi-vut", "dynamicsBinding": binding(
                        "per-vehicle", tuple((k, "dyn-a", 1) for k in ("V1", "V2", "V3", "V4")))},
                    {"cloudControl": {}, "bsm": None}):
            result = await main.create_test_task(None, TestTaskCreate(
                projectId="p", scenarioVersionId="fleet-map-x", executionConfig=cfg))
            self.assertEqual(result.status_code, 400)
            self.assertIn("四车云控", json.loads(result.body)["message"])
        cfg = {"mode": "multi-vut", "executionTarget": "carla-gateway", "bsm": None,
               "cloudControl": {"cloudVersion": "aw-hil.cloud-control/1",
                                "policyVersion": "aw-hil.cooperative/1", "steps": 12,
                                "blueprints": ["vehicle.tesla.model3"] * 4},
               "dynamicsBinding": binding("uniform", (("V1", "dyn-a", 1),))}
        with patch.object(main.fleet_runs, "freeze",
                          AsyncMock(return_value={"schemaVersion": "fixture"})):
            created = await main.create_test_task(None, TestTaskCreate(
                projectId="p", scenarioVersionId="fleet-map-x", executionConfig=cfg))
        stored = created["data"]["executionConfig"]["dynamicsBinding"]
        self.assertEqual(stored["mode"], "per-vehicle")
        self.assertEqual([v["vehicleKey"] for v in stored["vehicles"]],
                         ["V1", "V2", "V3", "V4"])

    async def test_resource_save_versions_and_expected_version_gate(self):
        created = await main.create_resource(None, ResourceCreate(
            type="vehicle", name="档案", config=profile(1900.0, target="1.0")))
        rec = created["data"]
        self.assertEqual(rec["version"], 1)
        self.assertEqual(rec["capabilities"]["nativePhysics"]["targetCarlaVersion"], "1.0")
        conflict = await main.update_resource(None, rec["id"], ResourceUpdate(
            config=profile(1950.0, target="1.0"), expectedVersion=99))
        self.assertEqual(conflict.status_code, 409)
        updated = await main.update_resource(None, rec["id"], ResourceUpdate(
            config=profile(1950.0, target="1.0"), expectedVersion=1))
        self.assertEqual(updated["data"]["version"], 2)
        self.assertEqual(updated["data"]["history"][0]["version"], 1)
        rows = freeze_binding_resources(
            binding(rows=(("ego", rec["id"], 1),)), main.resources)
        self.assertEqual(rows[0]["value"]["nativePhysics"]["params"]["massKg"], 1900.0)
        blueprint = await main.update_resource(None, rec["id"], ResourceUpdate(
            config=profile(2650.0, model="nissan-patrol",
                           blueprint="vehicle.nissan.patrol"), expectedVersion=2))
        self.assertEqual(blueprint.status_code, 409)
        unsupported = await main.create_resource(None, ResourceCreate(
            type="vehicle", name="旧版", config=profile(
                target="0.9.16", params={"massKg": 1900.0, "dragCoefficient": 0.3})))
        self.assertEqual(unsupported.status_code, 400)
        self.assertIn("需真机核验", json.loads(unsupported.body)["message"])


if __name__ == "__main__":
    unittest.main()
