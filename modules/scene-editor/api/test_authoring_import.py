import hashlib
import json
import unittest
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from fastapi.testclient import TestClient

from app.authoring_import import validate_import_bundle
from app.export_contract import ExportError
from app.xosc_export import export_bundle
from test_xosc_export import payload, rehash


class AuthoringImportTests(unittest.TestCase):
    def test_read_only_http_contract_and_validation_route(self):
        from app.main import app
        bundle, _ = export_bundle(payload())
        client = TestClient(app)
        contract = client.get("/api/v1/scene-import/contract")
        self.assertEqual(contract.status_code, 200)
        self.assertEqual(contract.json()["contract"], "aw-hil.scene-import/1")
        response = client.post("/api/v1/scene-import/validate", content=bundle)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["engineVerified"])

    def test_export_bundle_is_admitted_without_engine_claim(self):
        bundle, _ = export_bundle(payload())
        result = validate_import_bundle(bundle)
        self.assertEqual(result["contract"], "aw-hil.scene-import/1")
        self.assertEqual(result["status"], "validated-offline")
        self.assertFalse(result["engineVerified"])
        self.assertEqual(result["scenarioVersionId"], "version-1")
        self.assertEqual(result["actors"][0]["blueprintId"], "vehicle.test")

    def test_custom_road_member_and_hash_are_checked(self):
        road = b"<OpenDRIVE><header revMajor=\"1\" revMinor=\"6\"/></OpenDRIVE>"
        value = payload()
        digest = hashlib.sha256(road).hexdigest()
        value["road"] = {"source": "opendrive", "fileSha256": digest,
                          "sourceFileId": digest, "path": "maps/road.xodr", "roadMu": .8}
        value["document"]["road"] = {key: item for key, item in value["road"].items() if key != "path"}; rehash(value)
        value["roadBytes"] = road.hex()
        bundle, _ = export_bundle(value)
        result = validate_import_bundle(bundle)
        self.assertEqual(result["roadPath"], "maps/road.xodr")
        self.assertEqual(result["roadSha256"], digest)

    def test_tampered_member_and_extra_member_are_rejected(self):
        bundle, _ = export_bundle(payload())
        with ZipFile(BytesIO(bundle)) as source:
            entries = {name: source.read(name) for name in source.namelist()}
        entries["scene.xosc"] += b" "
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_STORED) as archive:
            for name, raw in entries.items():
                archive.writestr(name, raw)
        with self.assertRaisesRegex(ExportError, "摘要"):
            validate_import_bundle(output.getvalue())
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_STORED) as archive:
            for name, raw in entries.items():
                archive.writestr(name, raw)
            archive.writestr("../escape", b"bad")
        with self.assertRaises(ExportError):
            validate_import_bundle(output.getvalue())

    def test_manifest_identity_and_asset_closure_cannot_be_rebound(self):
        bundle, _ = export_bundle(payload())
        with ZipFile(BytesIO(bundle)) as source:
            entries = {name: source.read(name) for name in source.namelist()}
        manifest = json.loads(entries["manifest.json"])
        manifest["scenarioId"] = "other-scenario"
        entries["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))).encode()
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_STORED) as archive:
            for name, raw in entries.items():
                archive.writestr(name, raw)
        with self.assertRaisesRegex(ExportError, "身份"):
            validate_import_bundle(output.getvalue())

    def test_compressed_or_duplicate_members_are_rejected(self):
        bundle, _ = export_bundle(payload())
        with ZipFile(BytesIO(bundle)) as source:
            entries = [(name, source.read(name)) for name in source.namelist()]
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            for name, raw in entries:
                archive.writestr(name, raw)
        with self.assertRaisesRegex(ExportError, "压缩方式"):
            validate_import_bundle(output.getvalue())


if __name__ == "__main__":
    unittest.main()

