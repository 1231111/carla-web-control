"""The single scene writer rejects damaged envelopes and stale authoring writes."""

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
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from fastapi import HTTPException

from app import main
from app.authoring_access import check_authoring_fields, require_authoring_match
from app.authoring_document_v1 import make_envelope, read_document, to_snapshot
from app.authoring_schema_v1 import DOCUMENT_CONTRACT, SceneDocument
from app.scene_models import SceneSnapshot, default_snapshot, validate_snapshot
import modules.platform.modules.tasks.tests.test_execution_preflight as run_tests
import modules.platform.modules.scenarios.tests.test_scene_model as legacy_tests
from modules.platform.modules.resource_library.tests.test_actor_assets import asset as asset_fixture, glb as glb_fixture
from modules.platform.modules.resource_library.tests.test_actor_asset_frames import manual as frame_fixture

BASE, http = legacy_tests.BASE, legacy_tests.http
ROAD_RAW=b'''<OpenDRIVE><header revMajor="1" revMinor="6" name="material-fixture"/><road name="main" id="1" junction="-1" length="80" rule="RHT"><planView><geometry s="0" x="0" y="0" hdg="0" length="80"><line/></geometry></planView><lanes><laneSection s="0"><left><lane id="1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/><material sOffset="0" friction="0.4"/></lane></left><center><lane id="0" type="none"/></center><right><lane id="-1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/><material sOffset="0" friction="0.4"/></lane></right></laneSection></lanes></road></OpenDRIVE>'''
ROAD_SHA=hashlib.sha256(ROAD_RAW).hexdigest()


def document():
    return SceneDocument.model_validate({
        "schemaVersion": DOCUMENT_CONTRACT, "name": "制作契约测试",
        "road": {"source": "carla-map", "mapName": "Town03", "roadMu": 0.8},
        "actors": [{"id": "ego", "name": "主车", "role": "ego", "kind": "vehicle",
                    "assetId": "test-car", "assetVersion": 1, "blueprintId": "vehicle.test",
                    "pose": {"x": 1, "y": 2, "yawDeg": 90}, "speedMps": 0}],
        "environment": {"weather": "clear"}, "durationS": 60,
        "provenance": {"source": "contract-fixture"}})


class AuthoringContractTests(unittest.TestCase):
    def test_script_projection_cannot_silently_bypass_native_event_admission(self):
        from app.authoring_execution import _support
        raw = document().model_dump(mode='json', exclude_none=True)
        for actor in raw['actors']:
            actor.update(assetDigest='a'*64, evaluationRefs=['safe'] if actor['role']=='ego' else [], behaviors=[])
        ego = next(a for a in raw['actors'] if a['role']=='ego')
        raw['script'] = {'schemaVersion':'aw-hil.scene-script/1', 'template':'custom', 'stopLines':[], 'events':[],
            'evaluations':[{'id':'safe','metric':'collision-count','actorId':ego['id'],'comparison':'at-most','threshold':0,'required':True}]}
        original = SceneDocument.model_validate(raw)
        self.assertEqual(original, read_document(to_snapshot(original)))
        with self.assertRaisesRegex(ValueError, 'script_runtime_unverified'):
            _support(original)

    def test_old_serialization_does_not_gain_optional_metadata(self):
        old = default_snapshot("test", "旧场景", "Town03", created_at="2026-12-01").model_dump(mode="json")
        self.assertNotIn("authoringDocument", old["metadata"])
        self.assertEqual(old, SceneSnapshot.model_validate(old).model_dump(mode="json"))

    def test_envelope_survives_platform_expansion(self):
        source = to_snapshot(document())
        self.assertEqual([], validate_snapshot(source))
        restored = SceneSnapshot.model_validate(source).model_dump(mode="json")
        self.assertEqual(document(), read_document(restored))
        self.assertEqual(source["metadata"]["authoringDocument"], restored["metadata"]["authoringDocument"])
        self.assertEqual(90, restored["egoVehicle"]["pose"]["yaw"])

    def test_open_scenario_environment_stays_complete_in_envelope_without_changing_snapshot_model(self):
        raw = document().model_dump(mode="json", exclude_none=True)
        catalog = {"source": "offline-contract-fixture，不代表实测气象", "cloudState": "overcast",
                   "dateTime": "2024-02-29T07:30:05.125", "fogVisualRangeM": 500.0,
                   "roadFrictionScaleFactor": 0.7,
                   "sun": {"azimuthRad": 0.0, "elevationRad": -0.2, "intensity": 0.0}}
        raw["environment"].update(clockTime="07:30", openScenario=catalog)
        authored = SceneDocument.model_validate(raw)
        source = to_snapshot(authored)
        self.assertNotIn("openScenario", source["environment"])
        self.assertEqual(catalog, source["metadata"]["authoringDocument"]["document"]["environment"]["openScenario"])
        self.assertEqual([], validate_snapshot(source))
        restored = SceneSnapshot.model_validate(source).model_dump(mode="json")
        self.assertEqual(authored, read_document(restored))
        self.assertEqual(source["metadata"]["authoringDocument"], restored["metadata"]["authoringDocument"])
        tampered = deepcopy(restored)
        tampered["metadata"]["authoringDocument"]["document"]["environment"]["openScenario"]["sun"]["intensity"] = 999
        self.assertTrue(validate_snapshot(tampered))

    def test_standard_environment_is_preserved_in_envelope_and_legacy_projection_stays_strict(self):
        raw = document().model_dump(mode="json", exclude_none=True)
        raw["environment"] = {"weather": "clear", "clockTime": "12:00", "standardDefinition": {
            "schemaVersion": "aw-hil.standard-environment-definition/1", "dateTime": "2026-12-23T12:00:00",
            "animation": False, "cloudState": "free", "sun": {"intensityLux": 100000, "azimuthRad": 1.1, "elevationRad": .8},
            "fogVisualRangeM": 10000, "precipitation": {"type": "dry", "intensity": 0},
            "source": {"kind": "design", "reference": "isolated protocol design; not measured weather"}}}
        original = SceneDocument.model_validate(raw)
        snapshot = to_snapshot(original)
        self.assertNotIn("standardDefinition", snapshot["environment"])
        self.assertEqual([], validate_snapshot(snapshot))
        restored = SceneSnapshot.model_validate(snapshot).model_dump(mode="json")
        self.assertEqual(original, read_document(restored))
        self.assertEqual(make_envelope(original)["sha256"], make_envelope(read_document(restored))["sha256"])
        invalid = deepcopy(snapshot)
        invalid["environment"]["standardDefinition"] = raw["environment"]["standardDefinition"]
        self.assertTrue(any(item.field == "environment.standardDefinition" for item in validate_snapshot(invalid)))

    def test_tampering_and_projection_mismatch_are_rejected(self):
        for target in ("hash", "pose", "static", "source", "schema"):
            snap = to_snapshot(document())
            if target == "hash": snap["metadata"]["authoringDocument"]["sha256"] = "0" * 64
            if target == "pose": snap["egoVehicle"]["pose"]["yaw"] = 1
            if target == "static": snap["obstacles"].append({"id": "fake", "kind": "box", "pose": {"x": 0, "y": 0}, "size": {"x": 1, "y": 1, "z": 1}})
            if target == "source": snap["metadata"]["source"] = "workstation"
            if target == "schema": snap["metadata"]["authoringDocument"]["document"]["schemaVersion"] = "unsupported"
            self.assertTrue(validate_snapshot(snap), target)

    def test_custom_road_requires_matching_verified_envelope(self):
        raw = document().model_dump(mode="json", exclude_none=True)
        raw["road"] = {"source": "opendrive", "fileSha256": "a" * 64,
                       "sourceFileId": "a" * 64, "roadMu": 0.8}
        snap = to_snapshot(SceneDocument.model_validate(raw))
        self.assertEqual([], validate_snapshot(snap))
        for value in ("OpenDRIVE/" + "b" * 64, "Town99"):
            bad = deepcopy(snap)
            bad["map"]["mapId"] = value
            self.assertTrue(validate_snapshot(bad))
        del snap["metadata"]["authoringDocument"]
        self.assertTrue(validate_snapshot(snap))

    def test_conditional_writer_checks_before_mutation(self):
        snap = to_snapshot(document())
        digest = make_envelope(document())["sha256"]
        for condition, error in ((None, "428"), ('"' + "0" * 64 + '"', "412")):
            with self.assertRaisesRegex(ValueError, error):
                require_authoring_match(snap, condition)
        require_authoring_match(snap, f'"{digest}"')
        require_authoring_match({"metadata": {}}, None)
        check_authoring_fields(snap, {"name": document().name})
        with self.assertRaisesRegex(ValueError, "name"):
            check_authoring_fields(snap, {"name": "错误的名称"})

    def test_unhashed_optional_fields_cannot_override_authoring(self):
        for field, value in (("massKg", 4999), ("wheelbaseM", 7.8)):
            snap = to_snapshot(document())
            snap["egoVehicle"]["dynamics"][field] = value
            self.assertTrue(validate_snapshot(snap))
        for field, value in (("snow", 1), ("roadState", "icy")):
            snap = to_snapshot(document())
            snap["environment"][field] = value
            self.assertTrue(validate_snapshot(snap))
        for field, value in (("map", {}), ("environment", {}), ("engine", "demo")):
            with self.assertRaises(ValueError):
                check_authoring_fields(to_snapshot(document()), {field: value})

    def test_published_contract_matches_owner_source(self):
        tool = _REPOSITORY_ROOT / "modules/scene-editor/services/scene-editor-service/tools/publish-contract.py"
        spec = importlib.util.spec_from_file_location("publish_scene_contract", tool)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.publish(check=True)

    def test_road_storage_failures_reject_before_scene_publication(self):
        from app.standard_scene_files import StandardSceneFiles
        raw=document().model_dump(mode='json')
        raw['road']={'source':'opendrive','fileSha256':ROAD_SHA,'sourceFileId':ROAD_SHA,'roadMu':.4}
        snapshot=to_snapshot(SceneDocument.model_validate(raw))
        for failure,status in ((FileNotFoundError(),422),(ValueError('道路原件损坏'),422),
                               (PermissionError('storage unavailable'),503)):
            with self.subTest(failure=type(failure).__name__), \
                    patch.object(main._actor_asset_registry,'validate_scene'), \
                    patch.object(StandardSceneFiles,'open_drive_for_load',side_effect=failure) as read:
                with self.assertRaises(HTTPException) as rejected:
                    main._validate_scene_assets(snapshot)
                self.assertEqual(status,rejected.exception.status_code)
                read.assert_called_once_with(ROAD_SHA)

    def test_road_material_guard_rejects_unsupported_lane_sections(self):
        from app.authoring_road_material_binding import verify_road_material
        from xml.etree import ElementTree as ET
        for mutation in ('second-section','nonzero-start','nested-section'):
            with self.subTest(mutation=mutation):
                root=ET.fromstring(ROAD_RAW);lanes=root.find('road/lanes');section=lanes.find('laneSection')
                if mutation=='second-section':lanes.append(deepcopy(section))
                elif mutation=='nonzero-start':section.set('s','5')
                else:lanes.remove(section);ET.SubElement(lanes,'unsupported').append(section)
                encoded=ET.tostring(root);digest=hashlib.sha256(encoded).hexdigest()
                with self.assertRaisesRegex(ValueError,'唯一从零开始'):
                    verify_road_material(encoded,{'source':'opendrive','sourceFileId':digest,'fileSha256':digest,'roadMu':.4,'segments':[]})


class AuthoringWriterHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asset_temp = tempfile.TemporaryDirectory(prefix="authoring-asset-contract-")
        cls.addClassCleanup(cls.asset_temp.cleanup)
        with patch.dict(os.environ, {"AW_HIL_MANAGEMENT_DIR": cls.asset_temp.name,
                                    "AW_HIL_ACTOR_ASSET_DIR": str(Path(cls.asset_temp.name) / "files")}):
            legacy_tests.TestHttpScene.setUpClass.__func__(cls)
        cls.addClassCleanup(legacy_tests.TestHttpScene.tearDownClass.__func__, cls)
        cls.register_asset("test-car")
        request=urllib.request.Request(BASE+'/api/v1/scenarios/source-files?name=authoring-material-fixture.xodr',
            method='POST',data=ROAD_RAW,headers={'X-AW-User':'admin','Content-Type':'application/xml'})
        with urllib.request.urlopen(request,timeout=10) as response:
            if json.loads(response.read())['data']['id']!=ROAD_SHA:raise AssertionError('道路测试原件保存不一致')

    @classmethod
    def register_asset(cls, asset_id, *, kind="vehicle"):
        raw = glb_fixture()
        digest = hashlib.sha256(raw).hexdigest()
        request = urllib.request.Request(BASE + "/api/v1/resources/actor-assets/files", method="POST", data=raw,
            headers={"X-AW-User": "admin", "X-Asset-Sha256": digest, "Content-Type": "model/gltf-binary"})
        with urllib.request.urlopen(request, timeout=10) as response:
            if json.loads(response.read())["data"]["storageVerified"] is not True:
                raise AssertionError("GLB fixture was not confirmed")
        value = asset_fixture(digest, asset_id=asset_id, kind=kind)
        status, body = cls().write("POST", "/api/v1/resources/actor-assets", {"asset": value,"frameDeclaration":frame_fixture(digest)})
        if status != 200 or body["data"]["available"] is not True:
            raise AssertionError(body)
        return value

    def write(self, method, path, value, digest=None, *, actor="admin"):
        headers = {"Content-Type": "application/json"}
        if actor is not None:
            headers["X-AW-User"] = actor
        if digest is not None:
            headers["If-Match"] = f'"{digest}"'
        request = urllib.request.Request(BASE + path, method=method, headers=headers,
                                         data=json.dumps(value).encode())
        try:
            response = urllib.request.urlopen(request, timeout=10)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, json.loads(response.read())

    def test_anonymous_writes_cannot_create_import_update_or_publish(self):
        doc = document()
        collection = "/api/v1/scenarios"
        body = {"snapshot": to_snapshot(doc)}
        status, response = self.write("POST", collection, body)
        self.assertEqual(200, status, response)
        sid = response["data"]["id"]
        path = f"{collection}/{sid}"
        digest = make_envelope(doc)["sha256"]
        doc.durationS = 80
        changed = {"snapshot": to_snapshot(doc, sid)}
        before = {url: http("GET", url)[1]["data"] for url in (collection, path, path + "/versions")}
        for method, url, value, condition in (
            ("POST", collection, body, None),
            ("POST", collection + "/import", body, None),
            ("PUT", path, changed, digest),
            ("PUT", path, {"status": "archived"}, None),
            ("POST", path + "/versions", {}, digest),
        ):
            with self.subTest(method=method, url=url, fields=list(value)):
                status, response = self.write(method, url, value, condition, actor=None)
                self.assertEqual(401, status, response)
                self.assertEqual(401, response["code"])
                self.assertIn("用户身份", response["message"])
        for url, original in before.items():
            self.assertEqual(original, http("GET", url)[1]["data"], url)

    def test_management_only_update_preserves_document_and_published_version(self):
        status, response = self.write("POST", "/api/v1/scenarios", {"snapshot": to_snapshot(document())})
        self.assertEqual(200, status, response)
        original = response["data"]
        path = f"/api/v1/scenarios/{original['id']}"
        versions = http("GET", path + "/versions")[1]["data"]
        status, response = self.write("PUT", path, {"status": "archived"})
        self.assertEqual(200, status, response)
        stored = http("GET", path)[1]["data"]
        self.assertEqual("archived", stored["status"])
        self.assertEqual(original["snapshot"], stored["snapshot"])
        self.assertEqual(original["currentVersionId"], stored["currentVersionId"])
        self.assertEqual(versions, http("GET", path + "/versions")[1]["data"])

    def test_create_update_publish_readback_and_stale_rejection(self):
        doc = document()
        status, response = self.write("POST", "/api/v1/scenarios", {
            "name": doc.name, "snapshot": to_snapshot(doc)})
        self.assertEqual(200, status, response)
        row = response["data"]
        sid, v1 = row["id"], row["currentVersionId"]
        digest = make_envelope(doc)["sha256"]
        doc.durationS = 80
        changed = {"snapshot": to_snapshot(doc, sid)}
        self.assertEqual(428, self.write("PUT", f"/api/v1/scenarios/{sid}", changed)[0])
        self.assertEqual(412, self.write("PUT", f"/api/v1/scenarios/{sid}", changed, "0" * 64)[0])
        status, response = self.write("PUT", f"/api/v1/scenarios/{sid}", changed, digest)
        self.assertEqual(200, status, response)
        self.assertEqual(80, read_document(response["data"]["snapshot"]).durationS)
        self.assertEqual(412, self.write("POST", f"/api/v1/scenarios/{sid}/versions", {}, digest)[0])
        digest2 = make_envelope(doc)["sha256"]
        status, response = self.write("POST", f"/api/v1/scenarios/{sid}/versions", {}, digest2)
        self.assertEqual(200, status, response)
        v2 = response["data"]["versionRecord"]["id"]
        self.assertNotEqual(v1, v2)
        self.assertEqual(60, read_document(http("GET", f"/api/v1/scenarios/{sid}/versions/{v1}")[1]["data"]["snapshot"]).durationS)
        self.assertEqual(80, read_document(http("GET", f"/api/v1/scenarios/{sid}/versions/{v2}")[1]["data"]["snapshot"]).durationS)

    def test_reject_name_mismatch_before_persist(self):
        status, _ = self.write("POST", "/api/v1/scenarios", {"name": "不同名字", "snapshot": to_snapshot(document())})
        self.assertEqual(400, status)

    def test_snapshot_only_create_and_import_derive_authoritative_fields(self):
        raw = document().model_dump(mode="json", exclude_none=True)
        raw["road"] = {"source": "opendrive", "fileSha256": ROAD_SHA,
                       "sourceFileId": ROAD_SHA, "roadMu": 0.4}
        raw["environment"] = {"weather": "rain", "rain": 0.7}
        doc = SceneDocument.model_validate(raw)
        for path in ("/api/v1/scenarios", "/api/v1/scenarios/import"):
            status, response = self.write("POST", path, {"snapshot": to_snapshot(doc)})
            self.assertEqual(200, status, response)
            record = response["data"]
            self.assertEqual(doc.name, record["name"])
            self.assertEqual(doc.road.map_id, record["map"]["mapId"])
            self.assertEqual(0.4, record["environment"]["roadFriction"])
            self.assertEqual(doc, read_document(record["snapshot"]))
            status, _ = self.write("POST", path, {"name": "另一个名字", "snapshot": to_snapshot(doc)})
            self.assertEqual(400, status)

    def test_authoritative_scene_writer_rejects_friction_mismatch_or_missing_source(self):
        raw=document().model_dump(mode='json')
        raw['road']={'source':'opendrive','fileSha256':ROAD_SHA,'sourceFileId':ROAD_SHA,'roadMu':.8}
        wrong=SceneDocument.model_validate(raw)
        for path in ('/api/v1/scenarios','/api/v1/scenarios/import'):
            status,body=self.write('POST',path,{'snapshot':to_snapshot(wrong)})
            self.assertEqual(422,status,body)
        raw['road'].update(fileSha256='e'*64,sourceFileId='e'*64,roadMu=.4)
        status,body=self.write('POST','/api/v1/scenarios',{'snapshot':to_snapshot(SceneDocument.model_validate(raw))})
        self.assertEqual(422,status,body)

    def test_scene_and_version_summary_do_not_ship_full_snapshots(self):
        status,created=self.write('POST','/api/v1/scenarios',{'snapshot':to_snapshot(document())})
        self.assertEqual(200,status,created)
        sid=created['data']['id']
        page=http('GET','/api/v1/scenarios?summary=true&offset=0&limit=200')[1]['data']
        self.assertGreaterEqual(page['total'],1)
        row=next(row for row in page['scenarios'] if row['id']==sid)
        self.assertNotIn('snapshot',row);self.assertEqual('authored',row['sourceKind'])
        versions=http('GET',f'/api/v1/scenarios/{sid}/versions?summary=true')[1]['data']
        self.assertEqual(1,versions['total']);self.assertNotIn('snapshot',versions['versions'][0])
        self.assertIn('snapshot',http('GET',f'/api/v1/scenarios/{sid}/versions')[1]['data']['versions'][0])


class AuthoringExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Existing isolated fixtures supply a published scene, a bound algorithm
        # and a mock gateway. Keep the real snapshot and admission checks.
        await run_tests.ExecutionPreflightTests.asyncSetUp(self)
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(main, "gateway_execution_enabled", return_value=True))
        self.stack.enter_context(patch.object(main.local_versions, "switching", return_value=False))
        self.session["capabilities"]["runLifecycle"] = True
        self.version["snapshot"] = self.scene["snapshot"] = to_snapshot(document(), self.scene["id"])
        self.report = await self.manager.execution_preflight(self.cfg)
        failed = [row["name"] for row in self.report["checks"] if row.get("gating", True) and not row["passed"]]
        self.assertEqual(["authoring_execution"], failed, self.report["checks"])
        self.assertFalse(self.report["executionReady"])

    async def test_direct_run_without_mode_cannot_execute_compatibility_projection(self):
        self.assertNotIn("mode", self.cfg)
        with self.assertRaises(HTTPException) as rejected:
            await self.manager.create_run(self.cfg)
        self.assertEqual(409, rejected.exception.status_code)
        self.assertIn("受控导入和引擎回读", rejected.exception.detail)
        self.assertIsNone(self.manager.run_record)
        self.gateway.execute_request.assert_not_called()

    async def test_initialize_rechecks_an_existing_created_run_before_lease(self):
        # Reconstruct the frozen record a previous writer could have retained.
        binding = self.report["binding"]
        snapshot = binding.pop("simulationSnapshot")
        binding["simulationSnapshotHash"] = snapshot["sha256"]
        requested = snapshot["components"]["execution"]["value"]["requested"]
        record = self.manager._new_run_record(binding["scene"], {
            **self.cfg, **requested, "dynamicsModel": "carla", "participants": None})
        record.update(executionBinding=binding, simulationSnapshot=snapshot)
        self.manager.run_record = record
        before = deepcopy(record)
        with self.assertRaises(HTTPException) as rejected:
            await self.manager.gateway_action("initialize", record_id=record["id"])
        self.assertEqual(409, rejected.exception.status_code)
        self.assertIn("受控导入和引擎回读", rejected.exception.detail)
        self.assertEqual(before, self.manager.run_record)
        self.gateway.execute_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
