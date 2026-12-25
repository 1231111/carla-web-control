"""Package boundaries, integrity checks, and rollback without live services."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("editor", root / "tools/editor.py")
editor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editor)


class EditorToolTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name).resolve()
        self.module = self.temp / "editor"
        # Use the pinned vendor and lock, with tiny fixtures for the assets.
        for name in set(editor.COMMON + editor.SOURCE + editor.RUNTIME + (
            "web/dist/assets/index.css", "web/dist/assets/index.js", "web/public/models/suv/LICENSE",
            "web/dist/models/suv/LICENSE", "web/node_modules/hidden.js", "web/dist-isolated/index.html",
            "web/.env", "api/.env", "api/app/__pycache__/hidden.pyc", "api/app/credentials.key",
            "tools/roadgen/node_modules/foreign/example.py", "tools/roadgen/local.json",
            "tools/roadgen/wheel/untrusted.whl", "tools/roadgen/unknown.py",
            "tools/local-admin.py", "tools/blender/unknown.py", "tools/blender/blender.exe",
            "tools/blender/download.zip", "tools/blender/node_modules/foreign/example.py",
            ".local-tools.json", "tools/.local-tools.json", "api/app/.local-tools.json",
            "api/app/vehicle_dynamics_routes.py", "api/app/tool_routes.py", "api/app/tool_configuration.py",
            "api/app/blender_routes.py", "api/app/schemas.py", "api/app/documents.py",
            "web/src/VehicleActorDialog.vue", "web/src/VehicleDynamicsEditor.vue", "web/src/vehicleDynamics.ts",
            "web/src/ToolStudio.vue", "web/src/BlenderAssetDialog.vue", "web/src/toolIntegration.ts",
            "web/dist/assets/VehicleActorDialog.js", "web/dist/assets/ToolStudio.js",
        )):
            target = self.module / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (root / name).read_bytes() if name.startswith("vendor/") or name.endswith("package-lock.json") else b"fixture"
            target.write_bytes(data)
        active = patch.multiple(editor, ROOT=self.module, API=self.module / "api", WEB=self.module / "web")
        active.start()
        self.addCleanup(active.stop)

    def package(self, kind, filename):
        path = self.temp / filename
        editor.package(argparse.Namespace(kind=kind, output=path))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        editor.verify_archive(path, digest)
        with zipfile.ZipFile(path) as package:
            self.assertEqual(
                {name for name in package.namelist() if name.startswith("tools/roadgen/")},
                {"tools/roadgen/" + name for name in (
                    "generate.py", "install.py", "package.json", "package-lock.json",
                    "runner.cjs", "upstream-lock.json")},
            )
            expected_tools = {name for name in editor.COMMON + (editor.SOURCE if kind == "source" else ())
                              if name.startswith("tools/")}
            self.assertEqual({name for name in package.namelist() if name.startswith("tools/")}, expected_tools)
            self.assertFalse(any(".local-tools.json" in name for name in package.namelist()))
        return path, digest

    def test_both_packages_contain_configuration_and_manual_vehicle_runtime(self):
        required = {
            "tools/configure.py", "tools/blender/install.py", "tools/blender/upstream-lock.json",
            "tools/blender/blender-lock.json", "tools/blender/profiles/vehicle.json",
            "tools/blender/modeling.py", "tools/blender/awhil_modeling_addon.py",
            "tools/modeling_import.py",
            "api/app/vehicle_dynamics_routes.py", "api/app/tool_configuration.py",
            "api/app/tool_routes.py", "api/app/blender_routes.py", "api/app/schemas.py", "api/app/documents.py",
        }
        source_only = {
            "web/src/VehicleActorDialog.vue", "web/src/VehicleDynamicsEditor.vue", "web/src/vehicleDynamics.ts",
            "web/src/ToolStudio.vue", "web/src/BlenderAssetDialog.vue", "web/src/toolIntegration.ts",
            "tools/build-foundation.py", "tools/publish-contract.py",
        }
        for kind in ("source", "runtime"):
            with self.subTest(kind=kind):
                path, _ = self.package(kind, kind + "-configuration.zip")
                with zipfile.ZipFile(path) as package:
                    names = set(package.namelist())
                    self.assertTrue(required.issubset(names))
                    if kind == "source":
                        self.assertTrue(source_only.issubset(names))
                    else:
                        self.assertTrue({"web/dist/assets/VehicleActorDialog.js", "web/dist/assets/ToolStudio.js"}.issubset(names))
                        self.assertFalse(source_only.intersection(names))

    def test_source_reproducible_and_self_contained(self):
        path, digest = self.package("source", "one.zip")
        self.assertEqual(digest, self.package("source", "two.zip")[1])
        with zipfile.ZipFile(path) as package:
            self.assertIn("web/public/models/suv/LICENSE", package.namelist())
            self.assertIn("web/package-lock.json", package.namelist())
            self.assertIn("config/service.env.example", package.namelist())
            self.assertFalse(any(any(word in name for word in (
                "node_modules", ".env", "__pycache__", "web/dist", ".key",
            )) for name in package.namelist() if name != "config/service.env.example"))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            editor.verify_archive(path, "0" * 64)

    def test_runtime_rejects_missing_or_changed_public_model(self):
        source = self.module / "web/public/models/source-catalog/reviewed.glb"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"reviewed original fixture")
        with self.assertRaisesRegex(ValueError, "Runtime public asset missing or changed"):
            list(editor.files("runtime"))
        built = self.module / "web/dist/models/source-catalog/reviewed.glb"
        built.parent.mkdir(parents=True, exist_ok=True)
        built.write_bytes(b"changed fixture")
        with self.assertRaisesRegex(ValueError, "Runtime public asset missing or changed"):
            list(editor.files("runtime"))
        built.write_bytes(source.read_bytes())
        self.assertIn("web/dist/models/source-catalog/reviewed.glb", dict(editor.files("runtime")))

    def test_source_and_runtime_preserve_model_license_and_source_documents(self):
        required = ('cesium-man/LOGO-LICENSE.txt', 'cesium-man/source.json',
                    'cesium-man/upstream-metadata.json', 'kenney-traffic-light/LICENSE.txt',
                    'kenney-traffic-light/source.json')
        for tree in ('public', 'dist'):
            for relative in required:
                path = self.module / 'web' / tree / 'models/source-catalog' / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(('source-license:' + relative).encode())
        for kind, tree in (('source', 'public'), ('runtime', 'dist')):
            archive, _ = self.package(kind, kind + '-model-license.zip')
            with zipfile.ZipFile(archive) as package:
                for relative in required:
                    name = 'web/' + tree + '/models/source-catalog/' + relative
                    self.assertEqual(package.read(name), ('source-license:' + relative).encode())

    def test_runtime_extract_and_rollback(self):
        archive, digest = self.package("runtime", "runtime.zip")
        state = self.temp / "state"
        for label in ("old", "new"):
            release = self.temp / label
            args = argparse.Namespace(archive=archive, sha256=digest, destination=release)
            editor.extract(args)
            with self.assertRaisesRegex(ValueError, "already exists"):
                editor.extract(args)
            self.assertTrue((release / "web/dist/index.html").is_file())
            self.assertTrue((release / "web/dist/assets/index.js").is_file())
            self.assertTrue((release / "web/dist/models/suv/LICENSE").is_file())
            self.assertFalse((release / "web/src").exists())
            editor.select_release(argparse.Namespace(command="activate", state=state, release=release))
        rollback = argparse.Namespace(command="rollback", state=state)
        editor.select_release(rollback)
        pointer = state / "active.json"
        original = pointer.read_bytes()
        self.assertEqual(json.loads(original)["current"], str(self.temp / "old"))
        (self.temp / "new/web/dist/index.html").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "file mismatch"):
            editor.select_release(rollback)
        self.assertEqual(original, pointer.read_bytes())

    def test_rejects_invalid_release_paths(self):
        for name in ("../escape", "C:/escape", "//server/escape", "dir\\escape", "name:stream", "NUL.txt",
                     ".local-tools.json", "tools/.local-tools.json", "api/app/.local-tools.json"):
            manifest = {"format": editor.FORMAT, "kind": "source", "files": [{"path": name}]}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Invalid or duplicate"):
                editor.parse_manifest(json.dumps(manifest))

    def test_current_manifests_reject_unreviewed_tool_scripts_and_runtime_development_tools(self):
        for kind, extra in (("source", "tools/local-admin.py"), ("source", "tools/blender/unknown.py"),
                            ("runtime", "tools/publish-contract.py"), ("runtime", "tools/blender/blender.exe")):
            required = editor.COMMON + (editor.SOURCE if kind == "source" else editor.RUNTIME)
            manifest = {"format": editor.FORMAT, "kind": kind,
                        "files": [{"path": name} for name in (*required, extra)]}
            with self.subTest(kind=kind, extra=extra), self.assertRaisesRegex(ValueError, "Unreviewed release tool"):
                editor.parse_manifest(json.dumps(manifest))

    def test_rejects_vendor_changes(self):
        (self.module / editor.FOUNDATION).write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "Foundation checksum mismatch"):
            self.package("source", "bad.zip")

    def legacy_release(self):
        archive,digest=self.package('runtime','legacy-fixture.zip')
        release=self.temp/'legacy';editor.extract(argparse.Namespace(archive=archive,sha256=digest,destination=release))
        manifest=json.loads((release/editor.MANIFEST).read_bytes())
        added={name for name in editor.COMMON if name.startswith('tools/blender/') and name not in
               ('tools/blender/run.py','tools/blender/export_pipeline.py')}
        manifest['files']=[entry for entry in manifest['files'] if entry['path'] not in added]
        raw=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode()
        (release/editor.MANIFEST).write_bytes(raw)
        for name in added:(release/name).unlink()
        state=self.temp/'historical-state';state.mkdir()
        # Models a prior admission by the old version's own verifier.
        pointer={'current':str(release),'currentManifest':editor.sha(raw),'previous':None,'previousManifest':None}
        (state/'active.json').write_text(json.dumps(pointer),encoding='utf-8')
        return release,state

    def test_pinned_historical_layout_rolls_back_without_weakening_current_package(self):
        legacy,state=self.legacy_release()
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            editor.verify_dir(legacy,editor.sha((legacy/editor.MANIFEST).read_bytes()))
        archive,digest=self.package('runtime','current.zip');current=self.temp/'current'
        editor.extract(argparse.Namespace(archive=archive,sha256=digest,destination=current))
        editor.select_release(argparse.Namespace(command='activate',state=state,release=current))
        editor.select_release(argparse.Namespace(command='rollback',state=state))
        self.assertEqual(str(legacy),json.loads((state/'active.json').read_bytes())['current'])
        with self.assertRaisesRegex(ValueError,'previously admitted'):
            editor.verify_dir(legacy,historical=True)

    def test_historical_file_or_manifest_tampering_keeps_active_pointer(self):
        legacy,state=self.legacy_release()
        archive,digest=self.package('runtime','current.zip');current=self.temp/'current'
        editor.extract(argparse.Namespace(archive=archive,sha256=digest,destination=current))
        editor.select_release(argparse.Namespace(command='activate',state=state,release=current))
        pointer=(state/'active.json').read_bytes();manifest=legacy/editor.MANIFEST
        original=manifest.read_bytes();manifest.write_bytes(original+b' ')
        with self.assertRaisesRegex(ValueError,'manifest changed'):
            editor.select_release(argparse.Namespace(command='rollback',state=state))
        self.assertEqual(pointer,(state/'active.json').read_bytes());manifest.write_bytes(original)
        (legacy/'web/dist/index.html').unlink()
        with self.assertRaisesRegex(ValueError,'file mismatch'):
            editor.select_release(argparse.Namespace(command='rollback',state=state))
        self.assertEqual(pointer,(state/'active.json').read_bytes())


if __name__ == "__main__":
    unittest.main()
