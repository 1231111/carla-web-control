"""Asset admission at the sole scene writer, over a real isolated HTTP server."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from pathlib import Path
import hashlib
import tempfile
import unittest
from unittest.mock import patch
import uuid

from app.authoring_document_v1 import make_envelope, to_snapshot
from app.authoring_schema_v1 import SceneDocument
from app.management_store import JsonFileManagementStore
from app.actor_assets import asset_resource_id
import modules.platform.modules.scenarios.tests.test_authoring_contract as contract_tests
from modules.platform.modules.scenarios.tests.test_authoring_contract import document, http


class AssetSceneHttpTests(unittest.TestCase):
    setUpClass = classmethod(contract_tests.AuthoringWriterHttpTests.setUpClass.__func__)
    register_asset = classmethod(contract_tests.AuthoringWriterHttpTests.register_asset.__func__)
    write = contract_tests.AuthoringWriterHttpTests.write

    def test_corrupt_unloaded_record_cannot_be_rebound_or_overwritten(self):
        aid = "reserved-" + uuid.uuid4().hex
        resource_file = Path(self.asset_temp.name) / "resources" / (asset_resource_id(aid) + ".json")
        damaged = b'{"format":"aw-hil-management-file","record":corrupt'
        resource_file.write_bytes(damaged)
        # The live server has no in-memory record for this reserved identity,
        # exactly as after startup skips an unreadable management JSON file.
        status, body = self.write("POST", "/api/v1/resources/actor-assets", {
            "asset": contract_tests.asset_fixture(hashlib.sha256(contract_tests.glb_fixture()).hexdigest(), asset_id=aid)})
        self.assertEqual(409, status, body)
        self.assertEqual(damaged, resource_file.read_bytes())

    def test_missing_version_blueprint_kind_rejected_without_scene_mutation(self):
        before = http("GET", "/api/v1/scenarios")[1]["data"]
        for changed in ({"assetId": "missing"}, {"assetVersion": 2},
                        {"blueprintId": "vehicle.wrong"}):
            raw = document().model_dump(mode="json")
            raw["actors"][0].update(changed)
            doc = SceneDocument.model_validate(raw)
            for route in ("/api/v1/scenarios", "/api/v1/scenarios/import"):
                status, body = self.write("POST", route, {"snapshot": to_snapshot(doc)})
                self.assertIn(status, (404, 409), body)
        self.assertEqual(before, http("GET", "/api/v1/scenarios")[1]["data"])

    def test_update_and_publish_recheck_original_and_keep_saved_versions(self):
        aid = "persist-" + uuid.uuid4().hex
        value = self.register_asset(aid)
        raw = document().model_dump(mode="json")
        raw["actors"][0]["assetId"] = aid
        doc = SceneDocument.model_validate(raw)
        status, row = self.write("POST", "/api/v1/scenarios", {"snapshot": to_snapshot(doc)})
        self.assertEqual(200, status, row)
        path = "/api/v1/scenarios/" + row["data"]["id"]
        original = http("GET", path)[1]["data"]
        # Exact original is removed, leaving the registered metadata untouched.
        original_file = Path(self.asset_temp.name) / "files" / (value["source"]["sha256"] + ".glb")
        content = original_file.read_bytes()
        original_file.unlink()
        try:
            digest = make_envelope(doc)["sha256"]
            for method, route, body in (("PUT", path, {"snapshot": to_snapshot(doc)}),
                                        ("POST", path + "/versions", {})):
                status, error = self.write(method, route, body, digest)
                self.assertEqual(410, status, error)
                self.assertEqual(original, http("GET", path)[1]["data"])
        finally:
            original_file.write_bytes(content)

    def test_static_asset_in_published_history_protects_retirement(self):
        aid = "signal-" + uuid.uuid4().hex
        self.register_asset(aid, kind="traffic-light")
        raw = document().model_dump(mode="json")
        raw["actors"].append({"id": "light", "name": "测试交通灯", "role": "static",
            "kind": "traffic-light", "assetId": aid, "assetVersion": 1,
            "blueprintId": "traffic.traffic_light", "pose": {"x": 3, "y": 4, "yawDeg": 0}, "speedMps": 0})
        doc = SceneDocument.model_validate(raw)
        status, created = self.write("POST", "/api/v1/scenarios", {"snapshot": to_snapshot(doc)})
        self.assertEqual(200, status, created)
        path = "/api/v1/scenarios/" + created["data"]["id"]
        digest = make_envelope(doc)["sha256"]
        doc.actors.pop()
        self.assertEqual(200, self.write("PUT", path, {"snapshot": to_snapshot(doc)}, digest)[0])
        status, body = self.write("DELETE", "/api/v1/resources/actor-assets/" + aid + "?expectedVersion=1", {})
        self.assertEqual(409, status, body)
        self.assertIn("历史", body["message"])


class DurableAssetRecordTests(unittest.TestCase):
    def test_fsync_failure_does_not_replace_last_confirmed_record(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonFileManagementStore(directory)
            before = {"id": "asset", "version": 1}
            store.save("resources", before)
            with patch("app.management_store.os.fsync", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    store.save("resources", {**before, "version": 2})
            self.assertEqual(before, store.load("resources", "asset"))
            self.assertEqual([], list(Path(directory).rglob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
