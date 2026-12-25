"""Native dual-schema business persistence and explicit capture, no server."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_native_scene_models.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))



import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from app import main
from app.engine_gateway import GatewayCaptureRejected
from app.execution_preflight import content_hash
from app.models import CaptureExistingScenarioRequest, ScenarioUpdate
from app.native_scene_models import NATIVE_SCHEMA, parse_scene_snapshot, validate_scene_snapshot
from app.storage import JsonFileScenarioStorage
from test_execution_preflight import ExecutionPreflightTests

sys.path.insert(0, str(_REPOSITORY_ROOT))
from application.runtime.native_scene import validate_native_snapshot


def native_snapshot(scene_id=None, gateway_id=None):
    return {"schemaVersion": NATIVE_SCHEMA, "mode": "bind-existing", "sceneId": scene_id or str(uuid.uuid4()),
        "map": {"nativeName": "/Game/Carla/Maps/Town10HD_Opt"},
        "identity": {"gatewayId": gateway_id or str(uuid.uuid4()),
            "source": {"worldId": "13359419336507122940", "egoId": 34, "cameraId": None}, "sensors": []},
        "ego": {"actorId": 34, "typeId": "vehicle.tesla.model3", "initialStatePolicy": "preserve-existing",
            "physics": {"nativeModel": "carla-native", "massKg": 1847.0}},
        "nativeSensors": [], "auxiliarySources": [],
        "nativeWeather": {"precipitation": 0., "fog_density": 0., "sun_altitude_angle": 70., "sun_azimuth_angle": 0.,
            "wetness": 0., "cloudiness": 0., "wind_intensity": 0.},
        "captureEvidence": {"observedAt": 1796350000., "clock": {"frame": 100, "simulationTime": 5., "ageMs": 15.},
            "egoPose": {"x": 10., "y": -20., "z": .5, "yaw": 90.}, "speedMps": 0.},
        "metadata": {"name": "Captured native scene", "source": "native-current-world"}}


class NativeSceneModelTests(unittest.TestCase):
    def test_map_content_identity_is_preserved_by_both_contracts(self):
        snap = native_snapshot()
        snap["map"]["opendriveSha256"] = "a" * 64
        self.assertFalse(validate_scene_snapshot(snap))
        self.assertFalse(validate_native_snapshot(snap))
        self.assertEqual(parse_scene_snapshot(snap)["map"], snap["map"])
        for digest in (None, "", "A" * 64, 1, "a" * 63):
            snap["map"]["opendriveSha256"] = digest
            self.assertTrue(validate_scene_snapshot(snap))
            self.assertTrue(validate_native_snapshot(snap))

    def test_native_wire_roundtrip_and_gateway_compiler_validation_agree(self):
        native = native_snapshot()
        self.assertEqual(validate_scene_snapshot(native), [])
        self.assertEqual(validate_native_snapshot(native), [])
        self.assertEqual(parse_scene_snapshot(native), native)
        self.assertEqual(content_hash(parse_scene_snapshot(native)), main._snapshot_hash(native))
        with tempfile.TemporaryDirectory() as directory:
            store = JsonFileScenarioStorage(directory)
            scenario = {"id": native["sceneId"], "snapshot": native, "version": 1, "map": {"mapId": "Town10HD_Opt"}}
            version = main._new_version_record(scenario)
            store.save(scenario["id"], scenario, [version])
            stored = store.load_all()[scenario["id"]]
            self.assertEqual(stored["versions"][0]["snapshot"], native)
            self.assertEqual(stored["scenario"]["snapshot"], native)

    def test_native_malformed_variants_are_rejected_by_both_boundaries(self):
        changes = [lambda n: n.update(extra=True), lambda n: n["identity"]["source"].update(worldId=13359419336507122940),
            lambda n: n["identity"]["source"].update(egoId=True), lambda n: n["ego"]["physics"].update(massKg=float("nan")),
            lambda n: n["nativeWeather"].pop("precipitation"), lambda n: n["nativeWeather"].update(weather="ClearNoon"),
            lambda n: n["captureEvidence"]["clock"].update(ageMs=2000),
            lambda n: n["captureEvidence"]["egoPose"].update(x=float("inf")),
            lambda n: n["metadata"].update(source="normalized-editor"),
            lambda n: n["identity"]["sensors"].append({"kind": "camera", "sensorId": 42, "parentId": 34, "generation": 1})]
        for mutate in changes:
            native = native_snapshot(); mutate(native)
            self.assertTrue(validate_scene_snapshot(native))
            self.assertTrue(validate_native_snapshot(native))


class NativeCaptureTests(ExecutionPreflightTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.native = native_snapshot(gateway_id=self.session["gatewayId"])
        self.expected = copy.deepcopy(self.native["identity"])
        self.stack.enter_context(patch.object(main, "_require_perm", return_value={"id": "fixture-admin"}))
        self.persist = self.stack.enter_context(patch.object(main, "_persist_scenario"))
        self.audit = self.stack.enter_context(patch.object(main, "_audit"))
        def capture(method, path, request):
            self.assertEqual(method, "POST"); self.assertEqual(path, "/api/engine/execution/capture")
            snapshot = copy.deepcopy(self.native)
            snapshot.update(sceneId=request["sceneId"])
            snapshot["metadata"]["name"] = request["name"]
            return {"snapshot": snapshot, "profileHash": "a" * 64,
                    "observedAt": snapshot["captureEvidence"]["observedAt"], "limitations": ["Native source capture; no world changes"]}
        self.capture = AsyncMock(side_effect=capture)
        self.gateway.execute_request = self.capture

    async def test_capture_reuses_scenario_version_and_cannot_enter_demo_or_old_editor(self):
        before = len(main.scenarios)
        response = await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(name="Current native", expectedGateway=self.expected))
        scenario = response["data"]
        self.assertEqual(len(main.scenarios), before + 1)
        self.assertEqual(scenario["snapshot"]["schemaVersion"], NATIVE_SCHEMA)
        self.assertEqual(scenario["map"]["mapId"], "Town10HD_Opt")
        self.assertNotIn("roadFriction", scenario["environment"])
        version = main.scenario_versions[scenario["id"]][0]
        self.assertEqual(scenario["currentVersionId"], version["id"])
        self.assertEqual(version["snapshot"], scenario["snapshot"])
        self.persist.assert_called_once_with(scenario["id"])
        self.audit.assert_called_once()
        self.assertTrue((await main.validate_scenario(scenario["id"]))["data"]["valid"])
        update = await main.update_scenario(None, scenario["id"], ScenarioUpdate(snapshot=scenario["snapshot"]))
        self.assertEqual(update.status_code, 400)
        for target in (None, "demo"):
            with self.assertRaises(HTTPException):
                await self.manager.create_run({"scenarioId": scenario["id"], "versionId": version["id"], "executionTarget": target})

    async def test_imported_native_file_keeps_identity_in_fresh_immutable_version(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonFileScenarioStorage(directory)
            self.persist.side_effect = lambda sid: store.save(sid, main.scenarios[sid], main.scenario_versions[sid])
            body = {"scenario": {"id": self.native["sceneId"], "name": "Import", "snapshot": self.native}, "versions": []}
            first = (await main.import_scenario(None, body))["data"]
            second = (await main.import_scenario(None, body))["data"]
            self.assertNotEqual(first["id"], second["id"])
            self.assertTrue(second["importedAsNewId"])
            restored = store.load_all()[second["id"]]
            self.assertEqual(len(restored["versions"]), 1)
            version = restored["versions"][0]
            self.assertEqual(version["snapshot"]["identity"], self.native["identity"])
            self.assertEqual(version["id"], restored["scenario"]["currentVersionId"])
            self.assertEqual(version["snapshot"]["sceneId"], second["id"])

    async def test_invalid_import_envelope_and_unsafe_identity_return_field_errors(self):
        for body in [{"id": "../wrong", "name": "Test"}, {"id": []}, {"code": 123}, {"projectId": {}},
                     {"name": "Test", "map": {"mapId": "unknown"}},
                     {"scenario": {}, "unexpected": True}]:
            result = await main.import_scenario(None, body)
            self.assertEqual(result.status_code, 400, body)
        self.persist.assert_not_called()

    async def test_native_gateway_candidate_keeps_complete_source_scene_and_hash(self):
        self.native["map"]["opendriveSha256"] = "a" * 64
        scenario = (await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(name="Native", expectedGateway=self.expected)))["data"]
        self.session["source"] = copy.deepcopy(self.expected["source"])
        self.session["sensors"] = []
        # Direct formal Run on a native scene without a dynamics binding is blocked.
        with self.assertRaises(HTTPException) as blocked:
            await self.manager.create_run({"executionTarget": "carla-gateway", "scenarioId": scenario["id"],
                "versionId": scenario["currentVersionId"], "algorithmVersionId": "r02-alg@v1"})
        self.assertIn("动力学档案", blocked.exception.detail)
        profile = {"id": "dyn-fixture", "type": "vehicle", "version": 1, "history": [],
                   "config": {"model": "tesla-model3", "nativePhysics": {
                       "schemaVersion": "aw-hil.native-dynamics/2",
                       "blueprintId": "vehicle.tesla.model3", "source": "fixture",
                       "params": {"massKg": 1900.0}}}}
        with patch.dict(main.resources, {"dyn-fixture": profile}):
            record = await self.manager.create_run({"executionTarget": "carla-gateway", "scenarioId": scenario["id"],
                "versionId": scenario["currentVersionId"], "algorithmVersionId": "r02-alg@v1",
                "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "single",
                                    "vehicles": [{"vehicleKey": "ego", "resourceId": "dyn-fixture",
                                                  "resourceVersion": 1, "resourceType": "vehicle"}]}})
        self.assertEqual(record["state"], "CREATED")
        self.assertEqual(record["snapshotHash"], content_hash(scenario["snapshot"]))
        self.assertEqual(record["executionBinding"]["scene"]["snapshot"], scenario["snapshot"])

    async def test_capture_mismatched_or_invalid_response_never_persists(self):
        before = set(main.scenarios)
        good = self.capture.side_effect
        def wrong(method, path, request):
            result = good(method, path, request)
            result["snapshot"]["sceneId"] = str(uuid.uuid4())
            return result
        self.capture.side_effect = wrong
        with self.assertRaises(HTTPException):
            await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(name="Native", expectedGateway=self.expected))
        self.assertEqual(set(main.scenarios), before)
        self.persist.assert_not_called()
        self.audit.assert_not_called()

    async def test_capture_persistence_failure_rolls_back_both_business_collections(self):
        before = set(main.scenarios), set(main.scenario_versions)
        self.persist.side_effect = OSError("isolated write failure")
        with self.assertRaises(HTTPException):
            await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(name="Native", expectedGateway=self.expected))
        self.assertEqual((set(main.scenarios), set(main.scenario_versions)), before)
        self.audit.assert_not_called()

    async def test_grounded_capture_rejection_exposes_reason_without_writing_a_scenario(self):
        before = set(main.scenarios), set(main.scenario_versions)
        self.capture.side_effect = GatewayCaptureRejected("native_capture_timeout", 503)
        with self.assertRaises(HTTPException) as caught:
            await main.capture_existing_scenario(None, CaptureExistingScenarioRequest(name="Native", expectedGateway=self.expected))
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIn("native_capture_timeout", caught.exception.detail)
        self.assertEqual((set(main.scenarios), set(main.scenario_versions)), before)
        self.capture.assert_awaited_once()
        self.persist.assert_not_called()
        self.audit.assert_not_called()


for _name in list(vars(ExecutionPreflightTests)):
    if _name.startswith("test_"): setattr(NativeCaptureTests, _name, None)
