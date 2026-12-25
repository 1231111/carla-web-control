from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from verify_module_boundaries import (
    load_processes, validate_legacy_module_sources, validate_manifest,
    validate_source_boundaries, validate_tree,
)


def process_fixture(root: Path, project="modules/example/services/example", entry="main.py", kind="http-service"):
    directory = root / project
    directory.mkdir(parents=True)
    for surface in ("api", "business", "contracts", "tests", "deploy"):
        (directory / surface).mkdir()
    (directory / entry).write_text("# process fixture\n", encoding="utf-8")
    manifest = {"name": "example", "kind": "service",
                **{surface: surface for surface in ("api", "business", "contracts", "tests", "deploy")}}
    (directory / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    registry = {"schemaVersion": "aw-hil.processes/1", "processes": [{
        "id": "example", "kind": kind, "project": project,
        "entry": entry, "moduleManifest": "module.json", "feature": "example"}]}
    path = root / "modules/processes.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(registry), encoding="utf-8")
    return directory, registry


class ModuleBoundaryTests(unittest.TestCase):
    def test_manifest_requires_all_owned_surfaces(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "module.json"
            manifest.write_text(json.dumps({"name": "x", "kind": "backend"}), encoding="utf-8")
            self.assertEqual(len(validate_manifest(manifest)), 5)

    def test_manifest_rejects_escape(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for directory in ("api", "business", "contracts", "tests", "deploy"):
                (root / directory).mkdir()
            manifest = root / "module.json"
            manifest.write_text(json.dumps({
                "name": "x", "kind": "backend", "api": "api", "business": "business",
                "contracts": "contracts", "tests": "tests", "deploy": "../outside",
            }), encoding="utf-8")
            self.assertTrue(any("escapes" in error for error in validate_manifest(manifest)))

    def test_nested_business_modules_cannot_import_each_others_private_code(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("projects", "system"):
                directory = root / "modules/platform/services/platform-api/modules/platform/modules" / name
                (directory / "domain").mkdir(parents=True)
                (directory / "module.json").write_text("{}", encoding="utf-8")
            source = root / "modules/platform/services/platform-api/modules/platform/modules/projects/domain/example.py"
            for code in ("from modules.platform.modules.system.domain.auth import secret\n",
                         "from ...system.domain.auth import secret\n",
                         "from modules.platform.modules.system import domain\n"):
                source.write_text(code, encoding="utf-8")
                self.assertEqual(len(validate_source_boundaries(root)), 1)
            source.write_text("from modules.platform.modules.system.api.ports import identity\n", encoding="utf-8")
            self.assertFalse(validate_source_boundaries(root))

    def test_legacy_data_tools_and_environments_are_allowed_but_not_new_business_source(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in ("algorithm_center/data/schema.py", "scene-editor/.venv/module.py",
                             "scene-editor/.modeling/local.json", "scene-editor/web/dist/app.js",
                             "scene-editor/web/dist-isolated/assets/app.js"):
                target = root / "services" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("local artifact", encoding="utf-8")
            self.assertFalse(validate_legacy_module_sources(root))
            source = root / "services/platform-api/domain/new_business.py"
            source.parent.mkdir(parents=True)
            source.write_text("class Business: pass\n", encoding="utf-8")
            self.assertEqual(len(validate_legacy_module_sources(root)), 1)

    def test_registry_requires_real_entry_inside_the_owned_process(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory, registry = process_fixture(root)
            self.assertFalse(load_processes(root)[1])
            (directory / "main.py").unlink()
            self.assertTrue(any("entry missing" in error for error in load_processes(root)[1]))
            registry["processes"][0]["entry"] = "../other/main.py"
            (root / "modules/processes.json").write_text(json.dumps(registry), encoding="utf-8")
            self.assertTrue(any("entry missing" in error for error in load_processes(root)[1]))

    def test_registry_rejects_duplicate_deployment_roots(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, registry = process_fixture(root)
            registry["processes"].append({**registry["processes"][0], "id": "another"})
            (root / "modules/processes.json").write_text(json.dumps(registry), encoding="utf-8")
            self.assertTrue(any("more than one" in error for error in load_processes(root)[1]))

    def test_process_code_rejects_another_process_private_source(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory, _ = process_fixture(root)
            source = directory / "business/example.py"
            source.write_text("from services.other_service.domain.rules import decide\n", encoding="utf-8")
            self.assertTrue(any("cross-process" in error for error in validate_source_boundaries(root)))
            source.write_text("from cluster_runtime.transport import Endpoint\n", encoding="utf-8")
            self.assertFalse(validate_source_boundaries(root))

    def test_service_root_relative_import_stays_within_its_own_project(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory, _ = process_fixture(root)
            source = directory / "main.py"
            source.write_text("from .api import router\n", encoding="utf-8")
            self.assertFalse(validate_source_boundaries(root))
            source.write_text("from .api import router\n", encoding="utf-8-sig")
            self.assertFalse(validate_source_boundaries(root))
            source.write_text("from ..other.api import router\n", encoding="utf-8")
            self.assertTrue(any("escapes" in error for error in validate_source_boundaries(root)))

    def test_modules_import_must_be_local_to_its_process(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory, _ = process_fixture(root)
            source = directory / "business/example.py"
            source.write_text("from modules.platform.api import use_case\n", encoding="utf-8")
            self.assertTrue(any("inside this process" in error for error in validate_source_boundaries(root)))
            (directory / "modules").mkdir()
            self.assertFalse(validate_source_boundaries(root))

    def test_scene_entry_can_be_nested_and_worker_needs_no_port(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory, registry = process_fixture(root, entry="main.py", kind="worker")
            target = directory / "api/app/site.py"
            target.parent.mkdir(parents=True)
            target.write_text("app = None\n", encoding="utf-8")
            registry["processes"][0].update(kind="http-service", entry="api/app/site.py")
            (root / "modules/processes.json").write_text(json.dumps(registry), encoding="utf-8")
            self.assertFalse(load_processes(root)[1])

    def test_self_contained_process_tree_passes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            process_fixture(root)
            self.assertFalse(validate_tree(root))

    def test_repository_process_and_module_manifests(self):
        self.assertFalse(validate_tree())
