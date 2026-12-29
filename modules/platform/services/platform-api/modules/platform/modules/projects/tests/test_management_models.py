"""Management store and request contract tests, with no HTTP listener."""
from .test_management import (
    JsonFileManagementStore,
    _check_algorithm_contract,
    _derive_scenario_code,
    _migrate_scenario_fields,
    _task_derived_status,
    _task_run_states,
    _validate_execution_config,
    _validate_plan_cases,
    _validate_resource_config,
    _validate_scenario_assignment,
    main_module,
    tempfile,
    unittest,
)

class TestManagementStore(unittest.TestCase):
    def test_save_load_list_delete(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileManagementStore(d)
            rec = {"id": "p1", "code": "alpha", "name": "Alpha"}
            store.save("projects", rec)
            self.assertEqual(store.load("projects", "p1"), rec)
            self.assertEqual([r["id"] for r in store.list("projects")], ["p1"])
            self.assertTrue(store.delete("projects", "p1"))
            self.assertEqual(store.list("projects"), [])
            self.assertFalse(store.delete("projects", "p1"))
            with self.assertRaises(FileNotFoundError):
                store.load("projects", "p1")

    def test_corrupt_file_skipped_in_list_rejected_on_load(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileManagementStore(d)
            store.save("projects", {"id": "good", "code": "g"})
            bad = store._path("projects", "bad")
            bad.write_text("{not json", encoding="utf-8")
            self.assertEqual([r["id"] for r in store.list("projects")], ["good"])
            with self.assertRaises(ValueError):
                store.load("projects", "bad")


class TestScenarioMigration(unittest.TestCase):
    def test_derive_code(self):
        self.assertEqual(_derive_scenario_code("City Intersection Cruise", "x"),
                         "city-intersection-cruise")
        self.assertEqual(_derive_scenario_code("", "abcdef12-xxxx"), "sc-abcdef12")

    def test_migrate_adds_fields(self):
        sc = {"id": "s1", "name": "Old Scene"}
        self.assertTrue(_migrate_scenario_fields(sc))
        self.assertIsNone(sc["projectId"])
        self.assertEqual(sc["code"], "old-scene")
        self.assertEqual(sc["status"], "active")
        self.assertEqual(sc["resourceIds"], [])
        self.assertFalse(_migrate_scenario_fields(sc))

    def test_assignment_validation(self):
        # No projects exist in-process: any projectId is unknown.
        self.assertIn("not found",
                      _validate_scenario_assignment("nope", None, None) or "")
        self.assertIn("must be one of",
                      _validate_scenario_assignment(None, None, "weird") or "")
        self.assertIsNone(_validate_scenario_assignment(None, None, "active"))
        self.assertIsNone(_validate_scenario_assignment(None, "x-1", None))


class TestResourceValidation(unittest.TestCase):
    def test_vehicle(self):
        self.assertEqual(_validate_resource_config(
            "vehicle", {"model": "ferrari-488"}), [])
        self.assertIn("config.model",
                      _validate_resource_config("vehicle", {"model": "nope"})[0])
        self.assertIn("unknown key",
                      _validate_resource_config(
                          "vehicle", {"model": "sedan", "bogus": 1})[0])
        self.assertIn("config.role",
                      _validate_resource_config(
                          "vehicle", {"model": "sedan", "role": "ego"})[0])
        self.assertIn("dynamicsModel",
                      _validate_resource_config(
                          "vehicle", {"model": "sedan",
                                      "dynamics": {"dynamicsModel": "x"}})[0])

    def test_sensor_and_environment(self):
        self.assertEqual(_validate_resource_config(
            "sensor", {"sensorType": "lidar", "params": {"frequencyHz": 10}}), [])
        self.assertIn("config.sensorType",
                      _validate_resource_config("sensor", {"sensorType": "x"})[0])
        self.assertEqual(_validate_resource_config(
            "environment", {"weather": "rain", "friction": 0.5}), [])
        self.assertIn("config.weather",
                      _validate_resource_config("environment", {"weather": "x"})[0])
        self.assertIn("config.friction",
                      _validate_resource_config(
                          "environment", {"weather": "clear", "friction": 2})[0])


class TestAlgorithmContract(unittest.TestCase):
    GOOD = {"input": {"image": {"type": "object"}},
            "output": {"trajectory": {"type": "array"}}}

    def test_good_contract_passes(self):
        checks = _check_algorithm_contract(
            {"contract": self.GOOD, "protocol": "http"})
        self.assertTrue(all(c["passed"] for c in checks))

    def test_bad_field_type_fails(self):
        bad = {"input": {"image": {"type": "banana"}},
               "output": {"trajectory": {"type": "array"}}}
        checks = _check_algorithm_contract({"contract": bad, "protocol": "http"})
        self.assertTrue(any(not c["passed"] for c in checks))
        self.assertTrue(all("connected" not in c["detail"].lower()
                            for c in checks))

    def test_protocol_none_is_not_connected(self):
        checks = _check_algorithm_contract(
            {"contract": self.GOOD, "protocol": "none"})
        proto = [c for c in checks if c["name"] == "protocol"][0]
        self.assertTrue(proto["passed"])
        self.assertIn("not connected", proto["detail"])


class TestTaskAggregation(unittest.TestCase):
    def test_derived_status_from_history(self):
        task = {"id": "t", "status": "submitted", "runIds": ["r1"]}
        hist = {"runId": "r1", "runState": "COMPLETED", "scenarioId": "s",
                "frames": 40, "simulationTime": 2.0,
                "collisions": 0, "nearMisses": 0}
        main_module.run_history.append(hist)
        main_module.manager.run_record = None
        try:
            states = _task_run_states(task)
            self.assertEqual(states[0]["state"], "COMPLETED")
            self.assertEqual(states[0]["dataStatus"], "complete")
            self.assertEqual(states[0]["frames"], 40)
            self.assertEqual(_task_derived_status(task), "completed")
        finally:
            main_module.run_history.remove(hist)

    def test_unknown_run_is_incomplete_never_pass(self):
        task = {"id": "t", "status": "submitted", "runIds": ["missing"]}
        main_module.manager.run_record = None
        states = _task_run_states(task)
        self.assertEqual(states[0]["state"], "unknown")
        self.assertEqual(states[0]["dataStatus"], "incomplete")
        self.assertEqual(_task_derived_status(task), "incomplete")

    def test_execution_config_validation(self):
        self.assertEqual(_validate_execution_config(
            {"npcCount": 4, "timeScale": 1.0, "durationSec": 10}), [])
        self.assertIn("npcCount",
                      _validate_execution_config({"npcCount": 99})[0])
        self.assertIn("durationSec",
                      _validate_execution_config({"durationSec": 9999})[0])

    def test_plan_case_validation(self):
        self.assertIn("required", _validate_plan_cases([{}])[0])
        self.assertIn("not found",
                      _validate_plan_cases(
                          [{"scenarioVersionId": "nope"}])[0])
