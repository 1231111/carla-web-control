"""Exact asset-to-dynamics binding, pinning and reference protection."""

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
from pathlib import Path
import tempfile
import unittest
import json
from unittest.mock import patch

from app.actor_asset_files import ActorAssetFileStore
from app.actor_assets import (ActorAssetRegistry, AssetError, asset_resource_id,
                              referenced_dynamics_versions)
from app.authoring_document_v1 import make_envelope, read_document, to_snapshot
from app.authoring_schema_v1 import SceneDocument
from app.dynamics_contract import validate_profile
from app.execution_preflight import content_hash
from modules.platform.modules.resource_library.tests.test_actor_assets import asset, glb


def config(mass=1850):
    return {"model": "tesla-model3", "nativePhysics": {
        "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": "vehicle.tesla.model3",
        "targetCarlaVersion": "1.0", "source": "fixture reference", "params": {"massKg": mass}}}


def resource(version=1, value=None):
    value = value or config()
    return {"id": "dyn-1", "version": version, "type": "vehicle", "name": "动力学档案",
            "status": "active", "config": value, "history": [],
            "capabilities": {"nativePhysics": {"sha256": content_hash(value)}}}


REF = {"resourceId": "dyn-1", "resourceVersion": 1, "resourceType": "vehicle"}


class VehicleActorDynamicsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.files = ActorAssetFileStore(Path(self.temp.name))
        raw = glb(); self.digest = hashlib.sha256(raw).hexdigest()
        self.files.write(raw, self.digest)
        self.resources = {"dyn-1": resource()}
        self.registry = ActorAssetRegistry(self.resources, lambda *args: None, lambda _: [], self.files)
        self.vehicle = asset(self.digest)
        self.vehicle.update(blueprintId="vehicle.tesla.model3", dynamicsProfile=deepcopy(REF))

    def document(self, reference=REF):
        actor = {"id": "ego", "name": "主车", "role": "ego", "kind": "vehicle",
                 "assetId": self.vehicle["assetId"], "assetVersion": 1, "blueprintId": self.vehicle["blueprintId"],
                 "pose": {"x": 0, "y": 0, "yawDeg": 0}, "speedMps": 0}
        if reference is not None:
            actor["dynamicsProfile"] = deepcopy(reference)
        return SceneDocument.model_validate({"schemaVersion": "aw-hil.scene-document/1", "name": "车辆制作测试",
                "road": {"source": "carla-map", "mapName": "Town03", "roadMu": .8}, "actors": [actor],
                "durationS": 30, "environment": {"weather": "clear"}, "provenance": {"source": "fixture"}})

    def test_asset_pins_profile_hash_and_scene_roundtrips_exact_reference(self):
        created = self.registry.create(self.vehicle)
        self.assertEqual(content_hash(config()), created["dynamicsProfileSha256"])
        snapshot = to_snapshot(self.document())
        self.registry.validate_scene(snapshot)
        restored = read_document(snapshot)
        self.assertEqual(REF, restored.actors[0].dynamicsProfile.model_dump())
        self.assertEqual(snapshot["metadata"]["authoringDocument"], make_envelope(restored))
        self.assertNotIn("dynamicsProfileSha256", self.registry.public(self.registry.get(self.vehicle["assetId"])))

    def test_missing_version_wrong_kind_and_blueprint_fail_before_asset_write(self):
        broken = []
        missing = deepcopy(self.vehicle); missing["dynamicsProfile"]["resourceVersion"] = 3; broken.append(missing)
        wrong_blueprint = deepcopy(self.vehicle); wrong_blueprint["blueprintId"] = "vehicle.nissan.patrol"; broken.append(wrong_blueprint)
        for value in broken:
            with self.assertRaises(AssetError): self.registry.create(value)
        self.assertNotIn(asset_resource_id(self.vehicle["assetId"]), self.resources)
        self.resources["dyn-1"]["type"] = "sensor"
        with self.assertRaises(AssetError): self.registry.create(self.vehicle)

    def test_default_reference_cannot_be_missing_overridden_or_added_by_instance(self):
        self.registry.create(self.vehicle)
        for reference in (None, {**REF, "resourceVersion": 2}):
            with self.assertRaisesRegex(AssetError, "默认档案"):
                self.registry.validate_scene(to_snapshot(self.document(reference)))
        del self.resources[asset_resource_id(self.vehicle["assetId"])]
        legacy = deepcopy(self.vehicle); del legacy["dynamicsProfile"]
        self.registry.create(legacy)
        self.registry.validate_scene(to_snapshot(self.document(None)))
        with self.assertRaisesRegex(AssetError, "默认档案"):
            self.registry.validate_scene(to_snapshot(self.document()))

    def test_same_version_tampering_or_hash_damage_is_rejected_on_asset_and_scene_reads(self):
        self.registry.create(self.vehicle)
        self.resources["dyn-1"]["config"] = config(2000)
        self.resources["dyn-1"]["capabilities"]["nativePhysics"]["sha256"] = content_hash(config(2000))
        for read in (lambda: self.registry.get(self.vehicle["assetId"]),
                     lambda: self.registry.validate_scene(to_snapshot(self.document()))):
            with self.assertRaisesRegex(AssetError, "摘要不一致"): read()

    def test_new_profile_version_does_not_change_old_asset_and_history_remains_pinned(self):
        self.registry.create(self.vehicle)
        old = self.resources["dyn-1"]
        newer = resource(2, config(1950)); newer["history"] = [{"version": 1, "config": old["config"]}]
        self.resources["dyn-1"] = newer
        self.registry.validate_scene(to_snapshot(self.document()))
        second = deepcopy(self.vehicle); second["version"] = 2
        second["dynamicsProfile"]["resourceVersion"] = 2
        updated = self.registry.update(self.vehicle["assetId"], second, 1)
        self.assertEqual(content_hash(config()), updated["history"][0]["dynamicsProfileSha256"])
        self.assertEqual(content_hash(config(1950)), updated["dynamicsProfileSha256"])
        self.registry.validate_scene(to_snapshot(self.document()))
        self.resources["dyn-1"]["history"][0]["config"] = config(2100)
        with self.assertRaises(AssetError): self.registry.get(self.vehicle["assetId"], 1)

    def test_removed_or_retired_profile_is_rejected_without_substituting_current(self):
        self.registry.create(self.vehicle)
        self.resources["dyn-1"]["status"] = "retired"
        with self.assertRaises(AssetError): self.registry.get(self.vehicle["assetId"])
        del self.resources["dyn-1"]
        with self.assertRaises(AssetError): self.registry.validate_scene(to_snapshot(self.document()))

    def test_resource_references_include_asset_history_current_scene_and_scene_versions(self):
        self.registry.create(self.vehicle)
        current = {"id": "scene-1", "name": "当前场景", "snapshot": to_snapshot(self.document())}
        old = {"id": "scene-v1", "snapshot": current["snapshot"]}
        refs = referenced_dynamics_versions(self.resources, {"scene-1": current}, {"scene-1": [old]}, "dyn-1")
        self.assertEqual({"actor-asset", "scenario", "scenario-version"}, {row["type"] for row in refs})
        self.assertTrue(all(row["resourceVersion"] == 1 for row in refs))

    def test_existing_profile_validator_still_rejects_fake_writable_suspension_and_unknown_inertia(self):
        for field in ("springRate", "inertiaTensorKgM2"):
            candidate = config(); candidate["nativePhysics"]["params"][field] = 100
            with self.assertRaises(ValueError): validate_profile(candidate)

    def test_legacy_metadata_only_reads_do_not_gain_asset_or_file_dependencies(self):
        snapshot = to_snapshot(self.document(None))
        self.registry.validate_scene(snapshot, verify_files=False)  # No registry row: old metadata remains readable.
        with self.assertRaises(AssetError): self.registry.validate_scene(snapshot)
        self.registry.create(self.vehicle)
        with self.assertRaisesRegex(AssetError, "默认档案"):
            self.registry.validate_scene(snapshot, verify_files=False)  # A new bound asset cannot lose its reference.


class PlatformVehicleDynamicsHooksTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app import main
        self.main = main
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        files = ActorAssetFileStore(Path(self.temp.name))
        raw = glb(); digest = hashlib.sha256(raw).hexdigest(); files.write(raw, digest)
        self.resources = {"dyn-1": resource()}
        self.registry = ActorAssetRegistry(self.resources, lambda *args: None, lambda _: [], files)
        self.vehicle = asset(digest); self.vehicle.update(blueprintId="vehicle.tesla.model3", dynamicsProfile=REF)
        self.registry.create(self.vehicle)
        actor = {"id": "ego", "name": "主车", "role": "ego", "kind": "vehicle",
                 "assetId": self.vehicle["assetId"], "assetVersion": 1, "blueprintId": self.vehicle["blueprintId"],
                 "dynamicsProfile": REF, "pose": {"x": 0, "y": 0, "yawDeg": 0}, "speedMps": 0}
        document = SceneDocument.model_validate({"schemaVersion": "aw-hil.scene-document/1", "name": "读回集成测试",
                "road": {"source": "carla-map", "mapName": "Town03", "roadMu": .8}, "actors": [actor],
                "durationS": 30, "environment": {"weather": "clear"}, "provenance": {"source": "fixture"}})
        snapshot = to_snapshot(document, "scene-1")
        self.scenes = {"scene-1": {"id": "scene-1", "name": "场景", "snapshot": snapshot}}
        self.versions = {"scene-1": [{"id": "version-1", "scenarioId": "scene-1", "snapshot": deepcopy(snapshot)}]}
        patches = [patch.object(main, "resources", self.resources), patch.object(main, "scenarios", self.scenes),
                   patch.object(main, "scenario_versions", self.versions),
                   patch.object(main, "test_plans", {}), patch.object(main, "test_tasks", {}),
                   patch.object(main, "_actor_asset_registry", self.registry),
                   patch.object(main, "_require_perm", return_value={"id": "fixture"}),
                   patch.object(main, "_mgmt_persist"), patch.object(main, "_audit")]
        for item in patches:
            item.start(); self.addCleanup(item.stop)

    async def test_profile_delete_is_blocked_by_asset_or_scene_references(self):
        result = await self.main.delete_resource(None, "dyn-1")
        self.assertEqual(400, result.status_code)
        self.assertIn("referenced", json.loads(result.body)["message"])
        self.assertIn("dyn-1", self.resources)

    async def test_update_cannot_evict_profile_version_pinned_in_asset_history(self):
        from app.models import ResourceUpdate
        current = resource(2, config(1950))
        current.update(updatedAt="fixture", history=[{"version": 1, "config": config(), "updatedAt": "fixture"}])
        self.resources["dyn-1"] = current
        before = deepcopy(current)
        with patch.object(self.main, "RESOURCE_HISTORY_LIMIT", 1):
            result = await self.main.update_resource(None, "dyn-1", ResourceUpdate(
                name=current["name"], config=config(2000), expectedVersion=2))
        self.assertEqual(409, result.status_code)
        self.assertIn("淘汰", json.loads(result.body)["message"])
        self.assertEqual(before, self.resources["dyn-1"])

    async def test_current_scene_and_published_version_read_reject_tampered_profile(self):
        from fastapi import HTTPException
        self.assertEqual("scene-1", (await self.main.get_scenario("scene-1"))["data"]["id"])
        self.resources["dyn-1"]["config"] = config(2300)
        self.resources["dyn-1"]["capabilities"]["nativePhysics"]["sha256"] = content_hash(config(2300))
        for method in (lambda: self.main.get_scenario("scene-1"),
                       lambda: self.main.get_scenario_version("scene-1", "version-1")):
            with self.assertRaises(HTTPException) as raised:
                await method()
            self.assertEqual(409, raised.exception.status_code)
