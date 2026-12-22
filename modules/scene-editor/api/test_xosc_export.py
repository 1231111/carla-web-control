import hashlib
import json
import math
import unittest
from unittest.mock import patch
from unittest.mock import MagicMock
import io
import os
import sys
from zipfile import ZipFile
from io import BytesIO

from app.export_contract import ExportError
from app.offline_tool_runner import MAX_OUTPUT, run_esmini
from app.xosc_export import export_bundle, export_xosc
from app.xosc_validation import validate_xosc
from app.schemas import ActorAsset, READ_ONLY_PHYSICS
from app.export_contract import canonical_bytes, digest_bytes


def rehash(value):
    value["documentSha256"] = digest_bytes(canonical_bytes(value["document"]))
    for actor_id, row in value["assets"].items():
        config = ActorAsset.model_validate(row).model_dump(mode="json", exclude_none=True)
        value["assets"][actor_id] = config
        value["assetClosures"][actor_id]["assetSha256"] = digest_bytes(canonical_bytes(config))
    return value


def payload():
    from test_road_routes import XML
    road_bytes = XML.encode("utf-8")
    road_sha = digest_bytes(road_bytes)
    document = {
        "schemaVersion": "aw-hil.scene-document/1", "name": "导出测试",
        "road": {"source": "opendrive", "fileSha256": road_sha, "sourceFileId": road_sha, "roadMu": .8},
        "actors": [{"id": "ego", "role": "ego", "kind": "vehicle", "name": "主车",
                    "assetId": "car", "assetVersion": 1, "blueprintId": "vehicle.test",
                    "pose": {"x": 1., "y": 2., "z": 0., "yawDeg": 90.}, "speedMps": 2.,
                    "route": [{"x": 1., "y": 2., "z": 0.}, {"x": 8., "y": 2., "z": 0.}],
                    "behaviors": []}],
        "environment": {"weather": "clear", "clockTime": "12:00", "openScenario": {
            "source": "隔离契约夹具的工程设计，非标定值", "dateTime": "2026-12-22T12:00:00",
            "cloudState": "free", "sun": {"azimuthRad": 0., "elevationRad": .7, "intensity": 50000.},
            "fogVisualRangeM": 1000., "roadFrictionScaleFactor": 1.}},
        "durationS": 12., "provenance": {"source": "test"},
    }
    asset = {"schemaVersion": "aw-hil.actor-asset/1", "assetId": "car", "version": 1,
             "kind": "vehicle", "name": "导出契约测试车辆", "blueprintId": "vehicle.test",
             "dimensions": {"lengthM": 4.5, "widthM": 1.8, "heightM": 1.5},
             "collision": {"shape": "box", "dimensions": {"lengthM": 4.5, "widthM": 1.8, "heightM": 1.5},
                           "center": {"x": 0., "y": 0., "z": .75}},
             "physics": [{"key": key, "effect": "unavailable", "source": "隔离测试", "reason": "未接入",
                          "unit": "未接入"} for key in sorted(READ_ONLY_PHYSICS)],
             "license": {"name": "测试夹具，不是交付模型", "reference": "test_xosc_export.py"},
             "source": {"fileName": "fixture.glb", "sha256": "2" * 64, "origin": "隔离契约夹具"},
             "openScenario": {"source": "测试工程设计，非实车参数",
             "performance": {"maxSpeedMps": 60, "maxAccelerationMps2": 3, "maxDecelerationMps2": 8},
             "frontAxle": {"maxSteering": .5, "wheelDiameter": .7, "trackWidth": 1.6, "positionX": 1.4, "positionZ": .3},
             "rearAxle": {"maxSteering": 0, "wheelDiameter": .7, "trackWidth": 1.6, "positionX": -1.4, "positionZ": .3}}}
    frame = {"schemaVersion": "aw-hil.actor-frame/1", "glbSha256": "2" * 64,
             "unit": "m", "handedness": "right", "engineVerified": False,
             "glb": {"forward": [1.,0.,0.], "left": [0.,1.,0.], "up": [0.,0.,1.], "origin": [0.,0.,0.]},
             "collision": {"forward": [1.,0.,0.], "left": [0.,1.,0.], "up": [0.,0.,1.], "origin": [0.,0.,0.]},
             "source": {"method": "manual-review", "reference": "隔离测试坐标，不是实物审核证据"}}
    return rehash({"scenarioId": "scenario-1", "scenarioVersionId": "version-1", "document": document,
            "assets": {"ego": asset}, "road": document["road"], "authoritative": True,
            "sourceSnapshotSha256": "3" * 64, "roadBytes": road_bytes.hex(),
            "assetClosures": {"ego": {"assetSha256": "0" * 64, "sourceSha256": "2" * 64, "frameDeclaration": frame}}})


class ExportTests(unittest.TestCase):
    def test_full_document_is_exported_and_degrees_convert_once(self):
        raw, manifest = export_xosc(payload())
        result = validate_xosc(raw)
        self.assertTrue(result["structuralPassed"], result)
        self.assertTrue(result["xsdPassed"], result)
        self.assertAlmostEqual(float(raw.decode().split(' h="')[1].split('"')[0]), math.pi / 2, places=6)
        self.assertEqual(manifest["scenarioVersionId"], "version-1")
        self.assertIn("AssignRouteAction", raw.decode())
        self.assertIn("AbsoluteTargetSpeed", raw.decode())

    def test_bundle_contains_only_durable_members_and_hashes(self):
        raw, manifest = export_bundle(payload())
        with ZipFile(BytesIO(raw)) as archive:
            self.assertEqual(sorted(archive.namelist()), ["manifest.json", "road.xodr", "scene.xosc"])
            saved = json.loads(archive.read("manifest.json"))
            self.assertEqual(saved["members"]["scene.xosc"], manifest["members"]["scene.xosc"])

    def test_missing_catalog_data_never_gets_fixed_vehicle_defaults(self):
        value = payload(); del value["assets"]["ego"]["openScenario"]; rehash(value)
        with self.assertRaisesRegex(ExportError, "性能与前后轴目录"):
            export_xosc(value)

    def test_unsupported_behavior_and_missing_clock_are_rejected(self):
        value = payload(); value["document"]["actors"][0]["behaviors"] = [{"action": "cross", "trigger": {"type": "time", "value": 1, "comparison": "at-least"}}]
        value["documentSha256"] = hashlib.sha256(json.dumps(value["document"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self.assertRaises(ExportError) as rejected:
            export_xosc(value)
        self.assertEqual(rejected.exception.code, "unsupported_behavior")
        value = payload(); del value["document"]["environment"]["openScenario"]
        value["documentSha256"] = hashlib.sha256(json.dumps(value["document"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self.assertRaisesRegex(ExportError, "标准日期"):
            export_xosc(value)

    def test_hash_and_path_guards_reject_tampering(self):
        value = payload(); value["documentSha256"] = "0" * 64
        with self.assertRaisesRegex(ExportError, "摘要"):
            export_xosc(value)
        value = payload(); value["road"]["path"] = "../escape.xodr"
        with self.assertRaises(ExportError):
            export_xosc(value)

    def test_esmini_unconfigured_is_explicit_and_not_pass(self):
        raw, _ = export_xosc(payload())
        with patch.dict("os.environ", {"ESMINI_BIN": ""}, clear=False):
            result = run_esmini(raw)
        self.assertEqual(result["status"], "not-configured")
        self.assertIsNone(result["passed"])

    def test_esmini_stages_custom_road_at_logic_path(self):
        value = payload(); road = b"<OpenDRIVE/>"
        value["road"] = {"source": "opendrive", "fileSha256": hashlib.sha256(road).hexdigest(),
                          "sourceFileId": hashlib.sha256(road).hexdigest(), "path": "maps/road.xodr", "roadMu": .8}
        value["document"]["road"] = {key: item for key, item in value["road"].items() if key != "path"}; rehash(value)
        value["roadBytes"] = road.hex()
        raw, _ = export_xosc(value)
        process = MagicMock(); process.stdout = io.BytesIO(); process.stderr = io.BytesIO()
        process.poll.side_effect = [None, 0]; process.returncode = 0
        def start(args, **kwargs):
            self.assertEqual((Path(kwargs["cwd"]) / "maps/road.xodr").read_bytes(), road)
            return process
        from pathlib import Path
        with patch.dict(os.environ, {"ESMINI_BIN": sys.executable}, clear=False), patch("app.offline_tool_runner.subprocess.Popen", side_effect=start):
            self.assertTrue(run_esmini(raw, road)["passed"])

    def test_esmini_output_limit_is_a_failure(self):
        raw, _ = export_xosc(payload())
        process = MagicMock(); process.stdout = io.BytesIO(b"x" * (MAX_OUTPUT + 1)); process.stderr = io.BytesIO()
        process.poll.side_effect = [None, 0]; process.returncode = 0
        with patch.dict(os.environ, {"ESMINI_BIN": sys.executable}, clear=False), patch("app.offline_tool_runner.subprocess.Popen", return_value=process):
            result = run_esmini(raw)
        self.assertEqual(result["status"], "output-limit")
        self.assertFalse(result["passed"])

    def test_xml_guard_rejects_dtd_and_unknown_element(self):
        self.assertFalse(validate_xosc(b'<!DOCTYPE x [<!ENTITY x "x">]><OpenSCENARIO/>')["structuralPassed"])
        raw, _ = export_xosc(payload())
        self.assertFalse(validate_xosc(raw.replace(b"<Entities>", b"<Entities><Unknown/>", 1))["structuralPassed"])


if __name__ == "__main__":
    unittest.main()
