"""Temporary authoritative stores and explicit protocol fixtures; no engine calls."""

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
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from app.actor_asset_files import ActorAssetFileStore
from app.actor_asset_bundles import ActorAssetBundleStore
from app.actor_assets import ActorAssetRegistry, asset_resource_id
from app.actor_asset_reviews import digest as review_digest
from app.authoring_document_v1 import to_snapshot
from app.authoring_document_v1 import canonical_sha256
from app.authoring_schema_v1 import SceneDocument
from app.authoring_execution import (freeze_authoring_plan, verify_frozen_plan, verify_plan,
                                     load_road, plan_hash, canonical)
from app.standard_scene_files import StandardSceneFiles
from modules.platform.modules.resource_library.tests.test_actor_assets import asset, glb
from modules.platform.modules.resource_library.tests.test_actor_asset_bundles import candidate, sha as bundle_sha


ROAD = b'''<OpenDRIVE><header revMajor="1" revMinor="6" name="isolated-authoring"/><road name="main" id="1" junction="-1" length="80" rule="RHT"><planView><geometry s="0" x="0" y="0" hdg="0" length="80"><line/></geometry></planView><lanes><laneSection s="0"><left><lane id="1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/><material sOffset="0" friction="0.4"/></lane></left><center><lane id="0" type="none"/></center><right><lane id="-1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/><material sOffset="0" friction="0.4"/></lane></right></laneSection></lanes></road></OpenDRIVE>'''


class AuthoringFixture:
    def __init__(self, directory, *, dynamics_params=None):
        self.root = Path(directory)
        self.files = ActorAssetFileStore(self.root / "assets")
        self.sources = StandardSceneFiles(self.root / "sources")
        self.sources.save("fixture.xodr", ROAD)
        self.raw = glb()
        self.source_sha = sha256(self.raw).hexdigest()
        config = {"model": "tesla-model3", "nativePhysics": {"schemaVersion": "aw-hil.native-dynamics/2",
            "blueprintId": "vehicle.tesla.model3", "targetCarlaVersion": "1.0", "source": "隔离协议夹具，非实车标定",
            "params": deepcopy(dynamics_params) if dynamics_params is not None else {"massKg": 1800}}}
        self.resources = {"dyn-fixture": {"id": "dyn-fixture", "version": 1, "type": "vehicle", "status": "active",
            "name": "隔离动力学档案", "config": config, "history": [],
            "capabilities": {"nativePhysics": {"sha256": plan_hash(config)}}}}
        self.bundles = ActorAssetBundleStore(self.root / 'bundles')
        value = asset(self.source_sha)
        value["blueprintId"] = "vehicle.tesla.model3"
        value["dynamicsProfile"] = {"resourceId": "dyn-fixture", "resourceVersion": 1, "resourceType": "vehicle"}
        frame = {"schemaVersion": "aw-hil.asset-frame/1", "unit": "m", "handedness": "right",
            "originPolicy": "asset-origin", "collisionSpace": "blender", "reviewedSourceSha256": "a" * 64,
            "directionEvidenceSha256": "d" * 64,
            "glb": {"forward": [0, 0, 1], "left": [1, 0, 0], "up": [0, 1, 0], "origin": [0, 0, 0]},
            "blender": {"forward": [0, -1, 0], "left": [1, 0, 0], "up": [0, 0, 1], "origin": [0, 0, 0]},
            "fbxExport": {"globalSettings": {"UpAxis": 2, "UnitScaleFactor": 100}}}
        package, _, _ = candidate(raw=self.raw, frame=frame)
        self.bundle_sha = bundle_sha(package)
        self.bundles.write(package, self.bundle_sha)
        self.registry = ActorAssetRegistry(self.resources, lambda *_: None, lambda *_: [], self.files, self.bundles)
        self.registry.create(value, self.raw, bundle_sha=self.bundle_sha, recorder="fixture-reviewer")
        self.engine_binding = {"sourceSha256": self.source_sha, "blueprintId": value["blueprintId"],
            "targetCarlaVersion": "1.0", "reviewState": "approved", "evidenceSha256": "e" * 64}
        # Server-owned fixture metadata is injected directly; the public asset
        # creation API deliberately does not accept this approval field.
        self.asset_record["engineAssetBinding"] = deepcopy(self.engine_binding)
        # Explicit isolated human-review protocol fixture. This triangle and
        # synthetic native binding are never evidence of real model approval.
        self.registry.review_quality(value['assetId'], 1, {
            'expectedLatestVersion': 1,
            'expectedContextSha256': self.registry.public(self.registry.get(value['assetId']))['qualityContextSha256'],
            'decision': 'approved',
            'checks': {key: 'passed' for key in ('parts', 'rig', 'collision', 'pbr', 'frame', 'license')},
            'reference': '隔离协议夹具：显式人工审核替身；不是真实Blender、CARLA或生产审核证据',
        }, 'fixture-reviewer')
        # This is an explicit isolated contract fixture, never CARLA evidence.
        quality=self.registry.get(value['assetId'],1)['qualityReview']
        build={'schemaVersion':'aw-hil.carla-content-build/1',
            'assetRef':{'assetId':value['assetId'],'version':1,'sourceSha256':self.source_sha,
                        'packageSha256':self.bundle_sha},
            'pack':{'name':'FixturePack','version':'1.0.0','manifestSha256':'a'*64,
                    'archiveSha256':'b'*64,'baseRelease':'carla-1.0-Windows',
                    'targetCarlaVersion':'1.0','targetPlatform':'Win64',
                    'blueprintIds':[value['blueprintId']]}}
        proof={'schemaVersion':'aw-hil.carla-native-qualification/1','assetRef':deepcopy(build['assetRef']),
            'packSha256':'b'*64,'blueprintIds':[value['blueprintId']], 'passed':True,
            'steps':['version','mount','blueprints','spawn','control','readback','cleanup'],
            'mountReceiptSha256':'c'*64,'qualificationReceiptSha256':'d'*64,
            'qualificationEvidenceSha256':'e'*64,
            'nativeChecks':{key:True for key in ('nativeBlueprint','nativePlacement','nativeBounds',
                'nativeVehiclePhysics','propulsion','steering','braking')}}
        proof['evidenceSha256']=review_digest(proof)
        proof.update(engineVerified=True, productionAccepted=False)
        content={'build':build,'buildEvidenceSha256':review_digest(build),'native':proof,
                 'engineVerified':True,'productionAccepted':False}
        self.engine_binding['evidenceSha256']=proof['evidenceSha256']
        self.asset_record['engineAssetBinding']=deepcopy(self.engine_binding)
        self.asset_record['carlaContent']=content
        road_sha = sha256(ROAD).hexdigest()
        self.document = {"schemaVersion": "aw-hil.scene-document/1", "name": "隔离正式制作计划",
            "road": {"source": "opendrive", "sourceFileId": road_sha, "fileSha256": road_sha, "roadMu": .4},
            "actors": [{"id": "ego", "role": "ego", "kind": "vehicle", "name": "协议主车",
                "assetId": value["assetId"], "assetVersion": 1, "blueprintId": value["blueprintId"],
                "dynamicsProfile": deepcopy(value["dynamicsProfile"]), "pose": {"x": 1, "y": 2, "z": 0, "yawDeg": 90},
                "speedMps": 0, "route": [], "behaviors": []}],
            "environment": {"weather": "clear", "nativeWeather": {"source": "仅隔离协议夹具，不是真实环境",
                "targetCarlaVersion": "1.0", "parameters": {"precipitation": 0, "fog_density": 0,
                    "sun_altitude_angle": 45, "sun_azimuth_angle": 0, "wetness": 0, "cloudiness": 0, "wind_intensity": 0}}},
            "durationS": 2, "provenance": {"source": "隔离软件测试，非真实执行证据"}}
        self.freeze_scene()

    @property
    def asset_record(self):
        return self.resources[asset_resource_id("test-car")]

    def freeze_scene(self):
        snapshot = to_snapshot(SceneDocument.model_validate(self.document), "authoring-fixture")
        self.scene = {"scenarioId": "authoring-fixture", "versionId": "authoring-version-1", "version": "v1",
                      "snapshot": snapshot, "snapshotHash": plan_hash(snapshot)}

    def freeze(self):
        return freeze_authoring_plan(self.scene, self.registry, self.sources, self.resources)


class AuthoringFreezeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.fixture = AuthoringFixture(temp.name)

    def test_complete_authority_is_frozen_without_inline_bytes_or_engine_claim(self):
        fixture = self.fixture
        plan = fixture.freeze()
        self.assertEqual(plan, verify_plan(plan))
        self.assertEqual(plan["document"], fixture.scene["snapshot"]["metadata"]["authoringDocument"]["document"])
        self.assertEqual(plan["road"]["bytes"], len(ROAD))
        self.assertEqual(ROAD, load_road(plan, fixture.sources))
        self.assertNotIn("roadBytes", plan)
        self.assertNotIn("sha256", plan)
        self.assertFalse(plan["productionAccepted"])
        self.assertEqual(plan_hash(plan), sha256(canonical(plan)).hexdigest())
        self.assertEqual(plan["assets"][0]["engineAssetBinding"], fixture.engine_binding)
        self.assertEqual(plan["dynamics"][0]["configSha256"], plan_hash(plan["dynamics"][0]["config"]))

    def test_unscripted_plan_stays_v1_without_script_digest(self):
        plan = self.fixture.freeze()
        self.assertEqual("aw-hil.authoring-plan/1", plan["schemaVersion"])
        self.assertNotIn("scriptSha256", plan)
        self.assertEqual(plan, verify_plan(plan))

    def test_supported_overtaking_script_is_frozen_as_v2_with_script_digest(self):
        fixture = self.fixture
        document = deepcopy(fixture.document)
        source_sha = fixture.source_sha
        document["actors"][0].update(assetDigest=source_sha, evaluationRefs=["overtake"])
        document["actors"].append({
            "id": "target", "role": "traffic", "kind": "vehicle", "name": "参照车辆",
            "assetId": document["actors"][0]["assetId"], "assetVersion": 1,
            "assetDigest": source_sha, "evaluationRefs": ["overtake"],
            "blueprintId": document["actors"][0]["blueprintId"],
            "dynamicsProfile": deepcopy(document["actors"][0]["dynamicsProfile"]),
            "pose": {"x": 20, "y": 2, "z": 0, "yawDeg": 90}, "speedMps": 8,
            "route": [{"x": 20, "y": 2, "z": 0}, {"x": 80, "y": 2, "z": 0}], "behaviors": [],
        })
        document["script"] = {
            "schemaVersion": "aw-hil.scene-script/1", "template": "overtaking",
            "stopLines": [],
            "events": [{"id": "target-speed", "name": "参照车辆保持速度", "actorId": "target",
                "trigger": {"type": "time", "value": 0, "comparison": "at-least"},
                "action": {"type": "set-speed", "speedMps": 8, "accelerationMps2": 1},
                "durationS": 1}],
            "evaluations": [{"id": "overtake", "metric": "overtaking-time", "actorId": "ego",
                "targetId": "target", "comparison": "at-most", "threshold": 20, "required": True,
                "overtaking": {"triggerDistanceM": 25, "earliestLaneChangeS": 2,
                    "targetLane": {"roadId": "1", "laneId": -1}, "maxAccelerationMps2": 3,
                    "completionGapM": 5}}],
        }
        fixture.document = document
        fixture.freeze_scene()

        plan = fixture.freeze()
        self.assertEqual("aw-hil.authoring-plan/2", plan["schemaVersion"])
        self.assertEqual(canonical_sha256(plan["document"]), plan["documentSha256"])
        self.assertEqual(canonical_sha256(plan["document"]["script"]), plan["scriptSha256"])
        self.assertEqual(plan, verify_plan(plan))
        self.assertEqual(plan, verify_frozen_plan(fixture.scene, plan, fixture.registry, fixture.sources, fixture.resources))

    def test_supported_v2_plan_digest_cannot_drift_without_script_version_update(self):
        fixture = self.fixture
        document = deepcopy(fixture.document)
        source_sha = fixture.source_sha
        document["actors"][0].update(assetDigest=source_sha, evaluationRefs=["overtake"])
        document["actors"].append({
            "id": "target", "role": "traffic", "kind": "vehicle", "name": "参照车辆",
            "assetId": document["actors"][0]["assetId"], "assetVersion": 1,
            "assetDigest": source_sha, "evaluationRefs": ["overtake"],
            "blueprintId": document["actors"][0]["blueprintId"],
            "dynamicsProfile": deepcopy(document["actors"][0]["dynamicsProfile"]),
            "pose": {"x": 20, "y": 2, "z": 0, "yawDeg": 90}, "speedMps": 8,
            "route": [{"x": 20, "y": 2, "z": 0}, {"x": 80, "y": 2, "z": 0}], "behaviors": [],
        })
        document["script"] = {
            "schemaVersion": "aw-hil.scene-script/1", "template": "overtaking",
            "stopLines": [], "events": [],
            "evaluations": [{"id": "overtake", "metric": "overtaking-time", "actorId": "ego",
                "targetId": "target", "comparison": "at-most", "threshold": 20, "required": True,
                "overtaking": {"triggerDistanceM": 25, "earliestLaneChangeS": 2,
                    "targetLane": {"roadId": "1", "laneId": -1}, "maxAccelerationMps2": 3,
                    "completionGapM": 5}}],
        }
        fixture.document = document
        fixture.freeze_scene()
        plan = fixture.freeze()
        plan["document"]["script"]["evaluations"][0]["threshold"] = 21
        plan["documentSha256"] = canonical_sha256(plan["document"])
        with self.assertRaisesRegex(ValueError, "scriptSha256"):
            verify_plan(plan)

    def test_missing_server_approval_cannot_be_supplied_by_blueprint_or_client_config(self):
        fixture = self.fixture
        del fixture.asset_record["engineAssetBinding"]
        del fixture.asset_record["carlaContent"]
        with self.assertRaisesRegex(ValueError, "engine_asset_binding_missing"):
            fixture.freeze()
        fixture.asset_record["config"]["engineAssetBinding"] = fixture.engine_binding
        with self.assertRaises(Exception):
            fixture.freeze()

    def test_marking_is_rejected_with_explicit_runtime_gap_before_asset_resolution(self):
        fixture=self.fixture
        marking={"id":"crosswalk","name":"仅合同测试标线","role":"static","kind":"road-marking",
            "assetId":"not-substituted-marking","assetVersion":1,"blueprintId":None,
            "pose":{"x":4,"y":2,"z":0,"yawDeg":0},"speedMps":0,"route":[],"behaviors":[]}
        fixture.document["actors"].append(marking)
        fixture.freeze_scene()
        with self.assertRaisesRegex(ValueError,"road_marking_runtime_not_integrated"):
            fixture.freeze()

    def test_wrong_server_source_or_blueprint_is_rejected(self):
        for field, bad in (("sourceSha256", "0" * 64), ("blueprintId", "vehicle.nissan.patrol"), ("reviewState", "pending")):
            with self.subTest(field=field):
                self.fixture.asset_record["engineAssetBinding"] = {**self.fixture.engine_binding, field: bad}
                with self.assertRaisesRegex(ValueError, "engine_asset_binding_invalid"):
                    self.fixture.freeze()

    def test_snapshot_projection_or_document_hash_tampering_is_rejected(self):
        fixture = self.fixture
        fixture.scene["snapshot"]["egoVehicle"]["pose"]["yaw"] = 1
        fixture.scene["snapshotHash"] = plan_hash(fixture.scene["snapshot"])
        with self.assertRaisesRegex(ValueError, "不一致"):
            fixture.freeze()

    def test_newer_asset_version_does_not_replace_frozen_history(self):
        fixture = self.fixture
        plan = fixture.freeze()
        value = deepcopy(fixture.asset_record["config"])
        value.update(version=2, name="测试车辆新版本")
        previous_binding = deepcopy(fixture.asset_record["engineAssetBinding"])
        fixture.registry.update("test-car", value, 1)
        self.assertEqual(previous_binding, fixture.asset_record["history"][0]["engineAssetBinding"])
        self.assertNotIn('qualityReview', fixture.asset_record)
        self.assertNotIn('engineAssetBinding', fixture.asset_record)
        fixture.asset_record["engineAssetBinding"] = {**previous_binding, "evidenceSha256": "f" * 64}
        self.assertEqual(plan, verify_frozen_plan(fixture.scene, plan, fixture.registry, fixture.sources, fixture.resources))
        self.assertEqual(1, plan["assets"][0]["version"])

    def test_frozen_history_corruption_or_missing_original_blocks_initialization(self):
        fixture = self.fixture
        plan = fixture.freeze()
        fixture.files.path(fixture.source_sha).unlink()
        with self.assertRaises(Exception):
            verify_frozen_plan(fixture.scene, plan, fixture.registry, fixture.sources, fixture.resources)

    def test_dynamics_hash_drift_is_rejected(self):
        fixture = self.fixture
        fixture.resources["dyn-fixture"]["config"]["nativePhysics"]["params"]["massKg"] = 1900
        with self.assertRaises(Exception):
            fixture.freeze()

    def test_missing_native_weather_or_per_vehicle_dynamics_is_blocked(self):
        fixture = self.fixture
        del fixture.document["environment"]["nativeWeather"]
        fixture.freeze_scene()
        with self.assertRaisesRegex(ValueError, "native_weather_missing"):
            fixture.freeze()

    def test_extra_plan_actor_or_asset_cannot_escape_closed_contract(self):
        plan = self.fixture.freeze()
        plan["actorBindings"][0]["assetVersion"] = 2
        with self.assertRaises(ValueError):
            verify_plan(plan)
