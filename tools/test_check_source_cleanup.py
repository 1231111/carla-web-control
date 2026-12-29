"""Cleanup gate fixtures: project ownership and deleted import failures."""
import ast
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from check_source_cleanup import canonical_test_baseline, declared_entries_errors, imported_names, manifest_literal, module_location, protected_deletions, python_deleted_imports, source_path
from check_center_boundaries import python_lint


class CleanupReferenceTests(unittest.TestCase):
    def test_python_from_relative_dynamic_and_legacy_alias_find_deleted_module(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "app").mkdir()
            source = "app/current.py"
            (root / source).write_text("from .old import read\nimport importlib\n"
                                       "importlib.import_module('app.old')\n"
                                       "alias_legacy(__name__, 'app.old')\n")
            errors = python_deleted_imports(root, [source], ["app/old.py"], [""])
            self.assertEqual(3, len(errors))
            self.assertTrue(all("app/old.py" in error for error in errors))

    def test_identical_app_names_in_independent_processes_do_not_cross_match(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            first, second = "modules/a/services/service-a", "modules/b/services/service-b"
            source = second + "/app/current.py"
            (root / source).parent.mkdir(parents=True)
            (root / source).write_text("from app.old import read\n")
            self.assertFalse(python_deleted_imports(root, [source], [first + "/app/old.py"], [first, second, ""]))
            self.assertTrue(python_deleted_imports(root, [source], [second + "/app/old.py"], [first, second, ""]))

    def test_from_package_import_and_test_shim_are_detected(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = "test_current.py"
            (root / source).write_text("from app import old\nimport test_old\n")
            errors = python_deleted_imports(root, [source], ["app/old.py", "test_old.py"], [""])
            self.assertEqual(2, len(errors))

    def test_package_relative_import_preserves_package_identity(self):
        names = list(imported_names(ast.parse("from . import old\n"), "app", True))
        self.assertIn((1, "app.old"), names)
        self.assertEqual(("project/api", "app"), module_location("project/api/app/__init__.py", ["project/api", ""]))

    def test_artifacts_and_evidence_are_not_executable_source(self):
        for path in ("docs/verification/old.py", "module/docs/example.py", ".local-cache/check.py",
                     "apps/sim-workstation/dist/index.js", "module/data/value.py", ".venv/tool.py"):
            self.assertFalse(source_path(path), path)
        self.assertTrue(source_path("tools/check_source_cleanup.py"))

    def test_current_valid_import_is_not_a_failure_just_because_old_name_exists_in_string(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "current.py").write_text("import app.current\nurl='/api/v1/app.old'\n")
            self.assertFalse(python_deleted_imports(root, ["current.py"], ["app/old.py"], [""]))

    def test_approved_artifact_deletion_does_not_authorize_business_evidence_or_current_env(self):
        self.assertFalse(protected_deletions(["frontend/dist/index.js", "apps/sim-workstation/dist/index.html"]))
        errors = protected_deletions(["module/data/run.json", "docs/verification/result.json", ".venv312/tool.py"])
        self.assertEqual(3, len(errors))

    def test_editor_manifest_resolves_only_literal_reviewed_path_constants(self):
        node = ast.parse("FILES = ('main.py', FOUNDATION, FOUNDATION + '.json')").body[0].value
        self.assertEqual(["main.py", "vendor/foundation.tgz", "vendor/foundation.tgz.json"],
                         manifest_literal(node, {"FOUNDATION": "vendor/foundation.tgz"}))
        with self.assertRaises(ValueError):
            manifest_literal(ast.parse("run()", mode="eval").body, {})

    def test_exact_baseline_fixture_alias_is_debt_but_different_private_edge_fails(self):
        path = "modules/platform/services/platform-api/modules/platform/modules/tasks/tests/current.py"
        target = "modules.platform.modules.scenarios.tests.fixture"
        baseline = canonical_test_baseline("from test_fixture import scene\n", {"test_fixture": target})
        self.assertFalse(python_lint(path, f"from {target} import scene\n", baseline))
        self.assertTrue(python_lint(path, f"from {target} import new_private_fixture\n", baseline))
        self.assertTrue(python_lint(path, "from modules.platform.modules.scenarios.domain.scene import read\n", baseline))

    def test_surviving_manifest_entry_cannot_reference_deleted_check(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "module.json").write_text(json.dumps({"checkEntry": "check.py"}))
            self.assertTrue(declared_entries_errors(root, ["module.json"]))
            (root / "check.py").write_text("pass\n")
            self.assertFalse(declared_entries_errors(root, ["module.json"]))

    def test_manifest_import_module_requires_its_real_package_source(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "module.json").write_text(json.dumps({"importModules": ["domain.current"]}))
            self.assertTrue(declared_entries_errors(root, ["module.json"]))
            (root / "domain").mkdir()
            (root / "domain/current.py").write_text("pass\n")
            self.assertFalse(declared_entries_errors(root, ["module.json"]))

    def test_release_inputs_reject_a_deleted_declared_runtime_file(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from deploy.cluster.package_service import release_inputs
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "modules/simulation/services/simulation-service"
            paths = ["README.md", "config/service.env.example", "main.py", "requirements.txt"]
            for relative in paths:
                target = project / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("fixture")
            release = {"service": "gateway", "host": "S1", "entry": "main.py", "files": paths,
                       "shared": [], "clusterRuntime": {"version": None, "sha256": {}}}
            (project / "release.json").write_text(json.dumps(release))
            self.assertIn("main.py", release_inputs("gateway", root=root))
            (project / "main.py").unlink()
            with self.assertRaisesRegex(ValueError, "Missing or redirected"):
                release_inputs("gateway", root=root)


if __name__ == "__main__":
    unittest.main()
